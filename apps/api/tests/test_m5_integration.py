import json
from uuid import uuid4

import psycopg
import pytest

from ai_buddy.ai import MODELS
from ai_buddy.config import BUCKET, Settings
from ai_buddy.errors import StorageError
from ai_buddy.supabase import Supabase
from m5_provider import TEST_KEY
from test_integration import create, live, put, pytestmark  # noqa: F401


def connect(api, headers, provider="openai", key=TEST_KEY):
    payload = {"model": MODELS[provider][0].id, "key": key}
    return api.put(f"/v1/ai/connections/{provider}", headers=headers, json=payload)


def start(api, headers, **body):
    return api.post("/v1/chat", headers=headers, json=body).raise_for_status().json()["id"]


def send(api, headers, thread, question, **body):
    return api.post(f"/v1/chat/{thread}/turns", headers=headers,
                    json={"request_id": str(uuid4()), "question": question, **body})


def frames(reply):
    reply.raise_for_status()
    return [json.loads(line) for line in reply.iter_lines()]


def process(api, file, owner):
    while True:
        response = api.post(f"{file}/processing", headers=owner).raise_for_status().json()
        if response["phase"] != "queued":
            return response


@pytest.mark.parametrize("provider", list(MODELS))
def test_auth_encrypted_keys_isolation_default_and_replacement(live, provider, caplog):
    api, supa, [(owner_id, owner, email, password), (other_id, other, *_rest)], sign_in, _ = live.parts
    model = MODELS[provider][0].id
    assert api.put(f"/v1/ai/connections/{provider}", json={"key": TEST_KEY, "model": model}).status_code == 401
    invalid = connect(api, owner, provider, "invalid-private-key")
    assert invalid.status_code == 401
    assert "invalid-private-key" not in invalid.text
    saved = connect(api, owner, provider)
    assert saved.status_code == 200, saved.text
    assert TEST_KEY not in saved.text
    assert saved.json()["default_provider"] == provider
    assert saved.json()["connections"][0]["masked"].endswith("1234")
    fresh = {**owner, "Authorization": f"Bearer {sign_in(email, password)}"}
    assert api.get("/v1/ai/connections", headers=fresh).json()["connections"] == saved.json()["connections"]
    assert api.get("/v1/ai/connections", headers=other).json()["connections"] == []
    assert api.delete(f"/v1/ai/connections/{provider}", headers=other).status_code == 204
    assert api.put("/v1/ai/default", headers=other, json={"provider": provider}).status_code == 409
    assert supa.get("/rest/v1/ai_credentials", headers=other).status_code == 404
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        db.execute("select set_config('ai_buddy.owner_id', %s, true)", (other_id,))
        assert db.execute("select count(*) from ai_buddy_private.ai_credentials").fetchone() == (0,)
        db.execute("select set_config('ai_buddy.owner_id', %s, true)", (owner_id,))
        nonce, ciphertext = db.execute("select nonce,ciphertext from ai_buddy_private.ai_credentials").fetchone()
        assert len(nonce) == 12 and TEST_KEY.encode() not in ciphertext
    thread = start(api, owner)
    reply = frames(send(api, fresh, thread, "echo-test"))
    assert reply[-1]["turn"]["provider"] == provider
    assert TEST_KEY not in json.dumps(reply) and TEST_KEY not in caplog.text
    assert "[redacted]" in reply[-1]["turn"]["answer"]
    assert api.get(f"/v1/chat/{thread}/turns", headers=other).status_code == 404
    replacement = connect(api, owner, provider, "synthetic-replacement-5678")
    assert replacement.json()["connections"][0]["masked"].endswith("5678")
    second = "gemini" if provider != "gemini" else "openai"
    assert len(connect(api, owner, second).json()["connections"]) == 2
    assert api.put("/v1/ai/default", headers=owner, json={"provider": second}).json()["default_provider"] == second
    assert api.delete(f"/v1/ai/connections/{second}", headers=fresh).status_code == 204
    assert send(api, owner, thread, "a new question").status_code == 409
    assert len(api.get(f"/v1/chat/{thread}/turns", headers=fresh).json()) == 1


def test_document_folder_progress_source_coverage_and_deletion(live, monkeypatch):
    api, supa, [(owner_id, owner, *_), (_, other, *_)], _, admin = live.parts
    connect(api, owner).raise_for_status()
    course = create(api, owner)
    course_id = course.rsplit("/", 1)[1]
    records = []
    for name, content in [("Plants.md", b"# Carbon\nPlants convert light into chemical energy."),
                          ("Cycles.txt", b"Carbon cycles between air, land and ocean."),
                          ("Waiting.txt", b"Material that has not been extracted.")]:
        record = put(api, course, owner, uuid4(), name=name, content=content).raise_for_status().json()
        records.append(record)
        if name != "Waiting.txt":
            assert process(api, f"{course}/files/{record['id']}", owner)["phase"] == "ready"
    first = records[0]["id"]
    file = f"{course}/files/{first}"
    doc = start(api, owner, scope="document", target_id=first)
    assert send(api, owner, doc, "What is the carbon concept?").status_code == 403
    result = frames(send(api, owner, doc, "Explain carbon", consent=True))
    assert [event["type"] for event in result].count("delta") >= 2
    result = result[-1]["turn"]
    assert len(result["sources"]) == 1 and result["sources"][0]["material_id"] == first
    assert result["sources"][0]["locator"]["kind"] == "section"
    assert api.get(f"{file}/preview", headers=other).status_code == 404
    assert api.get(f"{file}/content", headers=other).status_code == 404
    folder = start(api, owner, scope="folder", target_id=course_id)
    whole = send(api, owner, folder, "Summarize the entire folder.", consent=True)
    progress = whole.json()
    assert progress["resumable"] and len(progress["coverage"]) == 3
    step_path = f"/v1/chat/{folder}/turns/{progress['id']}/continue"
    initial = frames(api.post(step_path, headers=owner, json={"consent": True}))[-1]["turn"]
    assert sum(item["status"] != "pending" for item in initial["coverage"]) == 1
    assert api.get(f"/v1/chat/{folder}/turns", headers=owner).json()[0]["coverage"] == initial["coverage"]
    for _ in range(3):
        progress = frames(api.post(step_path, headers=owner, json={"consent": True}))[-1]["turn"]
    assert progress["status"] == "complete"
    assert {item["name"]: item["status"] for item in progress["coverage"]} == {
        "Plants.md": "covered", "Cycles.txt": "covered", "Waiting.txt": "unavailable"}
    note = api.post(f"{course}/learning/notes", headers=owner, json={"title": "My own note"}).raise_for_status().json()
    remove = Supabase.remove

    async def unavailable(self, _):
        raise StorageError

    monkeypatch.setattr(Supabase, "remove", unavailable)
    assert api.delete(file, headers=owner).status_code == 503
    assert api.get(f"{file}/content", headers=owner).status_code == 404
    assert api.get(f"{file}/preview", headers=owner).status_code == 404
    assert api.get("/v1/library/deletions", headers=owner).json()["files"][0]["id"] == first
    assert send(api, owner, doc, "Explain carbon again", consent=True).status_code == 404
    history = api.get(f"/v1/chat/{doc}/turns", headers=owner).json()
    assert history[0]["answer"] and history[0]["sources"] == [] and history[0]["error_code"] == "source_removed"
    assert api.get(f"{course}/learning/notes/{note['id']}", headers=owner).is_success
    key = f"{owner_id}/{course_id}/{first}"
    assert supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    monkeypatch.setattr(Supabase, "remove", remove)
    assert api.delete(file, headers=owner).status_code == 204
    assert api.delete(file, headers=owner).status_code == 204
    assert not supa.get(f"/storage/v1/object/info/{BUCKET}/{key}", headers=admin).is_success
    assert not supa.post(f"/storage/v1/object/{BUCKET}/{key}",
                         headers={**admin, "content-type": "text/plain"}, content=b"late write").is_success


def test_page_explanations_saved_and_reused(live):
    api, _, [(_, owner, *_), _other], _, _ = live.parts
    connect(api, owner).raise_for_status()
    course = create(api, owner)
    record = put(api, course, owner, uuid4(), content=b"One section on study skills.").raise_for_status().json()
    file = f"{course}/files/{record['id']}"
    process(api, file, owner)
    base = f"{file}/explanations"
    settings = {"language": "ko", "detail": "standard", "consent": True}
    original = api.post(base, headers=owner, json={"request_id": str(uuid4()), **settings}).raise_for_status().json()
    assert original["units"][0]["status"] == "queued"
    explained = api.post(f"{base}/{original['id']}/step", headers=owner, json={"consent": True}).raise_for_status().json()
    assert explained["units"][0]["status"] == "ready", explained
    assert "핵심 개념" in explained["units"][0]["result"]["summary"]
    cached = api.post(base, headers=owner, json={"request_id": str(uuid4()), **settings}).raise_for_status().json()
    assert cached["units"][0]["result"] == explained["units"][0]["result"]
    assert api.get(f"{file}/content", headers=owner).content == b"One section on study skills."


def test_folder_delete_preserves_moved_files_and_notes(live):
    api, _, [(_, owner, *_), _other], _, _ = live.parts
    original = create(api, owner, "Original folder")
    target = create(api, owner, "Keep this folder").rsplit("/", 1)[1]
    doc = put(api, original, owner, uuid4(), content=b"Keep me.").raise_for_status().json()
    note = api.post(f"{original}/learning/notes", headers=owner, json={"title": "Keep these notes"}).raise_for_status().json()
    move = f"/v1/library/files/{doc['id']}/folder"
    assert api.put(move, headers=owner, json={"folder_id": target}).status_code == 204
    folder = original.rsplit("/", 1)[1]
    assert api.get(f"/v1/folders/{folder}/deletion", headers=owner).json() == []
    assert api.post(f"/v1/folders/{folder}/deletion", headers=owner, json={"file_ids": []}).json() == {"complete": True}
    assert api.get(f"{original}/files/{doc['id']}/content", headers=owner).content == b"Keep me."
    assert api.get(f"{original}/learning/notes/{note['id']}", headers=owner).json()["title"] == "Keep these notes"
    assert api.get("/v1/library/activity?kind=note", headers=owner).json()[0]["id"] == note["id"]


def test_request_driven_extraction_recovers_expired_lease(live):
    api, _, [(owner_id, owner, *_), _other], _, _ = live.parts
    course = create(api, owner)
    row = put(api, course, owner, uuid4()).raise_for_status().json()
    base = f"{course}/files/{row['id']}"
    with psycopg.connect(Settings().database_url.get_secret_value()) as db:
        db.execute("select set_config('ai_buddy.owner_id', %s, true)", (owner_id,))
        db.execute("""update ai_buddy_private.knowledge_jobs set phase = 'parsing',
            lease_token = gen_random_uuid(), lease_until = now() - interval '1 minute' where material_id = %s""",
            (row["id"],))
    assert process(api, base, owner)["phase"] == "ready"
    assert api.get(f"{base}/preview", headers=owner).json()["blocks"][0]["text"] == "Week one notes."
