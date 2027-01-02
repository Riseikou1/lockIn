from io import BytesIO

import httpx
import pytest
from pydantic import SecretStr

from ai_buddy.errors import StorageError
from ai_buddy.supabase import Supabase
from ai_buddy.validation import ValidatedFile


@pytest.mark.parametrize("key", ["sb_secret_synthetic_storage_key", "eyJ.synthetic-legacy-key"])
async def test_upload_and_remove_always_send_storage_authorization(test_settings, key):
    stored = False
    upload = ValidatedFile("study.txt", "txt", "text/plain", 5, "a" * 64)

    async def handle(request):
        nonlocal stored
        # This matches hosted Storage's required-header validation that caused the incident.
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
