"""Real Auth, Storage, worker retrieval, PostgreSQL ownership and learning state."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from threading import Event
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import psycopg

from ai_buddy.config import Settings
from ai_buddy.database import connection_pool
from ai_buddy.knowledge.providers import Offline, OpenAI, ProviderError
from ai_buddy.learning.explanations import explanation_once
from test_integration import create, live, put, pytestmark  # noqa: F401
from test_knowledge_integration import ingest, question, thread_path, worker  # noqa: F401
from test_learning import STUDY_TEXT


def endpoints(live):
    api, _, [(_, auth, *_), (_, stranger, *_)], _, _ = live.parts
    course = create(api, auth, "Ecology")
    return api, auth, stranger, course, course + "/learning"


def generate(api, base, auth, **payload):
    r = api.post(base + "/jobs", headers=auth, json={"request_id": str(uuid4()), **payload})
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "pending"
    return api.get(f"{base}/jobs/{r.json()['id']}", headers=auth).raise_for_status().json()


def material(api, course, auth, worker):
    row = put(api, course, auth, uuid4(), STUDY_TEXT.encode(), "Ecology.txt").raise_for_status().json()
    ingest(worker)
    return row["id"]


def topic(api, base, auth, source):
    return api.post(base + "/topics", headers=auth, json={"name": "Ecosystems", "objectives": ["Explain succession"],
                    "source_ids": [source]}).raise_for_status().json()


def test_explanations_resume_by_unit_and_cache_by_revision(live, worker):
    api, auth, stranger, course, _ = endpoints(live)
    text = "# Energy\nSolar cells generate an electric current.\n# Energy storage\nBatteries store chemical energy."
    source = put(api, course, auth, uuid4(), text.encode(), "Energy.md").raise_for_status().json()["id"]
    ingest(worker)
    path = f"{course}/files/{source}/explanations"
    catalog = api.get(path + "/catalog", headers=auth).raise_for_status().json()
    assert [unit["locator"]["section"] for unit in catalog["units"]] == ["Energy", "Energy storage"]
    settings = {"language": "ko", "detail": "standard", "request_id": str(uuid4())}
    job = api.post(path, headers=auth, json=settings).raise_for_status().json()
    assert api.post(path, headers=auth, json=settings).json()["id"] == job["id"]
    job_path = f"{path}/{job['id']}"
    assert api.get(job_path, headers=stranger).status_code == 404
    assert api.put(job_path, headers=auth, json={"action": "pause"}).json()["status"] == "paused"

    async def advance():
        pool = connection_pool(worker.worker_database_url.get_secret_value(), 2)
        async with pool:
            return await explanation_once(pool, Offline(), worker)

    async def abandon_second_step():
        pool = connection_pool(worker.worker_database_url.get_secret_value(), 2)
        async with pool, pool.connection() as conn:
            return await (await conn.execute("select * from ai_buddy_private.claim_explanation('offline','offline:explanation-1')")).fetchone()

    assert asyncio.run(advance()) is False
    assert api.put(job_path, headers=auth, json={"action": "resume"}).json()["status"] == "active"
    assert asyncio.run(advance()) is True
    first, second = api.get(job_path, headers=auth).raise_for_status().json()["units"]
    assert first["status"] == "ready" and second["status"] == "queued"
    abandoned = asyncio.run(abandon_second_step())
    # Simulate lease expiry without adding a real-time delay to the integration suite.
    with psycopg.connect(Settings().database_url.get_secret_value()) as conn:
        owner_id = live.parts[2][0][0]
        conn.execute("select set_config('ai_buddy.owner_id', %s, true)", (owner_id,))
        conn.execute("""update ai_buddy_private.explanation_units set lease_until = now() - interval '1 second'
            where id = %s""", (abandoned["id"],))
    assert asyncio.run(advance()) is True
    result = api.get(job_path, headers=auth).raise_for_status().json()["units"]
    assert result[0] == first
    assert result[1]["status"] == "ready" and "오프라인" in result[1]["result"]["summary"]
    cached = api.post(path, headers=auth, json={**settings, "request_id": str(uuid4())}).raise_for_status().json()
    assert all(unit["status"] == "ready" for unit in cached["units"])


def test_notes_revision_replay_user_isolation_and_delete(live):
    api, auth, stranger, _, base = endpoints(live)
    note = api.post(base + "/notes", headers=auth, json={}).raise_for_status().json()
    path = base + "/notes/" + note["id"]
    other_course = create(api, stranger, "Other")
    other_path = other_course + "/learning/notes/" + note["id"]
    assert api.get(path, headers=stranger).status_code == 404
    assert api.get(other_path, headers=stranger).status_code == 404
    assert api.get(path).status_code == 401
    payload = {"title": "A private equation", "revision": 1, "mutation_id": str(uuid4()),
               "document": {"type": "doc", "content": [{"type": "blockMath", "attrs": {"latex": "a^2 + b^2"}}]}}
    save = api.put(path, headers=auth, json=payload).raise_for_status().json()
    assert save["revision"] == 2 and save["document"] == payload["document"]
    assert api.put(path, headers=auth, json=payload).raise_for_status().json() == save
    assert api.put(path, headers=auth, json={**payload, "title": "A stale change", "mutation_id": str(uuid4())}).status_code == 409
    assert api.put(path, headers=auth, json={**payload, "revision": 2, "document":
        {"type": "doc", "content": [{"type": "image", "attrs": {"src": "https://example.com/hidden"}}]}}).status_code == 422
    assert api.get(base + "/notes?q=equation", headers=auth).json()[0]["id"] == note["id"]
    duplicate = api.post(base + "/notes", headers=auth, json={"duplicate_id": note["id"]}).raise_for_status().json()
    assert duplicate["document"] == payload["document"]
    assert api.delete(path + "?revision=1", headers=auth).status_code == 409
    assert api.delete(path + "?revision=2", headers=auth).status_code == 204
    assert api.get(path, headers=auth).status_code == 404


def test_private_note_attachments_use_existing_material_lifecycle(live):
    api, auth, stranger, course, base = endpoints(live)
    note = api.post(base + "/notes", headers=auth, json={}).raise_for_status().json()
    path = f"{base}/notes/{note['id']}/attachments"
    file = put(api, course, auth, uuid4(), name="Attach.txt").raise_for_status().json()
    foreign = create(api, stranger, "Different course")
    other = put(api, foreign, stranger, uuid4(), name="Private.txt").raise_for_status().json()
    assert api.put(f"{path}/{other['id']}", headers=auth).status_code == 404
    assert api.put(f"{path}/{file['id']}", headers=stranger).status_code == 404
    assert api.put(f"{path}/{file['id']}", headers=auth).status_code == 204
    assert api.put(f"{path}/{file['id']}", headers=auth).status_code == 204
    assert api.get(path, headers=auth).json() == [{"id": file["id"], "display_name": "Attach.txt"}]
    copy = api.post(base + "/notes", headers=auth, json={"duplicate_id": note["id"]}).raise_for_status().json()
    copy_path = f"{base}/notes/{copy['id']}/attachments"
    assert api.get(copy_path, headers=auth).json() == api.get(path, headers=auth).json()
    assert api.delete(f"{copy_path}/{file['id']}", headers=auth).status_code == 204
    assert api.get(copy_path, headers=auth).json() == []
    assert api.delete(f"{course}/files/{file['id']}", headers=auth).status_code == 204
    assert api.get(path, headers=auth).json() == []


def test_grounded_drafts_tutor_copy_and_source_lifecycle(live, worker):
    api, auth, _, course, base = endpoints(live)
    source = material(api, course, auth, worker)
    draft = generate(api, base, auth, kind="notes", mode="formulas", source_ids=[source])
    assert draft["status"] == "complete", draft
    assert draft["input_tokens"] > 0 and draft["output_tokens"] > 0
    print("learning notes:", json.dumps({key: draft[key] for key in ("elapsed_ms", "input_tokens", "output_tokens")}))
    assert api.get(base + "/notes", headers=auth).json() == []
    note = api.post(base + "/notes", headers=auth, json={"draft_id": draft["id"]}).raise_for_status().json()
    assert note["citations"][0]["available"] and note["citations"][0]["material_id"] == source
    turn = question(api, thread_path(api, course, auth), auth, "What is an ecosystem?", [source])
    assert turn["status"] == "complete", turn
    copied = api.post(base + "/notes", headers=auth, json={"tutor_turn_id": turn["id"]}).raise_for_status().json()
    assert copied["citations"][0]["chunk_id"] == turn["citations"][0]["chunk_id"]
    api.post(f"{course}/files/{source}/processing", headers=auth).raise_for_status()
    ingest(worker)
    changes = api.get(f"{base}/notes/{note['id']}", headers=auth).raise_for_status().json()
    assert not changes["citations"][0]["available"] and changes["citations"][0]["excerpt"] is None
    response = api.get(f"{base}/jobs/{draft['id']}", headers=auth).raise_for_status().json()
    assert response["error_code"] == "sources_changed" and "result" not in response
    assert api.post(base + "/notes", headers=auth, json={"draft_id": draft["id"]}).status_code == 409
    regenerated = generate(api, base, auth, kind="notes", source_ids=[source])
    assert regenerated["status"] == "complete"
    api.delete(f"{course}/files/{source}", headers=auth).raise_for_status()
    assert api.get(f"{base}/jobs/{regenerated['id']}", headers=auth).json()["error_code"] == "sources_changed"


def test_quiz_confidentiality_assessment_and_evidence_idempotency(live, worker):
    api, auth, stranger, course, base = endpoints(live)
    source = material(api, course, auth, worker)
    target = topic(api, base, auth, source)
    job = generate(api, base, auth, kind="quiz", source_ids=[source], objective_ids=[target["objectives"][0]["id"]])
    assert job["status"] == "complete", job
    quiz = job["result"]["artifact_id"]
    start = {"request_id": str(uuid4())}
    r = api.post(f"{base}/quizzes/{quiz}/attempts", headers=auth, json=start).raise_for_status().json()
    assert api.post(f"{base}/quizzes/{quiz}/attempts", headers=auth, json=start).json()["id"] == r["id"]
    p = f"{base}/attempts/{r['id']}"
    assert api.get(p, headers=stranger).status_code == 404
    detail = api.get(p, headers=auth).raise_for_status().json()
    assert len(detail["questions"]) == 5
    assert all(not ({"accepted", "rubric", "grade", "citations", "explanation"} & set(q)) for q in detail["questions"])
    assert all(q["objective_id"] == target["objectives"][0]["id"] for q in detail["questions"])
    quiz_questions = detail["questions"]
    first = {"revision": detail["revision"], "answer": quiz_questions[0]["options"][0]}
    answer_path = p + "/answers/" + quiz_questions[0]["id"]
    saved = api.put(answer_path, headers=auth, json=first).raise_for_status().json()
    assert api.put(answer_path, headers=auth, json=first).json()["revision"] == saved["revision"]
    assert api.put(answer_path, headers=auth, json={**first, "answer": quiz_questions[0]["options"][1]}).status_code == 409
    resumed = api.get(p, headers=auth).raise_for_status().json()
    assert resumed["questions"][0]["answer"] == first["answer"]
    revision = resumed["revision"]
    for item in resumed["questions"][1:]:
        payload = {"revision": revision, "answer": item["options"][0] if item["options"] else "", "flagged": item["ordinal"] == 3}
        revision = api.put(p + "/answers/" + item["id"], headers=auth, json=payload).raise_for_status().json()["revision"]
    submission = {"request_id": str(uuid4()), "revision": revision}
    with ThreadPoolExecutor(max_workers=2) as executor:
        f1, f2 = [executor.submit(api.post, p + "/submit", headers=auth, json=submission) for _ in range(2)]
        assert f1.result().raise_for_status().json() == f2.result().raise_for_status().json()
    final = api.get(p, headers=auth).raise_for_status().json()
    assert final["status"] == "submitted" and final["questions"][0]["accepted"]
    assert final["questions"][0]["citations"][0]["available"]
    assert final["questions"][3]["grade"]["method"] == "ungradable"
    assert api.put(answer_path, headers=auth, json=first).status_code == 409
    progress = api.get(base + "/progress", headers=auth).raise_for_status().json()
    assert progress["topics"][0]["graded_questions"] == 4 and progress["topics"][0]["attempts"] == 1
    assert progress["attempts"][0]["id"] == r["id"]
    assert progress["version"] == 2 and progress["topics"][0]["flagged_questions"] == 1
    mistakes = api.get(base + "/mistakes", headers=auth).raise_for_status().json()
    assert mistakes and all(item["attempt_id"] == r["id"] and item["grade"]["maximum_points"] > 0 for item in mistakes)
    assert api.get(base + "/mistakes", headers=stranger).status_code == 404
    retake = api.post(f"{base}/quizzes/{quiz}/attempts", headers=auth, json={"request_id": str(uuid4())}).json()
    assert retake["id"] != r["id"] and retake["status"] == "in_progress"
    second = f"{base}/attempts/{retake['id']}"
    new_revision = retake["revision"]
    for item in final["questions"]:
        response = api.put(f"{second}/answers/{item['id']}", headers=auth,
                           json={"revision": new_revision, "answer": item["accepted"][0]})
        new_revision = response.raise_for_status().json()["revision"]
    assert api.post(f"{second}/submit", headers=auth, json={"request_id": str(uuid4()), "revision": new_revision}).json()["score"] == 100
    repeated = api.get(base + "/progress", headers=auth).raise_for_status().json()["topics"][0]
    assert repeated["score"] == progress["topics"][0]["score"]
    assert repeated["repeated_questions"] == len(final["questions"])
    print("learning quiz:", json.dumps({key: job[key] for key in ("elapsed_ms", "input_tokens", "output_tokens")}))


def test_cards_topics_and_review_history(live, worker):
    api, auth, _, course, base = endpoints(live)
    source = material(api, course, auth, worker)
    current = topic(api, base, auth, source)
    assert api.post(base + "/topics", headers=auth, json={"name": "ecosystem"}).status_code == 409
    extraction = generate(api, base, auth, kind="topics", source_ids=[source])
    assert extraction["status"] == "complete", extraction
    accepted = api.post(f"{base}/topics/from-job/{extraction['id']}", headers=auth).raise_for_status().json()
    assert len(accepted) >= 2 and all(row["citations"][0]["available"] for row in accepted)
    deck_job = generate(api, base, auth, kind="cards", source_ids=[source], topic_ids=[current["id"]])
    assert deck_job["status"] == "complete", deck_job
    path = f"{base}/decks/{deck_job['result']['artifact_id']}"
    cards = api.get(path + "/cards", headers=auth).raise_for_status().json()
    assert len(cards) == 5 and cards[0]["citations"][0]["available"]
    session = api.post(path + "/reviews/sessions", headers=auth).raise_for_status().json()
    assert api.post(path + "/reviews/sessions", headers=auth).json()["id"] == session["id"]
    review_path = f"{path}/reviews/sessions/{session['id']}/cards/{cards[0]['id']}"
    review = api.put(review_path, json={"rating": "good"}, headers=auth).raise_for_status().json()
    assert (datetime.fromisoformat(review["due_at"]) - datetime.fromisoformat(review["reviewed_at"])).days == 3
    assert api.put(review_path, json={"rating": "good"}, headers=auth).json()["id"] == review["id"]
    assert api.put(review_path, json={"rating": "easy"}, headers=auth).status_code == 409
    assert api.delete(path + "/cards/" + cards[0]["id"], headers=auth).status_code == 204
    assert len(api.get(path + "/reviews", headers=auth).json()) == 1
    assert api.post(f"{path}/reviews/sessions/{session['id']}/finish", headers=auth).is_success
    manual = api.post(path + "/cards", headers=auth, json={"front": "What?", "back": "Answer"}).raise_for_status().json()
    manual = api.put(path + "/cards/" + manual["id"], headers=auth,
                     json={"front": "What now?", "back": "A different answer"}).raise_for_status().json()
    assert manual["front"] == "What now?"
    rows = api.get(base + "/progress", headers=auth).raise_for_status().json()["topics"]
    record = next(row for row in rows if row["id"] == current["id"])
    assert record["score"] is None and record["review_count"] == 1 and record["level"] == "no_evidence"
    destination = next(row for row in accepted if row["id"] != current["id"])
    assert api.post(f"{base}/topics/{current['id']}/merge", headers=auth, json={"target_id": destination["id"]}).status_code == 204
    rows = api.get(base + "/progress", headers=auth).json()["topics"]
    assert next(row for row in rows if row["id"] == destination["id"])["review_count"] == 1
    print("learning flashcards:", json.dumps({key: deck_job[key] for key in ("elapsed_ms", "input_tokens", "output_tokens")}))


def test_provider_retry_timeout_cancel_and_consent(live, worker, monkeypatch):
    api, auth, _, course, base = endpoints(live)
    source = material(api, course, auth, worker)
    knowledge = api.app.state.knowledge
    cfg = knowledge.settings.model_copy(update={"openai_api_key": None, "knowledge_provider": "openai"})
    provider = OpenAI(cfg, httpx.AsyncClient())
    monkeypatch.setattr(knowledge, "provider", provider)
    local = Offline()
    fake = AsyncMock(side_effect=[ProviderError("provider_unavailable", transient=True), TimeoutError()])
    monkeypatch.setattr(provider, "structured", fake)
    request = {"request_id": str(uuid4()), "kind": "notes", "source_ids": [source]}
    assert api.post(base + "/jobs", headers=auth, json=request).status_code == 403
    assert not fake.called
    consent = f"{course}/knowledge/config"
    api.put(consent, headers=auth, json={"allow_openai": True}).raise_for_status()
    job = api.post(base + "/jobs", headers=auth, json=request).raise_for_status().json()
    assert api.get(f"{base}/jobs/{job['id']}", headers=auth).json()["error_code"] == "provider_timeout"
    assert fake.call_count == 2
    assert api.post(base + "/jobs", headers=auth, json=request).json()["id"] == job["id"]
    assert api.post(base + "/jobs", headers=auth, json={**request, "kind": "quiz"}).status_code == 409

    entered = Event()
    release = Event()

    async def pause(*args):
        entered.set()
        while not release.is_set():
            await asyncio.sleep(.02)
        return await local.structured(*args)

    monkeypatch.setattr(provider, "structured", pause)
    path = f"{base}/jobs/{job['id']}/retry"
    with ThreadPoolExecutor(max_workers=1) as threads:
        try:
            background = threads.submit(api.post, path, headers=auth, json={"request_id": str(uuid4())})
            assert entered.wait(timeout=5)
            pending = next(row for row in api.get(base + "/jobs", headers=auth).json() if row["status"] == "pending")
            assert api.post(base + "/jobs", headers=auth, json={**request, "request_id": str(uuid4())}).status_code == 409
            assert api.delete(f"{base}/jobs/{pending['id']}", headers=auth).json()["status"] == "canceled"
        finally:
            release.set()
        assert background.result().status_code == 202
    assert api.get(f"{base}/jobs/{pending['id']}", headers=auth).json()["status"] == "canceled"

    entered.clear()
    release.clear()
    with ThreadPoolExecutor(max_workers=1) as threads:
        try:
            background = threads.submit(api.post, path, headers=auth, json={"request_id": str(uuid4())})
            assert entered.wait(timeout=5)
            latest = next(row for row in api.get(base + "/jobs", headers=auth).json() if row["status"] == "pending")
            api.put(consent, headers=auth, json={"allow_openai": False}).raise_for_status()
            api.put(consent, headers=auth, json={"allow_openai": True}).raise_for_status()
        finally:
            release.set()
        assert background.result().status_code == 202
    assert api.get(f"{base}/jobs/{latest['id']}", headers=auth).json()["error_code"] == "external_consent_changed"


def test_semantic_attempt_persists_and_offline_abstains(live, worker, monkeypatch):
    api, auth, _, course, base = endpoints(live)
    source = material(api, course, auth, worker)
    job = generate(api, base, auth, kind="quiz", source_ids=[source], question_types=["short"])
    assert job["status"] == "complete", job
    attempt = api.post(f"{base}/quizzes/{job['result']['artifact_id']}/attempts", headers=auth,
                       json={"request_id": str(uuid4())}).raise_for_status().json()
    path = f"{base}/attempts/{attempt['id']}"
    question_id = api.get(path, headers=auth).raise_for_status().json()["questions"][0]["id"]
    saved = api.put(f"{path}/answers/{question_id}", headers=auth, json={
        "revision": attempt["revision"], "answer": "It includes an interaction between life and the environment.",
    }).raise_for_status().json()
    r = api.post(path + "/submit", headers=auth, json={"revision": saved["revision"], "request_id": str(uuid4())})
    assert r.raise_for_status().json()["status"] == "grading"
    result = api.get(path, headers=auth).raise_for_status().json()
    assert result["status"] == "submitted" and result["questions"][0]["grade"]["method"] == "ungradable"
    assert result["questions"][0]["answer"] == "It includes an interaction between life and the environment."
    job = api.get(f"{base}/jobs/{result['grading_job_id']}", headers=auth).raise_for_status().json()
    assert job["kind"] == "grade" and job["status"] == "complete"
    print("learning rubric:", json.dumps({key: job[key] for key in ("elapsed_ms", "input_tokens", "output_tokens")}))

    retake = api.post(f"{base}/quizzes/{attempt['quiz_id']}/attempts",
                      headers=auth, json={"request_id": str(uuid4())}).raise_for_status().json()
    new_path = f"{base}/attempts/{retake['id']}"
    saved = api.put(f"{new_path}/answers/{question_id}", headers=auth,
                    json={"revision": retake["revision"], "answer": "A paraphrase."}).raise_for_status().json()
    monkeypatch.setattr(api.app.state.knowledge, "provider", None)
    no_provider = api.post(new_path + "/submit", headers=auth, json={
        "revision": saved["revision"], "request_id": str(uuid4()),
    }).raise_for_status().json()
    assert no_provider["status"] == "submitted"
    excluded = api.get(new_path, headers=auth).raise_for_status().json()["questions"][0]["grade"]
    assert excluded["method"] == "ungradable" and "unavailable" in excluded["explanation"]
