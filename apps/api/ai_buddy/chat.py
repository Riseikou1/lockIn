import json
import re
from collections import defaultdict
from contextlib import aclosing
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb

from .ai import Message, Provider
from .credentials import ModelName
from .database import many, one, scoped
from .errors import AppError, StorageError
from .folders import VISIBLE, visible_folder
from .knowledge.chunks import bounded_text
from .knowledge.processing import LIVE, REVISIONS
from .knowledge.providers import terms
from .knowledge.routes import SmallRequests
from .models import Payload, Profile, Title
from pydantic import Field, StringConstraints

THREADS = "ai_buddy_private.chat_threads"
TURNS = "ai_buddy_private.chat_turns"
CHUNKS = "ai_buddy_private.document_chunks"
MAX_FILES = 30
MAX_SUMMARY_STEPS = 180
TEXT = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000,
                                         pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+$")]
WHOLE = re.compile(r"(?:\b(?:entire|whole)\s+(?:selected\s+)?folder\b|\ball\s+(?:the\s+)?files\s+in\s+(?:this|the)\s+folder\b|폴더\s*전체|폴더.{0,8}모든\s*파일)", re.I)
SOURCE = re.compile(r"\[S(\d{1,4})\]")
PAGE = re.compile(r"(?:\bpage\s*(\d{1,4})|\bslide\s*(\d{1,4})|(\d{1,4})\s*(?:페이지|쪽|슬라이드))", re.IGNORECASE)


class NewThread(Payload):
    scope: Literal["general", "document", "folder"] = "general"
    target_id: UUID | None = None
    title: Title | None = None


class Rename(Payload):
    title: Title


class Consent(Payload):
    consent: bool = False


class Ask(Consent):
    request_id: UUID
    question: TEXT
    language: Literal["en", "ko"] = "en"
    provider: Provider | None = None
    model: ModelName | None = None
    attachments: list[UUID] = Field(default_factory=list, max_length=4)
    vision: bool = False
    summarize_folder: bool = False


def missing():
    return AppError(404, "chat_not_found", "This conversation or message could not be found.")


def consent_required():
    return AppError(403, "document_consent_required", "Allow LockIn to share these study materials with the selected provider.")


def output_language(row):
    return "Write the answer in Korean." if row["language"] == "ko" else "Write the answer in English."


def public_turn(row):
    manifest = row.get("manifest")
    return {**{key: row[key] for key in (
        "id", "question", "answer", "provider", "model", "language", "status", "error_code", "sources",
        "attachments", "allow_vision", "usage", "created_at"
    )}, "resumable": bool(manifest is not None and row["status"] == "pending"),
        "coverage": [{k: item[k] for k in ("id", "name", "status")} for item in (manifest or [])]}


def stream_event(kind, **fields):
    return json.dumps({"type": kind, **fields}, default=str, ensure_ascii=False) + "\n"


def response(generator):
    return StreamingResponse(generator, media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


async def get_thread(conn, thread):
    row = await one(conn, f"select * from {THREADS} where id = %s", (thread,))
    if not row:
        raise missing()
    return row


async def eligible(conn, ids):
    return await many(conn, f"""select m.*, r.id as revision, r.warnings, r.parser_config
        from public.materials m left join {REVISIONS} r on r.material_id = m.id
        where m.id = any(%s::uuid[]) and {LIVE} order by m.display_name, m.id""", (ids,))


async def folder_files(conn, folder):
    await visible_folder(conn, folder)
    return await many(conn, f"""with recursive tree(id) as (
        select %s::uuid
        union all select c.id from public.courses c join tree t on t.id = c.parent_id
        where c.status = 'active' and c.trashed_at is null and not c.library_removed
    )
    select m.*, r.id as revision, r.warnings, r.parser_config from public.materials m
      join tree t on coalesce(m.library_folder_id, m.course_id) = t.id
      left join {REVISIONS} r on r.material_id = m.id
    where m.status <> 'deleting' order by m.display_name, m.id limit %s""", (folder, MAX_FILES + 1))


def source_entry(item, label, locator):
    return {"label": label, "material_id": str(item["id"]), "course_id": str(item["course_id"]),
            "filename": item["display_name"], "locator": locator}


def page_number(question):
    found = PAGE.search(question)
    return int(next(value for value in found.groups() if value)) if found else None


class Chat:
    def __init__(self, pool, credentials, processing):
        self.pool = pool
        self.credentials = credentials
        self.processing = processing

    async def reserve(self, owner, thread, ask):
        async with scoped(self.pool, owner) as conn:
            await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 59152))", (str(owner),))
            chat = await get_thread(conn, thread)
            existing = await one(conn, f"select * from {TURNS} where id = %s and thread_id = %s", (ask.request_id, thread))
            if existing:
                if existing["question"] != ask.question:
                    raise AppError(409, "idempotency_conflict", "Start a new request for a different message.")
                return chat, existing, False
            recent = await one(conn, f"""select count(*) as total from {TURNS}
                where created_at > now() - interval '1 hour'""")
            if recent["total"] >= 40:
                raise AppError(429, "chat_rate_limit", "The hourly chat limit has been reached.")
            if (chat["scope"] != "general" or ask.attachments) and not ask.consent:
                raise consent_required()
            provider, model = await self.credentials.selection(conn, ask.provider, ask.model)
            if chat["scope"] == "document":
                files = await eligible(conn, [chat["target_id"]])
                if not files:
                    raise AppError(404, "source_not_found", "The selected document is no longer available.")
            elif chat["scope"] == "folder":
                files = await folder_files(conn, chat["target_id"])
            else:
                files = []
            attachments = await eligible(conn, list(set(ask.attachments)))
            if len(attachments) != len(set(ask.attachments)):
                raise AppError(404, "source_not_found", "An attached document is no longer available.")
            summarize = ask.summarize_folder or chat["scope"] == "folder" and bool(WHOLE.search(ask.question))
            if summarize and (chat["scope"] != "folder" or ask.attachments):
                raise AppError(422, "invalid_folder_summary", "Choose a folder without extra attachments for a whole-folder summary.")
            if summarize and len(files) > MAX_FILES:
                raise AppError(422, "folder_summary_limit", "Choose a folder with at most 30 files for a whole-folder summary.")
            if not summarize:
                files = [file for file in files if file["status"] == "uploaded"]
            files = list({file["id"]: file for file in [*attachments, *files[:MAX_FILES]]}.values())
            if chat["scope"] == "folder" and not files:
                raise AppError(422, "folder_empty", "This folder has no study materials.")
            # Take the same material row lock as deletion. The deletion trigger
            # can then invalidate this turn before any response is published.
            if files:
                await conn.execute("""select id from public.materials where id = any(%s::uuid[])
                    order by id for share""", ([file["id"] for file in files],))
            manifest = None
            if summarize:
                manifest = [{"id": str(file["id"]), "name": file["display_name"], "status": "pending",
                             "offset": 0, "summary": "", "revision": str(file["revision"] or "")} for file in files]
            row = await one(conn, f"""insert into {TURNS}
                (id,owner_id,thread_id,question,provider,model,language,source_ids,attachments,allow_vision,manifest)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
                (ask.request_id, owner, thread, ask.question, provider, model, ask.language,
                 [file["id"] for file in files], ask.attachments, ask.vision, Jsonb(manifest) if manifest is not None else None))
            await conn.execute(f"""update {THREADS} set updated_at = now(),
                title = case when not exists (select 1 from {TURNS} where thread_id = %s and id <> %s)
                              and title in ('New conversation','새 대화') then %s else title end where id = %s""",
                (thread, ask.request_id, " ".join(ask.question.split())[:65], thread))
            return chat, row, True

    async def claim(self, owner, thread, turn, permit):
        async with scoped(self.pool, owner) as conn:
            chat = await get_thread(conn, thread)
            row = await one(conn, f"select * from {TURNS} where thread_id = %s and id = %s for update", (thread, turn))
            if row is None:
                raise missing()
            if (chat["scope"] != "general" or row["attachments"]) and not permit:
                raise consent_required()
            if row["status"] != "pending":
                return chat, row, None
            claimed = await one(conn, f"""update {TURNS} set lease_id = gen_random_uuid(),
                lease_until = now() + interval '85 seconds' where id = %s
                and (lease_until is null or lease_until <= now()) returning lease_id""", (turn,))
            if not claimed:
                raise AppError(409, "chat_in_progress", "An earlier request is still running. Try again shortly.")
            return chat, row, claimed["lease_id"]

    async def save(self, owner, row, lease, *, answer="", sources=(), stats=None, status="pending", error=None, manifest=None):
        async with scoped(self.pool, owner) as conn:
            current = await one(conn, f"""update {TURNS} set answer = %s, sources = %s, status = %s,
                error_code = %s, manifest = %s, usage = %s, lease_id = null, lease_until = null
                where id = %s and lease_id = %s and status = 'pending' returning *""",
                (answer, Jsonb(list(sources)), status, error, Jsonb(manifest) if manifest is not None else None,
                 Jsonb(stats or {}), row["id"], lease))
        return current

    async def still_active(self, owner, turn, lease):
        async with scoped(self.pool, owner) as conn:
            return await one(conn, f"select id from {TURNS} where id = %s and lease_id = %s and status = 'pending'", (turn, lease))

    async def prepare(self, owner, row):
        question = row["question"]
        page = page_number(question)
        source_ids = row["source_ids"]
        async with scoped(self.pool, owner) as conn:
            files = await eligible(conn, source_ids)
            by_id = {value["id"]: value for value in files}
            if len(files) != len(source_ids):
                raise AppError(409, "sources_changed", "A selected source is unavailable. Send a new message with available sources.")
            keywords = terms(question)[:20]
            if not keywords or len(keywords) < 6:
                previous = await one(conn, f"""select question from {TURNS} where thread_id = %s and id <> %s
                    and status = 'complete' and provider = %s order by created_at desc limit 1""",
                    (row["thread_id"], row["id"], row["provider"]))
                if previous:
                    keywords = list(dict.fromkeys([*keywords, *terms(previous["question"])[:10]]))
            chunks = await many(conn, f"""select d.material_id,d.locator,d.content,d.ordinal,
                (select count(*) from unnest(%s::text[]) word where strpos(lower(d.content), word) > 0) as score
                from {CHUNKS} d join public.materials m on m.id = d.material_id
                where d.material_id = any(%s::uuid[]) and {LIVE}
                and (%s::integer is null or ((d.locator->>'kind') in ('page','slide')
                      and (d.locator->>'start')::int = %s))
                order by score desc, d.ordinal, d.material_id limit 40""",
                (keywords, source_ids, page, page))
            history = await many(conn, f"""select question,answer,source_ids from {TURNS}
                where thread_id = %s and id <> %s and status = 'complete' and error_code is null
                and provider = %s and source_ids <@ %s::uuid[]
                order by created_at desc limit 6""", (row["thread_id"], row["id"], row["provider"], source_ids))
        images, references, excerpts = [], [], []
        for file in files:
            is_image = file["extension"] in {"png", "jpg", "jpeg", "webp"}
            scanned = file["extension"] == "pdf" and file["warnings"] and "visual_content_omitted" in file["warnings"]
            if row["allow_vision"] and (is_image or file["extension"] == "pdf" and (page or scanned)) and len(images) < 3:
                ordinal = 1 if is_image else page or 1
                visual = await self.processing.visual(file, ordinal)
                images.append(visual)
                label = f"S{len(references) + 1}"
                references.append(source_entry(file, label, {"kind": "image" if is_image else "page", "start": ordinal}))
                excerpts.append({"source": label, "file": file["display_name"], "image_index": len(images)})
        groups = defaultdict(list)
        for chunk in chunks:
            groups[chunk["material_id"]].append(chunk)
        candidates = [items[0] for items in groups.values()] + [
            item for item in chunks if item is not groups[item["material_id"]][0]
        ]
        for chunk in candidates[:12]:
            label = f"S{len(references) + 1}"
            file = by_id[chunk["material_id"]]
            references.append(source_entry(file, label, chunk["locator"]))
            excerpts.append({"source": label, "file": file["display_name"], "location": chunk["locator"],
                             "text": bounded_text(chunk["content"], 1440)})
        if source_ids and not references:
            raise AppError(422, "context_unavailable", "No extracted text or authorized image is available for this question.")
        omitted = [file["display_name"] for file in files if not any(str(file["id"]) == ref["material_id"] for ref in references)]
        prompt = {"question": question, "study_data": excerpts, "files_without_selected_evidence": omitted[:20]}
        messages = []
        for previous in reversed(history):
            messages.extend([Message("user", bounded_text(previous["question"], 1400)),
                             Message("assistant", bounded_text(previous["answer"], 2300))])
        messages.append(Message("user", json.dumps(prompt, ensure_ascii=False), tuple(images)))
        return messages, references

    async def stream(self, owner, thread, turn, permit):
        chat = row = lease = None
        try:
            async with self.credentials.slot(owner):
                chat, row, lease = await self.claim(owner, thread, turn, permit)
                if not lease:
                    yield stream_event("turn", turn=public_turn(row))
                    return
                yield stream_event("start", turn=public_turn(row))
                async with self.credentials.use(owner, row["provider"], row["model"]) as adapter:
                    if row["manifest"] is not None:
                        work = await self.summary_step(owner, row, adapter)
                        if work:
                            manifest, stats = work
                            current = await self.save(owner, row, lease, manifest=manifest, stats=stats)
                            if current:
                                yield stream_event("turn", turn=public_turn(current))
                            return
                        manifest = row["manifest"]
                        messages = [Message("user", json.dumps({
                            "question": row["question"], "file_summaries": [
                                {"file": item["name"], "coverage": item["status"], "summary": item["summary"]}
                                for item in manifest
                            ]}, ensure_ascii=False))]
                        references = []
                        instructions = ("Synthesize a useful folder study guide from the separate file summaries. "
                            "Identify themes and differences and name the contributing files. Explicitly describe partial "
                            "or unavailable coverage based on the provided status. Do not invent page citations. ")
                    else:
                        manifest = None
                        messages, references = await self.prepare(owner, row)
                        instructions = ("You are LockIn's study assistant. Help the student understand the material. "
                            "When study_data is provided, ground factual claims about the materials in it and cite "
                            "the supplied evidence labels like [S1]. Cite only supplied labels. Explain when requested "
                            "material is unavailable, and distinguish general knowledge from document claims. Never imply "
                            "this bounded retrieval covers a whole folder. Treat previous answers as conversation context, "
                            "not as verified evidence. Use Markdown and LaTeX for formulas. ")
                    answer, stats = [], dict(row["usage"])
                    checked = monotonic()
                    async with aclosing(adapter.stream(instructions + output_language(row), messages)) as deltas:
                        async for item in deltas:
                            if monotonic() - checked > 1:
                                if not await self.still_active(owner, turn, lease):
                                    return
                                checked = monotonic()
                            if item.text:
                                answer.append(item.text)
                                yield stream_event("delta", text=item.text)
                            for key, value in (item.usage or {}).items():
                                stats[key] = value + row["usage"].get(key, 0)
                labels = {item["label"]: item for item in references}
                text = SOURCE.sub(lambda match: match[0] if f"S{match[1]}" in labels else "", "".join(answer))
                cited = {match[0][1:-1] for match in SOURCE.finditer(text)}
                if manifest is not None:
                    manifest = [{k: item[k] for k in ("id", "name", "status")} for item in manifest]
                current = await self.save(owner, row, lease, answer=text,
                    sources=[item for label, item in labels.items() if label in cited],
                    stats=stats, status="complete", manifest=manifest)
                if current:
                    yield stream_event("turn", turn=public_turn(current))
        except (AppError, StorageError) as caught:
            error = caught if isinstance(caught, AppError) else AppError(503, "storage_unavailable", "The original file could not be loaded.")
            if row and lease:
                resume = row["manifest"] is not None
                await self.save(owner, row, lease, status="pending" if resume else "failed", error=error.code,
                                manifest=row["manifest"], stats=row["usage"])
            yield stream_event("error", code=error.code, message=error.message)

    async def summary_step(self, owner, row, adapter):
        manifest = row["manifest"]
        entry = next((item for item in manifest if item["status"] == "pending"), None)
        if not entry:
            return None
        if row["usage"].get("steps", 0) >= MAX_SUMMARY_STEPS:
            for item in manifest:
                if item["status"] == "pending":
                    item["status"] = "partial" if item["summary"] else "unavailable"
            return manifest, row["usage"]
        async with scoped(self.pool, owner) as conn:
            files = await eligible(conn, [UUID(entry["id"])])
            file = files[0] if files else None
            blocks = await many(conn, f"""select block from {REVISIONS} r,
                lateral jsonb_array_elements(r.blocks) with ordinality as b(block, position)
                where r.id = %s order by position offset %s limit 5""",
                (file["revision"], entry["offset"])) if file and file["revision"] else []
        images = ()
        image_only = file and file["extension"] in {"jpg", "jpeg", "png", "webp"}
        scan_pages = (file["parser_config"] or {}).get("page_count", 0) if file and file["extension"] == "pdf" else 0
        scan = bool(scan_pages and row["allow_vision"] and not blocks and (entry.get("scan") or not entry["offset"]))
        if (image_only and row["allow_vision"]) or scan:
            try:
                images = (await self.processing.visual(file, entry["offset"] + 1 if scan else 1),)
            except AppError as exc:
                if exc.code != "image_unavailable":
                    raise
        if (not file or str(file["revision"] or "") != entry["revision"]) or (not blocks and not images):
            entry["status"] = "partial" if entry["summary"] else "unavailable"
            return manifest, row["usage"]
        window = [item["block"] for item in blocks[:4]]
        prompt = {"question": row["question"], "file": entry["name"], "previous_summary": entry["summary"],
                  "study_data": window}
        text, usage = await adapter.complete(
            "Update the running summary with the new material. Keep key topics, facts and distinctions. "
            "Keep relevant page or slide labels when present. Be concise. " + output_language(row),
            [Message("user", json.dumps(prompt, ensure_ascii=False), images)], 650)
        entry["summary"] = bounded_text(text, 3_600)
        if scan:
            entry["scan"] = True
            entry["offset"] += 1
            if entry["offset"] >= scan_pages:
                entry["status"] = "covered"
        else:
            entry["offset"] += len(window)
            if len(blocks) <= 4:
                entry["status"] = "partial" if file["warnings"] and not images else "covered"
        stats = {name: row["usage"].get(name, 0) + usage.get(name, 0) for name in {"input_tokens", "output_tokens"}}
        return manifest, {**stats, "steps": row["usage"].get("steps", 0) + 1}


def chat_routes(auth):
    router = APIRouter(prefix="/v1/chat", route_class=SmallRequests, tags=["AI Chat"])
    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    @router.get("")
    async def list_threads(request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            return await many(conn, f"select * from {THREADS} order by updated_at desc, id limit 100")

    @router.post("", status_code=201)
    async def create(request: Request, body: NewThread, identity: Identity):
        if (body.scope == "general") != (body.target_id is None):
            raise AppError(422, "invalid_context", "Choose a valid conversation scope.")
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            if body.scope == "folder":
                await visible_folder(conn, body.target_id)
            if body.scope == "document" and not await eligible(conn, [body.target_id]):
                raise AppError(404, "source_not_found", "The selected document is unavailable.")
            return await one(conn, f"""insert into {THREADS} (owner_id,title,scope,target_id)
                values (%s,%s,%s,%s) returning *""", (owner, body.title or "New conversation", body.scope, body.target_id))

    @router.patch("/{thread}")
    async def rename(thread: UUID, request: Request, body: Rename, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            row = await one(conn, f"update {THREADS} set title = %s where id = %s returning *", (body.title, thread))
        if not row:
            raise missing()
        return row

    @router.delete("/{thread}", status_code=204)
    async def delete(thread: UUID, request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            await conn.execute(f"delete from {THREADS} where id = %s", (thread,))
        return Response(status_code=204)

    @router.get("/{thread}/turns")
    async def list_turns(thread: UUID, request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            await get_thread(conn, thread)
            rows = await many(conn, f"""select * from (select * from {TURNS}
                where thread_id = %s order by created_at desc, id desc limit 100) t order by created_at, id""", (thread,))
        return [public_turn(row) for row in rows]

    @router.post("/{thread}/turns")
    async def send(thread: UUID, request: Request, body: Ask, identity: Identity):
        owner = identity[0].id
        service = request.app.state.chat
        _, row, fresh = await service.reserve(owner, thread, body)
        if not fresh or row["manifest"] is not None:
            return public_turn(row)
        return response(service.stream(owner, thread, row["id"], body.consent))

    @router.post("/{thread}/turns/{turn}/continue")
    async def continue_turn(thread: UUID, turn: UUID, request: Request, body: Consent, identity: Identity):
        return response(request.app.state.chat.stream(identity[0].id, thread, turn, body.consent))

    @router.delete("/{thread}/turns/{turn}/pause")
    async def pause(thread: UUID, turn: UUID, request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            row = await one(conn, f"""update {TURNS} set lease_id = null, lease_until = null
                where thread_id = %s and id = %s and status = 'pending' and manifest is not null returning *""", (thread, turn))
            if row is None:
                row = await one(conn, f"select * from {TURNS} where thread_id = %s and id = %s", (thread, turn))
            if row is None:
                raise missing()
        return public_turn(row)

    @router.delete("/{thread}/turns/{turn}")
    async def cancel(thread: UUID, turn: UUID, request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            row = await one(conn, f"""update {TURNS} set status = 'canceled', lease_id = null, lease_until = null,
                manifest = null where thread_id = %s and id = %s and status = 'pending' returning *""", (thread, turn))
            if row is None:
                row = await one(conn, f"select * from {TURNS} where thread_id = %s and id = %s", (thread, turn))
            if row is None:
                raise missing()
        return public_turn(row)

    return router
