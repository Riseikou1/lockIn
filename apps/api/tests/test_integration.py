"""Real PostgreSQL, GoTrue, PostgREST and Storage. Fault tests replace one Storage client method."""
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from ai_buddy.config import BUCKET, Settings
from ai_buddy.errors import StorageError
from ai_buddy.main import create_app
from ai_buddy.supabase import Supabase
from m5_provider import MockProviders, TEST_ENCRYPTION

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.environ.get("RUN_SUPABASE_INTEGRATION") != "1",
                                                         reason="set RUN_SUPABASE_INTEGRATION=1 for a disposable local stack")]


@dataclass(repr=False)
class LiveStack:
    parts: tuple


@pytest.fixture
def live(request):
    settings = Settings(max_upload_bytes=getattr(request, 'param', 1024), byok_encryption_key=TEST_ENCRYPTION,
                        dodo_api_key=None, dodo_webhook_key=None, openai_api_key=None)
    loopback = {"127.0.0.1", "localhost", "::1"}
    assert urlsplit(settings.supabase_url).hostname in loopback, "Use disposable local Supabase services"
    assert urlsplit(settings.database_url.get_secret_value()).hostname in loopback, "Use a disposable local database"
    public = settings.supabase_public_key.get_secret_value()
    admin = settings.supabase_storage_key.get_secret_value()
    admin_headers = {"apikey": admin}
    if admin.startswith("eyJ"):
        admin_headers["Authorization"] = f"Bearer {admin}"
    accounts = []
    provider = MockProviders()
    with httpx.Client(base_url=settings.supabase_url) as supa, TestClient(create_app(settings, model_transport=httpx.MockTransport(provider.handle))) as api:
        def sign_in(email, password):
            return supa.post("/auth/v1/token", params={"grant_type": "password"}, headers={"apikey": public},
                             json={"email": email, "password": password}).raise_for_status().json()["access_token"]
        try:
            for _ in range(2):
                email = f"integration-{uuid4().hex}@example.com"
                password = f"Local-{uuid4().hex}"
                user = supa.post("/auth/v1/admin/users", headers=admin_headers,
                                 json={"email": email, "password": password, "email_confirm": True}).raise_for_status().json()
                accounts.append((user["id"], {"Authorization": f"Bearer {sign_in(email, password)}", "apikey": public}, email, password))
            yield LiveStack((api, supa, accounts, sign_in, admin_headers))
        finally:
            for user_id, headers, *_ in accounts:
                result = api.get("/v1/folders", headers=headers).raise_for_status()
                for course in result.json():
                    while api.delete(f"/v1/courses/{course['id']}", headers=headers).status_code == 202:
                        pass
                # Test accounts are disposable. Remove retained course shells
                # after the API has removed their private Storage objects.
                with psycopg.connect(settings.database_url.get_secret_value()) as db:
                    db.execute("select set_config('ai_buddy.owner_id', %s, true)", (user_id,))
                    db.execute("update public.courses set parent_id = null")
                    db.execute("delete from public.courses")
                supa.delete(f"/auth/v1/admin/users/{user_id}", headers=admin_headers).raise_for_status()


def create(api, headers, title="Biology"):
    response = api.post("/v1/courses", headers=headers, json={"title": title, "description": "Lab readings"})
    assert response.status_code == 201, response.text
    return f"/v1/courses/{response.json()['id']}"


def put(api, course, headers, upload_id, content=b"Week one notes.\n", name="notes.txt"):
    return api.put(f"{course}/files/uploads/{upload_id}", content=content,
                   headers={**headers, "X-Filename": name, "Content-Type": "application/octet-stream"})


def test_real_crud_persistence_and_tenant_isolation(live):
    api, supa, [(owner_id, owner, email, password), (_, other, *_rest)], sign_in, admin = live.parts
    assert api.get("/readyz").status_code == 200
    assert api.get("/v1/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert api.get("/v1/me", headers=owner).json()["id"] == owner_id
    assert api.post("/v1/courses", headers=owner, json={"title": "A", "owner_id": owner_id}).status_code == 422
    course = create(api, owner)
    create(api, owner, "Algebra")
    assert [c["title"] for c in api.get("/v1/courses?sort=title", headers=owner).json()] == ["Algebra", "Biology"]
    assert [c["title"] for c in api.get("/v1/courses?q=bIOl", headers=owner).json()] == ["Biology"]
    assert api.patch(course, headers=owner, json={"title": "Biology 101"}).json()["title"] == "Biology 101"
    invalid = put(api, course, owner, uuid4(), content=b"Not a PDF", name="false.pdf")
    assert invalid.status_code == 415
    assert put(api, course, owner, uuid4(), content=b"a" * 1025).status_code == 413
    assert put(api, course, owner, uuid4(), name="..%2Flecture.txt").status_code == 422
    assert api.get(f"{course}/files", headers=owner).json() == []
    upload_id = uuid4()
    response = put(api, course, owner, upload_id)
    assert response.status_code == 200, response.text
    material = response.json()
    assert material["status"] == "uploaded" and material["size_bytes"] == 16
    file = f"{course}/files/{material['id']}"
    assert put(api, course, owner, upload_id).json()["id"] == material["id"]
    assert put(api, course, owner, upload_id, content=b"Different body").status_code == 409
    assert api.patch(file, headers=owner, json={"display_name": "Lecture.png"}).status_code == 422
    assert api.patch(file, headers=owner, json={"display_name": "Week%20one.txt"}).json()["display_name"] == "Week%20one.txt"
    fresh_session = {**owner, "Authorization": f"Bearer {sign_in(email, password)}"}
    assert api.get(course, headers=fresh_session).json()["title"] == "Biology 101"
    assert api.get(f"{course}/files", headers=fresh_session).json()[0]["display_name"] == "Week%20one.txt"
    signed = api.post(f"{file}/download", headers=fresh_session)
    assert signed.status_code == 200, signed.text
    assert signed.json()["expires_in"] == 60
    download = supa.get(signed.json()["url"])
    assert download.content == b"Week one notes.\n"
    assert download.headers["Content-Disposition"].startswith("attachment")

    assert api.get("/v1/courses", headers=other).json() == []
    for method, path, body in [("GET", course, None), ("PATCH", course, {"title": "Changed"}),                                ("GET", f"{course}/files", None), ("GET", file, None),
                               ("PATCH", file, {"display_name": "Changed.txt"}),                                ("POST", f"{file}/download", None)]:
        assert api.request(method, path, headers=other, json=body).status_code == 404
    assert put(api, course, other, uuid4()).status_code == 404

    course_id = course.rsplit("/", 1)[1]
    params = {"id": f"eq.{course_id}"}
    assert supa.get("/rest/v1/courses", headers=owner, params=params).json()[0]["id"] == course_id
    assert supa.get("/rest/v1/courses", headers=other, params=params).json() == []
    updated = supa.patch("/rest/v1/courses", headers={**other, "Prefer": "return=representation"}, params=params,
                         json={"title": "Changed"})
    assert updated.status_code == 200 and updated.json() == []
    assert supa.delete("/rest/v1/courses", headers=owner, params=params).status_code in {401, 403}

    material_params = {"id": f"eq.{material['id']}", "select": "id,object_key"}
    row = supa.get("/rest/v1/materials", headers=owner, params=material_params).json()[0]
    key = row["object_key"]
    assert supa.get("/rest/v1/materials", headers=other, params=material_params).json() == []
    assert supa.patch("/rest/v1/materials", headers=other, params=material_params,
                      json={"display_name": "Changed.txt"}).status_code in {401, 403}
    assert supa.delete("/rest/v1/materials", headers=other, params=material_params).status_code in {401, 403}
    prefix = key.rsplit("/", 1)[0]
    assert len(supa.post(f"/storage/v1/object/list/{BUCKET}", headers=owner, json={"prefix": prefix}).json()) == 1
    assert supa.post(f"/storage/v1/object/list/{BUCKET}", headers=other, json={"prefix": prefix}).json() == []
    for path in (f"/storage/v1/object/authenticated/{BUCKET}/{key}", f"/storage/v1/object/public/{BUCKET}/{key}"):
        assert not supa.get(path, headers=other).is_success
    assert not supa.post(f"/storage/v1/object/sign/{BUCKET}/{key}", headers=other, json={"expiresIn": 60}).is_success
    assert not supa.post(f"/storage/v1/object/{BUCKET}/{key}", headers={**owner, "content-type": "text/plain"}, content=b"override").is_success
    assert not supa.put(f"/storage/v1/object/{BUCKET}/{key}", headers={**other, "content-type": "text/plain"}, content=b"replace").is_success
    supa.request("DELETE", f"/storage/v1/object/{BUCKET}", headers=other, json={"prefixes": [key]})
    assert supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    assert api.delete(file, headers=owner).status_code == 204
    assert not supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    assert api.delete(course, headers=owner).status_code == 204
    assert api.get(course, headers=owner).status_code == 404
    assert api.get("/v1/folders", headers=fresh_session).json()[0]["title"] == "Algebra"


def test_upload_retries_after_object_was_written(live, monkeypatch):
    api, supa, [(_, headers, *_), _other], _, admin = live.parts
    course = create(api, headers)
    check = Supabase.exists_verified
    calls = 0

    async def fail_once(self, key, upload):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise StorageError
        return await check(self, key, upload)

    monkeypatch.setattr(Supabase, "exists_verified", fail_once)
    upload_id = uuid4()
    response = put(api, course, headers, upload_id)
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "upload_pending"
    [row] = api.get(f"{course}/files", headers=headers).json()
    assert row["status"] == "failed"
    key = supa.get("/rest/v1/materials", headers=headers, params={"id": f"eq.{row['id']}", "select": "object_key"}).json()[0]["object_key"]
    assert supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    assert not supa.post(f"/storage/v1/object/sign/{BUCKET}/{key}", headers=headers, json={"expiresIn": 60}).is_success
    recovered = put(api, course, headers, upload_id)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["id"] == row["id"] and recovered.json()["status"] == "uploaded"


def test_discard_failed_upload_removes_record_during_storage_outage_and_retries_cleanup(live, monkeypatch):
    api, supa, [(owner_id, headers, *_), (_, other, *_)], _, admin = live.parts
    course = create(api, headers)
    upload_id = uuid4()
    verify = Supabase.exists_verified
    remove = Supabase.remove

    async def verification_failed(*_):
        raise StorageError

    async def offline(*_):
        raise StorageError

    monkeypatch.setattr(Supabase, "exists_verified", verification_failed)
    assert put(api, course, headers, upload_id).status_code == 503
    [row] = api.get(f"{course}/files", headers=headers).json()
    key = f"{owner_id}/{course.rsplit('/', 1)[1]}/{row['id']}"
    path = f"{course}/files/uploads/{upload_id}"
    assert api.delete(path).status_code == 401
    assert api.delete(path, headers=other).status_code == 204
    assert len(api.get(f"{course}/files", headers=headers).json()) == 1
    monkeypatch.setattr(Supabase, "remove", offline)
    assert api.delete(path, headers=headers).status_code == 204
    assert api.delete(path, headers=headers).status_code == 204
    assert api.get(f"{course}/files", headers=headers).json() == []
    assert api.get("/v1/library/deletions", headers=headers).json()["files"] == []
    assert api.get(f"{course}/files/{row['id']}/content", headers=headers).status_code == 404
    assert supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        assert db.execute("select 1 from ai_buddy_private.storage_cleanup where object_key=%s", (key,)).fetchone()
        db.execute("update ai_buddy_private.storage_cleanup set recheck_after='1970-01-01' where object_key=%s", (key,))
    monkeypatch.setattr(Supabase, "remove", remove)
    api.portal.call(api.app.state.library.recheck_storage, 1)
    assert not supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        assert not db.execute("select 1 from ai_buddy_private.storage_cleanup where object_key=%s", (key,)).fetchone()
    monkeypatch.setattr(Supabase, "exists_verified", verify)
    completed_id = uuid4()
    assert put(api, course, headers, completed_id).status_code == 200
    assert api.delete(f"{course}/files/uploads/{completed_id}", headers=headers).status_code == 409
    assert len(api.get(f"{course}/files", headers=headers).json()) == 1


@pytest.mark.parametrize("status", ["failed", "deleting"])
def test_file_id_delete_removes_failed_and_legacy_pending_entries_during_storage_outage(live, monkeypatch, status):
    api, supa, [(owner_id, headers, *_), (_, other, *_)], _, admin = live.parts
    course = create(api, headers)

    async def offline(*_):
        raise StorageError

    monkeypatch.setattr(Supabase, "exists_verified", offline)
    assert put(api, course, headers, uuid4()).status_code == 503
    [row] = api.get(f"{course}/files", headers=headers).json()
    key = f"{owner_id}/{course.rsplit('/', 1)[1]}/{row['id']}"
    if status == "deleting":
        with psycopg.connect(Settings().database_url.get_secret_value()) as db:
            db.execute("select set_config('ai_buddy.owner_id', %s, true)", (owner_id,))
            db.execute("update public.materials set status='deleting' where id=%s", (row['id'],))
    remove = Supabase.remove
    monkeypatch.setattr(Supabase, "remove", offline)
    path = f"{course}/files/{row['id']}"
    assert api.delete(path).status_code == 401
    assert api.delete(path, headers=other).status_code == 204
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        db.execute("select set_config('ai_buddy.owner_id', %s, true)", (owner_id,))
        assert db.execute("select 1 from public.materials where id=%s", (row['id'],)).fetchone()
    assert api.delete(path, headers=headers).status_code == 204
    assert api.delete(path, headers=headers).status_code == 204
    assert api.get(f"{course}/files", headers=headers).json() == []
    assert api.get('/v1/library/deletions', headers=headers).json()['files'] == []
    assert api.get(path + '/content', headers=headers).status_code == 404
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        assert db.execute("select 1 from ai_buddy_private.storage_cleanup where object_key=%s", (key,)).fetchone()
        db.execute("update ai_buddy_private.storage_cleanup set recheck_after='1970-01-01' where object_key=%s", (key,))
    monkeypatch.setattr(Supabase, "remove", remove)
    api.portal.call(api.app.state.library.recheck_storage, 1)
    assert not supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success


def test_invalid_storage_credentials_do_not_create_failed_files(live):
    api, _, [(_, headers, *_), _other], _, _ = live.parts
    course = create(api, headers)
    storage = api.app.state.supabase
    correct_headers = storage.write_headers
    storage.write_headers = {"apikey": "invalid", "Authorization": "Bearer invalid"}
    try:
        response = put(api, course, headers, uuid4())
        assert response.status_code == 503
        assert response.json()['error']['code'] == 'uploads_unavailable'
        assert api.get(f"{course}/files", headers=headers).json() == []
    finally:
        storage.write_headers = correct_headers
    # A failed check is not cached: fixing the credential restores uploads immediately.
    assert put(api, course, headers, uuid4()).status_code == 200


def test_course_cleanup_failure_preserves_retry_state(live, monkeypatch):
    api, supa, [(_, owner, *_), _other], _, admin = live.parts
    course = create(api, owner)
    keys = []
    for name in ("one.txt", "two.txt"):
        row = put(api, course, owner, uuid4(), name=name).json()
        response = supa.get("/rest/v1/materials", headers=owner, params={"id": f"eq.{row['id']}", "select": "object_key"})
        keys.append(response.json()[0]["object_key"])
    remove = Supabase.remove
    calls = 0

    async def fail_second(self, key):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise StorageError
        await remove(self, key)

    monkeypatch.setattr(Supabase, "remove", fail_second)
    response = api.delete(course, headers=owner)
    assert response.status_code == 503 and response.json()["error"]["code"] == "cleanup_pending"
    assert api.get(f"{course}/files", headers=owner).json() == []
    assert api.get("/v1/library/deletions", headers=owner).json()["folders"]
    assert put(api, course, owner, uuid4()).status_code == 404
    assert api.delete(course, headers=owner).status_code == 204
    assert all(not supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success for key in keys)


def test_concurrent_retries_share_one_material(live):
    api, _, [(_, owner, *_), _other], _, _ = live.parts
    course = create(api, owner)
    upload_id = uuid4()
    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(put, api, course, owner, upload_id) for _ in range(2)]
        responses = [attempt.result() for attempt in attempts]
    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json()["id"] == responses[1].json()["id"]
    assert len(api.get(f"{course}/files", headers=owner).json()) == 1


def test_library_placement_preserves_sources_and_blocks_cross_user_moves(live):
    api, _, [(_, owner, *_), (_, other, *_)], _, _ = live.parts
    folder = create(api, owner, "Readings").rsplit("/", 1)[1]
    foreign = create(api, other, "Someone else's folder").rsplit("/", 1)[1]
    assert api.post("/v1/folders", headers=owner, json={"title": "Child", "parent_id": foreign}).status_code == 404
    child = api.post("/v1/folders", headers=owner, json={"title": "Child", "parent_id": folder}).raise_for_status().json()
    child_id = child["id"]
    upload = put(api, f"/v1/courses/{folder}", owner, uuid4()).raise_for_status().json()
    move = f"/v1/library/files/{upload['id']}/folder"
    assert api.put(f"/v1/folders/{folder}", headers=owner, json={"title": "Readings", "parent_id": child_id}).status_code == 409
    assert api.put(move, headers=owner, json={"folder_id": foreign}).status_code == 404
    assert api.put(move, headers=other, json={"folder_id": foreign}).status_code == 404
    assert api.put(move, headers=owner, json={"folder_id": child_id}).status_code == 204
    listed = api.get(f"/v1/library/files?folder={child_id}", headers=owner).raise_for_status().json()
    assert [(item["id"], item["course_id"]) for item in listed] == [(upload["id"], folder)]
    assert api.get(f"/v1/courses/{folder}/files/{upload['id']}/content", headers=owner).is_success
    endpoint = f"/v1/folders/{folder}/deletion"
    assert [item["id"] for item in api.get(endpoint, headers=owner).json()] == [upload["id"]]
    assert api.post(endpoint, headers=owner, json={"file_ids": []}).status_code == 409
    assert api.post(endpoint, headers=owner, json={"file_ids": [upload["id"]]}).json() == {"complete": True}
    assert api.get("/v1/folders", headers=owner).json() == []
    assert api.get("/v1/library/files", headers=owner).json() == []


def test_study_plan_persists_task_changes_and_isolates_accounts(live):
    api, _, [(_, owner, *_), (_, other, *_)], _, _ = live.parts
    folder = create(api, owner, "Linear algebra").rsplit("/", 1)[1]
    today = date.today()
    body = {"starts_on": today.isoformat(), "exam_on": (today + timedelta(days=7)).isoformat(),
            "minutes_per_day": 30, "session_minutes": 25, "folder_ids": [folder], "revision": 0}
    path = "/v1/study-plan"
    assert api.post(path, headers=other, json=body).status_code == 404
    assert api.post(path, headers=owner, json={**body, "session_minutes": 45}).status_code == 422
    plan = api.post(path, headers=owner, json=body).raise_for_status().json()
    [task] = plan["tasks"]
    assert (task["folder_id"], task["reason"], task["minutes"]) == (folder, "materials", 25)
    edit = {"revision": plan["revision"], "status": "completed", "title": "Review eigenvalues", "day": task["day"]}
    task_path = f"{path}/tasks/{task['id']}"
    assert api.put(task_path, headers=other, json=edit).status_code == 409
    changed = api.put(task_path, headers=owner, json=edit).raise_for_status().json()
    assert changed["tasks"][0]["status"] == "completed"
    assert api.get(path, headers=owner).json() == changed
    assert api.get(path, headers=other).json() is None
    assert api.put(task_path, headers=owner, json=edit).status_code == 409
