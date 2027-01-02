import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from ai_buddy.ai import Adapter, Image, Message, MODELS, Model, model_for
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


@pytest.mark.parametrize("provider", list(MODELS))
async def test_account_model_catalog_pagination_and_filtering(provider):
    calls = []

    def respond(request):
        assert TEST_KEY not in str(request.url)
        assert request.method == "GET" and request.url.path.endswith("/models")
        calls.append(request)
        second = len(calls) == 2
        if provider == "gemini":
            if second:
                assert request.url.params["pageToken"] == "next"
            return httpx.Response(200, json={
                "models": [{"name": "models/gemini-new-pro" if second else "models/gemini-new-flash",
                            "displayName": "New model", "supportedGenerationMethods": ["generateContent"]},
                           {"name": "models/embedding", "supportedGenerationMethods": ["embedContent"]},
                           {"name": "models/gemini-image", "supportedGenerationMethods": ["generateContent"]}],
                **({} if second else {"nextPageToken": "next"}),
            })
        prefix = "gpt" if provider == "openai" else "claude"
        if second:
            assert request.url.params["after" if provider == "openai" else "after_id"] == "cursor"
        return httpx.Response(200, json={
            "data": [{"id": f"{prefix}-new-{'pro' if second else 'mini'}", "capabilities": None},
                     {"id": f"{prefix}-retired", "lifecycle": "retired"},
                     {"id": "../untrusted"},
                     *([{"id": "text-embedding-3-small"}, {"id": "gpt-realtime"}] if provider == "openai" else [])],
            "has_more": not second, "last_id": "cursor",
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        models = await Adapter(client, provider, MODELS[provider][0], TEST_KEY).models()
    assert len(calls) == 2
    assert len(models) == 2
    assert all("new" in model.id for model in models)


@pytest.mark.parametrize("provider", list(MODELS))
async def test_discovery_normalizes_errors_and_rejects_pagination_loops(provider):
    for status, expected in [(401, "provider_key_rejected"), (429, "provider_rate_limit"), (503, "provider_unavailable")]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(status, json={"error": {"message": TEST_KEY}})
        )) as client:
            with pytest.raises(AppError) as error:
                await Adapter(client, provider, MODELS[provider][0], TEST_KEY).models()
            assert error.value.code == expected and TEST_KEY not in error.value.message
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
        "data": [], "models": [], "has_more": True, "last_id": "loop", "nextPageToken": "loop",
    }))) as client:
        with pytest.raises(AppError) as error:
            await Adapter(client, provider, MODELS[provider][0], TEST_KEY).models()
        assert error.value.code == "provider_invalid_output"


@pytest.mark.parametrize(("provider", "name"), [
    ("openai", "ft:gpt-new:my-org:my-model:abc123"),
    ("anthropic", "claude-new-opus"), ("gemini", "gemini-new-pro-preview"),
])
async def test_new_model_ids_can_validate_and_generate(provider, name):
    async with httpx.AsyncClient(transport=httpx.MockTransport(MockProviders().handle)) as client:
        adapter = Adapter(client, provider, model_for(provider, name), TEST_KEY)
        await adapter.validate()
        answer, _ = await adapter.complete("Study.", [Message("user", "Hello")], 128)
        assert "mock study answer" in answer
        if provider == "openai":
            assert "reasoning" not in adapter.payload("Study.", [Message("user", "Hello")], 128, False)[1]


@pytest.mark.parametrize("name", ["../models", "bad?key=value", "", "a" * 101, "a/b", "bad\nmodel"])
def test_custom_model_ids_cannot_change_provider_urls(name):
    with pytest.raises(AppError):
        model_for("openai", name)
