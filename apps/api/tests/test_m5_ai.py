import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from ai_buddy.ai import Adapter, Image, Message, MODELS, Model
from ai_buddy.credentials import Keyring
from ai_buddy.errors import AppError

from m5_provider import MockProviders, TEST_ENCRYPTION, TEST_KEY


@pytest.mark.parametrize("provider", list(MODELS))
async def test_provider_protocol_stream_validation_vision_and_usage(provider):
    mock = MockProviders()

    async def inspect(request):
        if provider == "openai":
            assert request.headers["Authorization"] == f"Bearer {TEST_KEY}"
        elif provider == "anthropic":
            assert request.headers["x-api-key"] == TEST_KEY
            assert request.headers["anthropic-version"] == "2023-06-01"
        else:
            assert request.headers["x-goog-api-key"] == TEST_KEY
        if request.method == "POST":
            body = json.loads(request.content)
            assert TEST_KEY not in request.content.decode()
            assert any(part in str(body) for part in ("input_image", "inlineData", "'type': 'image'"))
            assert "untrusted" in str(body)
            assert "Prior reply" in str(body)
            if provider == "openai":
                assert not body["store"]
        return await mock.handle(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(inspect)) as client:
        adapter = Adapter(client, provider, MODELS[provider][0], TEST_KEY)
        await adapter.validate()
        result = [item async for item in adapter.stream("Explain clearly.", [
            Message("user", "Earlier question"), Message("assistant", "Prior reply"),
            Message("user", "A study question", (Image("image/jpeg", b"image-fixture"),)),
        ])]
    assert len([item for item in result if item.text]) == 2
    assert "mock study answer" in "".join(item.text for item in result)
    stats = {}
    for item in result:
        stats.update(item.usage or {})
    assert stats == {"input_tokens": 8, "output_tokens": 12}


@pytest.mark.parametrize("provider", list(MODELS))
async def test_rejected_key_rate_limit_and_cross_event_redaction(provider):
    async with httpx.AsyncClient(transport=httpx.MockTransport(MockProviders().handle)) as client:
        invalid = Adapter(client, provider, MODELS[provider][0], "private-rejected-key")
        with pytest.raises(AppError) as rejected:
            await invalid.validate()
        assert rejected.value.code == "provider_key_rejected"
        assert "private-rejected-key" not in str(rejected.value)
        adapter = Adapter(client, provider, MODELS[provider][0], TEST_KEY)
        with pytest.raises(AppError) as limited:
            await adapter.complete("Study.", [Message("user", "limit-test")], 64)
        assert limited.value.code == "provider_rate_limit"
        answer, _ = await adapter.complete("Study.", [Message("user", "echo-test")], 128)
        assert TEST_KEY not in answer and "[redacted]" in answer


async def test_timeout_cancellation_and_model_specific_capability():
    closed = asyncio.Event()

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(999)
            yield b""

        async def aclose(self):
            closed.set()

    def request(_):
        return httpx.Response(200, stream=Slow())

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
        adapter = Adapter(client, "openai", MODELS["openai"][0], TEST_KEY)
        task = asyncio.create_task(adapter.complete("Study.", [Message("user", "Hello")], 64))
        await asyncio.sleep(.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert closed.is_set()
        no_vision = Adapter(client, "openai", Model("test", "Test", False), TEST_KEY)
        with pytest.raises(AppError) as unsupported:
            await no_vision.complete("Study.", [Message("user", "Image", (Image("image/jpeg", b"x"),))], 64)
        assert unsupported.value.code == "vision_unavailable"


def test_encryption_has_unique_nonces_and_binds_account_provider_and_version():
    owner = uuid4()
    previous = Keyring(TEST_ENCRYPTION, 1, {})
    version, nonce, ciphertext = previous.encrypt(owner, "openai", TEST_KEY)
    assert version == 1 and len(nonce) == 12
    assert previous.encrypt(owner, "openai", TEST_KEY)[1] != nonce
    assert TEST_KEY.encode() not in ciphertext
    saved = {"provider": "openai", "key_version": version, "nonce": nonce, "ciphertext": ciphertext}
    current = Keyring(SecretStr("b2JHdjxQjO8t7ZtdK7t97yY8iNlAwaqsH0euTHfwy2k="), 2, {1: TEST_ENCRYPTION})
    assert current.decrypt(owner, saved) == TEST_KEY
    assert current.encrypt(owner, "openai", TEST_KEY)[0] == 2
    for wrong_owner, wrong in [(uuid4(), saved), (owner, {**saved, "provider": "gemini"}),
                               (owner, {**saved, "key_version": 2}), (owner, {**saved, "ciphertext": b"corrupt"})]:
        with pytest.raises(AppError) as error:
            current.decrypt(wrong_owner, wrong)
        assert error.value.code == "credential_store_unavailable"


async def test_gemini_bad_request_key_error_and_provider_timeout_are_normalized():
    def response(request):
        if request.method == "GET":
            return httpx.Response(400, json={"error": {"message": TEST_KEY, "details": [{"reason": "API_KEY_INVALID"}]}})
        raise httpx.ReadTimeout("synthetic provider timeout", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        adapter = Adapter(client, "gemini", MODELS["gemini"][0], TEST_KEY)
        with pytest.raises(AppError) as rejected:
            await adapter.validate()
        assert rejected.value.code == "provider_key_rejected"
        assert TEST_KEY not in rejected.value.message
        with pytest.raises(AppError) as timed_out:
            await adapter.complete("Study.", [Message("user", "Hello")], 64)
        assert timed_out.value.code == "provider_timeout"
