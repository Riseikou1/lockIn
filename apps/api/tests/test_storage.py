from io import BytesIO

import httpx
import pytest
from pydantic import SecretStr

from ai_buddy.errors import AppError, StorageError
from ai_buddy.supabase import Supabase
from ai_buddy.validation import ValidatedFile


@pytest.mark.parametrize("key", ["sb_secret_synthetic_storage_key", "eyJ.synthetic-legacy-key"])
async def test_upload_and_remove_use_key_format_specific_headers(test_settings, key):
    stored = False
    upload = ValidatedFile("study.txt", "txt", "text/plain", 5, "a" * 64)

    async def handle(request):
        nonlocal stored
        if key.startswith('sb_secret_'):
            assert 'authorization' not in request.headers
        else:
            assert request.headers["authorization"] == f"Bearer {key}"
        assert request.headers["apikey"] == key
        if request.method == "POST":
            assert await request.aread() == b"study"
            stored = True
            return httpx.Response(200, json={})
        if request.method == "DELETE":
            stored = False
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"size": 5, "content_type": "text/plain"}) if stored else httpx.Response(
            400, json={"statusCode": "404", "error": "not_found", "code": "NoSuchKey"})

    settings = test_settings.model_copy(update={"supabase_storage_key": SecretStr(key)})
    async with httpx.AsyncClient(base_url=settings.supabase_url, transport=httpx.MockTransport(handle)) as client:
        storage = Supabase(settings, client)
        await storage.write("owner/course/material", BytesIO(b"study"), upload)
        assert stored
        await storage.remove("owner/course/material")
        assert not stored
        await storage.remove("owner/course/material")  # Removing an absent upload is idempotent.


async def test_missing_object_is_not_a_cleanup_failure_but_auth_errors_are(test_settings):
    for body, expected in [({"statusCode": "404", "code": "NoSuchKey"}, False),
                           ({"statusCode": "400", "error": "InvalidRequest", "message": "authorization required"}, True)]:
        async with httpx.AsyncClient(base_url=test_settings.supabase_url, transport=httpx.MockTransport(
            lambda _: httpx.Response(400, json=body)
        )) as client:
            if expected:
                with pytest.raises(StorageError):
                    await Supabase(test_settings, client).remove("owner/course/material")
            else:
                await Supabase(test_settings, client).remove("owner/course/material")


async def test_storage_diagnostics_do_not_log_keys_or_response_bodies(test_settings, caplog):
    secret = test_settings.supabase_storage_key.get_secret_value()
    async with httpx.AsyncClient(base_url=test_settings.supabase_url, transport=httpx.MockTransport(
        lambda _: httpx.Response(401, json={"message": secret}, headers={"sb-request-id": "synthetic-request"})
    )) as client:
        with pytest.raises(StorageError):
            await Supabase(test_settings, client).storage("POST", "/object/course-materials/test")
    assert "storage_request_failed" in caplog.text and "synthetic-request" in caplog.text
    assert secret not in caplog.text


@pytest.mark.parametrize("status,body", [
    (400, {"statusCode": "403", "code": "AccessDenied", "message": "Invalid Compact JWS"}),
    (401, {"message": "Invalid API key"}),
    (404, {"code": "NoSuchBucket"}),
    (200, {"public": True}),
])
async def test_upload_preflight_rejects_unusable_storage(test_settings, status, body):
    async with httpx.AsyncClient(base_url=test_settings.supabase_url, transport=httpx.MockTransport(
        lambda _: httpx.Response(status, json=body)
    )) as client:
        with pytest.raises(AppError) as error:
            await Supabase(test_settings, client).ensure_upload_ready()
        assert error.value.code == "uploads_unavailable"


async def test_upload_preflight_caches_only_successful_checks(test_settings, caplog):
    calls = 0

    def handle(request):
        nonlocal calls
        calls += 1
        assert request.url.path == "/storage/v1/bucket/course-materials"
        if calls == 1:
            return httpx.Response(400, json={"statusCode": "403", "code": "AccessDenied",
                                           "message": test_settings.supabase_storage_key.get_secret_value()})
        return httpx.Response(200, json={"public": False})

    async with httpx.AsyncClient(base_url=test_settings.supabase_url, transport=httpx.MockTransport(handle)) as client:
        storage = Supabase(test_settings, client)
        with pytest.raises(AppError):
            await storage.ensure_upload_ready()
        await storage.ensure_upload_ready()
        await storage.ensure_upload_ready()
    assert calls == 2
    assert '"storage_status": 403' in caplog.text and '"storage_code": "AccessDenied"' in caplog.text
    assert test_settings.supabase_storage_key.get_secret_value() not in caplog.text
