import httpx
import pytest

from ai_buddy.errors import AppError
from ai_buddy.config import database_url_for
from ai_buddy.supabase import Supabase
from pydantic import SecretStr


@pytest.mark.parametrize(("method", "path"), [("GET", "/v1/me"), ("GET", "/v1/limits"), ("GET", "/v1/courses"),
    ("POST", "/v1/courses"), ("DELETE", "/v1/courses/90000000-0000-4000-8000-000000000010")])
def test_authorization_required(anonymous_client, method, path):
    response = anonymous_client.request(method, path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]


@pytest.mark.parametrize("response_status", [400, 401, 403])
async def test_auth_rejection_from_trusted_service(test_settings, response_status):
    def handle(request):
        assert request.url.path == "/auth/v1/user"
        assert request.headers["authorization"] == "Bearer supplied"
        return httpx.Response(response_status)
    async with httpx.AsyncClient(base_url=test_settings.supabase_url, transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(AppError) as error:
            await Supabase(test_settings, client).profile("supplied")
        assert error.value.status == 401


def test_health_and_cors(anonymous_client):
    assert anonymous_client.get("/healthz").json() == {"status": "ok"}
    for origin, expected in [("http://127.0.0.1:3000", 200), ("https://elsewhere.example", 400)]:
        response = anonymous_client.options("/v1/courses", headers={"Origin": origin, "Access-Control-Request-Method": "PUT",
                                                                    "Access-Control-Request-Headers": "Authorization,X-Filename"})
        assert response.status_code == expected
        assert ("access-control-allow-origin" in response.headers) == (expected == 200)


@pytest.mark.parametrize("role", ["ai_buddy_api", "ai_buddy_worker"])
def test_shared_pooler_rejects_an_extra_database_username(role):
    host = "aws-0-eu-west-1.pooler.supabase.com:5432/postgres"
    ref = "abcdefghijklmnopqrst"
    correct = SecretStr(f"postgresql://{role}.{ref}:example@{host}")
    assert database_url_for(correct, role) == correct
    for malformed in [role, f"{role}.postgres", f"{role}.postgres.{ref}"]:
        with pytest.raises(ValueError, match="pooler username"):
            database_url_for(SecretStr(f"postgresql://{malformed}:example@{host}"), role)
