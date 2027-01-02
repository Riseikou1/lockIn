from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_buddy import credentials
from ai_buddy.main import create_app
from ai_buddy.models import Profile
from ai_buddy.supabase import Supabase
from m5_provider import TEST_ENCRYPTION, TEST_KEY


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_discovery_routes_use_supplied_or_owner_scoped_saved_key(test_settings, monkeypatch, provider):
    owner = uuid4()
    accesses = []
    settings = test_settings.model_copy(update={"byok_encryption_key": TEST_ENCRYPTION})

    async def profile(self, token):
        return Profile(id=owner, email=None, provider=None)

    @asynccontextmanager
    async def scoped(pool, user):
        assert user == owner
        accesses.append(user)
        yield object()

    def respond(request):
        assert request.method == "GET" and request.url.path.endswith("/models")
        key = request.headers.get("authorization", "").removeprefix("Bearer ") or request.headers.get(
            "x-api-key") or request.headers.get("x-goog-api-key")
        assert key == TEST_KEY and TEST_KEY not in str(request.url)
        return httpx.Response(200, json={
            "data": [{"id": "gpt-new" if provider == "openai" else "claude-new"}],
            "models": [{"name": "models/gemini-new", "supportedGenerationMethods": ["generateContent"]}],
        })

    monkeypatch.setattr(Supabase, "profile", profile)
    monkeypatch.setattr(credentials, "scoped", scoped)
    with TestClient(create_app(settings, model_transport=httpx.MockTransport(respond))) as client:
        store = client.app.state.credentials
        version, nonce, ciphertext = store.keyring.encrypt(owner, provider, TEST_KEY)

        async def one(conn, query, params=()):
            assert params == (provider,)
            return {"provider": provider, "key_version": version, "nonce": nonce, "ciphertext": ciphertext}

        monkeypatch.setattr(credentials, "one", one)
        path = f"/v1/ai/connections/{provider}/models"
        assert client.get(path).status_code == 401
        assert client.post(path, json={"key": TEST_KEY}).status_code == 401
        auth = {"Authorization": "Bearer synthetic-session"}
        supplied = client.post(path, headers=auth, json={"key": TEST_KEY})
        assert supplied.status_code == 200 and len(supplied.json()["models"]) == 1
        assert accesses == []  # A draft key is not saved or read from the database.
        for response in [client.get(path, headers=auth), client.post(path, headers=auth, json={})]:
            assert response.status_code == 200 and response.json() == supplied.json()
            assert TEST_KEY not in response.text
        assert len(accesses) == 2


async def test_saved_custom_model_is_present_in_chat_catalog(test_settings, monkeypatch):
    owner = uuid4()

    @asynccontextmanager
    async def scoped(pool, user):
        assert user == owner
        yield object()

    async def many(*args):
        return [{"provider": "openai", "model": "ft:gpt-new:org:study:123", "suffix": "1234",
                 "validated_at": None, "invalid": False}]

    async def one(*args):
        return {"provider": "openai"}

    monkeypatch.setattr(credentials, "scoped", scoped)
    monkeypatch.setattr(credentials, "many", many)
    monkeypatch.setattr(credentials, "one", one)
    store = credentials.Credentials(None, None, test_settings)
    info = await store.info(owner)
    assert info["catalog"][0]["models"][-1].id == "ft:gpt-new:org:study:123"


def test_legacy_openai_chat_payload_and_stream_events():
    from ai_buddy.ai import Adapter, Message, model_for

    adapter = Adapter(None, "openai", model_for("openai", "gpt-3.5-turbo"), TEST_KEY)
    path, body = adapter.payload("Explain.", [Message("user", "Hello")], 128, False)
    assert path == "/chat/completions" and body["max_tokens"] == 128
    assert body["messages"][-1] == {"role": "user", "content": "Hello"}
    assert "reasoning" not in body
    assert adapter.event({"choices": [{"delta": {"content": "Answer"}}]}).text == "Answer"
    assert adapter.event({"choices": [{"delta": {}, "finish_reason": "stop"}]}).finished
    assert adapter.event({"choices": [], "usage": {"prompt_tokens": 2, "completion_tokens": 3}}).usage == {
        "input_tokens": 2, "output_tokens": 3,
    }
