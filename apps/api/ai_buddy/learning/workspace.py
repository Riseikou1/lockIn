from contextlib import asynccontextmanager
from difflib import SequenceMatcher
from pathlib import PurePath
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from ..database import many, one, scoped
from ..errors import AppError
from ..knowledge.retrieval import FIELDS, SCHEMA, SOURCE_ROWS, search
from .documents import EMPTY, document, paragraph
from .generation import citation, citations_unique, topic_key

NOTES = f"{SCHEMA}.learning_notes"
REVISIONS = f"{SCHEMA}.learning_note_revisions"
ATTACHMENTS = f"{SCHEMA}.learning_note_attachments"
TOPICS = f"{SCHEMA}.learning_topics"
OBJECTIVES = f"{SCHEMA}.learning_objectives"
JOBS = f"{SCHEMA}.learning_jobs"
QUIZZES = f"{SCHEMA}.learning_quizzes"
QUESTIONS = f"{SCHEMA}.learning_questions"
ATTEMPTS = f"{SCHEMA}.learning_attempts"
ANSWERS = f"{SCHEMA}.learning_answers"
DECKS = f"{SCHEMA}.learning_decks"
CARDS = f"{SCHEMA}.learning_cards"
SESSIONS = f"{SCHEMA}.learning_review_sessions"
REVIEWS = f"{SCHEMA}.learning_reviews"
EVIDENCE = f"{SCHEMA}.learning_evidence"


def missing():
    return AppError(404, "learning_not_found", "This learning record is unavailable.")


def conflict(message="This item has changed. Reload the latest version before editing again."):
    return AppError(409, "revision_conflict", message)


async def required(conn, query, args):
    row = await one(conn, query, args)
    if row is None:
        raise missing()
    return row


async def live_refs(conn, course, refs):
    if not refs:
        return []
    keys = list({UUID(ref["chunk_id"]) for ref in refs})
    current = {str(row["chunk_id"]): row for row in await many(
        conn, f"select {FIELDS} {SOURCE_ROWS} and d.id = any(%s::uuid[])", (course, keys))}
    result = []
    for ref in refs:
        row = current.get(ref["chunk_id"])
        public = {key: ref[key] for key in ("chunk_id", "material_id", "revision_id")}
        start, length = ref["start"], ref["length"]
        available = bool(row and str(row["revision_id"]) == ref["revision_id"]
                         and str(row["material_id"]) == ref["material_id"]
                         and start >= 0 and 8 <= length <= 320 and start + length <= len(row["content"]))
        if available:
            public.update(filename=row["filename"], locator=row["locator"],
                          excerpt=row["content"][start:start + length])
        result.append({**public, "available": available})
    return result


async def decorate_refs(conn, course, rows):
    all_refs = [ref for row in rows for ref in row["citations"]]
    public = iter(await live_refs(conn, course, all_refs))
    for row in rows:
        row["citations"] = [next(public) for _ in row["citations"]]
    return rows


async def current_refs(conn, course, refs):
    if refs:
        material_ids = list({UUID(ref["material_id"]) for ref in refs})
        await conn.execute("""select id from public.materials where id = any(%s::uuid[])
            order by id for share""", (material_ids,))
    if not refs or not all(ref["available"] for ref in await live_refs(conn, course, refs)):
        raise AppError(409, "sources_changed", "A supporting source has changed. Generate a new draft from current sources.")


class Workspace:
    def __init__(self, knowledge):
        self.knowledge = knowledge
        self.pool = knowledge.pool

    @asynccontextmanager
    async def scope(self, owner, course, *, write=False):
        async with scoped(self.pool, owner) as conn:
            await self.knowledge.library.course(conn, course, active=True, lock=write)
            yield conn

    async def note_row(self, conn, course, note):
        return await required(conn, f"select * from {NOTES} where course_id = %s and id = %s", (course, note))

    async def notes(self, owner, course, query, offset):
        async with self.scope(owner, course) as conn:
            return await many(conn, f"""select id, title, revision, updated_at from {NOTES}
                where course_id = %s and (%s = '' or strpos(lower(title), lower(%s)) > 0
                    or strpos(lower(document::text), lower(%s)) > 0)
                order by updated_at desc, id limit 100 offset %s""", (course, query, query, query, offset))

    async def note(self, owner, course, note):
        async with self.scope(owner, course) as conn:
            row = await self.note_row(conn, course, note)
            return (await decorate_refs(conn, course, [row]))[0]

    async def draft(self, conn, course, job):
        row = await required(conn, f"""select result from {JOBS}
            where course_id = %s and id = %s and kind = 'notes' and status = 'complete'""", (course, job))
        draft = row["result"]["draft"]
        await current_refs(conn, course, draft["citations"])
        return draft

    async def tutor_note(self, conn, course, turn):
        row = await required(conn, f"""select question, answer from {SCHEMA}.tutor_turns
            where course_id = %s and id = %s and status = 'complete'""", (course, turn))
        refs = [citation(link, link["quote_start"], link["quote_length"]) for link in await many(conn, f"""
            select chunk_id, material_id, revision_id, quote_start, quote_length
            from {SCHEMA}.tutor_citations where course_id = %s and turn_id = %s order by ordinal""", (course, turn))]
        await current_refs(conn, course, refs)
        body = {"type": "doc", "content": [paragraph(row["question"][:350], "heading"),
                                           *(paragraph(line) for line in row["answer"].splitlines() if line.strip())]}
        return {"title": row["question"][:120], "document": body, "citations": refs}

    async def snapshot(self, conn, row, mutation):
        await conn.execute(f"""insert into {REVISIONS}
            (owner_id, course_id, note_id, revision, mutation_id, title, document, citations)
            values (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (row["owner_id"], row["course_id"], row["id"], row["revision"], mutation,
             row["title"], Jsonb(row["document"]), Jsonb(row["citations"])))

    async def create_note(self, owner, course, payload):
        async with self.scope(owner, course, write=True) as conn:
            initial = {"title": payload.title, "document": EMPTY, "citations": []}
            if payload.draft_id:
                initial = await self.draft(conn, course, payload.draft_id)
            elif payload.tutor_turn_id:
                initial = await self.tutor_note(conn, course, payload.tutor_turn_id)
            elif payload.duplicate_id:
                initial = await self.note_row(conn, course, payload.duplicate_id)
                initial["title"] = initial["title"][:113] + " (copy)"
            title = payload.title if "title" in payload.model_fields_set else initial["title"]
            clean = document(payload.document if payload.document is not None else initial["document"])
            row = await one(conn, f"""insert into {NOTES} (owner_id, course_id, title, document, citations)
                values (%s,%s,%s,%s,%s) returning *""", (owner, course, title, Jsonb(clean), Jsonb(initial["citations"])))
            await self.snapshot(conn, row, uuid4())
            if payload.duplicate_id:
                await conn.execute(f"""insert into {ATTACHMENTS} (owner_id, course_id, note_id, material_id)
                    select a.owner_id, a.course_id, %s, a.material_id from {ATTACHMENTS} a
                    join public.materials m on (m.owner_id, m.course_id, m.id) = (a.owner_id, a.course_id, a.material_id)
                    where a.note_id = %s and a.course_id = %s and m.status = 'uploaded'""",
                    (row["id"], payload.duplicate_id, course))
            return (await decorate_refs(conn, course, [row]))[0]

    async def edit_note(self, owner, course, note, payload):
        clean = document(payload.document)
        async with self.scope(owner, course, write=True) as conn:
            current = await self.note_row(conn, course, note)
            old = await one(conn, f"""select revision, title, document, citations from {REVISIONS}
                where note_id = %s and mutation_id = %s""", (note, payload.mutation_id))
            if old:
                if old["revision"] != payload.revision + 1 or old["title"] != payload.title or old["document"] != clean:
                    raise conflict("This save identifier was already used for a different edit.")
                if old["revision"] != current["revision"]:
                    raise conflict()
                return (await decorate_refs(conn, course, [current]))[0]
            if current["revision"] != payload.revision:
                raise conflict()
            refs = current["citations"]
            if payload.draft_id:
                draft = await self.draft(conn, course, payload.draft_id)
                refs = citations_unique([*refs, *draft["citations"]])
            if len(refs) > 160:
                raise AppError(422, "too_many_note_sources", "Save the draft as a separate note to keep its citations.")
            updated = await one(conn, f"""update {NOTES} set title = %s, document = %s, citations = %s,
                revision = revision + 1, updated_at = now() where id = %s returning *""",
                (payload.title, Jsonb(clean), Jsonb(refs), note))
            await self.snapshot(conn, updated, payload.mutation_id)
            return (await decorate_refs(conn, course, [updated]))[0]

    async def delete_note(self, owner, course, note, revision):
        async with self.scope(owner, course, write=True) as conn:
            row = await self.note_row(conn, course, note)
            if row["revision"] != revision:
                raise conflict()
            await conn.execute(f"delete from {NOTES} where id = %s", (note,))

    async def attachments(self, owner, course, note):
        async with self.scope(owner, course) as conn:
            await self.note_row(conn, course, note)
            return await many(conn, f"""select m.id, m.display_name from {ATTACHMENTS} a
                join public.materials m on (m.owner_id, m.course_id, m.id) = (a.owner_id, a.course_id, a.material_id)
                where a.note_id = %s and a.course_id = %s and m.status = 'uploaded'
                order by a.created_at, m.id""", (note, course))

    async def change_attachment(self, owner, course, note, material, remove=False):
        async with self.scope(owner, course, write=True) as conn:
            await self.note_row(conn, course, note)
            if remove:
                await conn.execute(f"delete from {ATTACHMENTS} where note_id = %s and material_id = %s", (note, material))
            else:
                await self.knowledge.selected(conn, course, [material])
                await conn.execute(f"""insert into {ATTACHMENTS} (owner_id, course_id, note_id, material_id)
                    values (%s,%s,%s,%s) on conflict (note_id, material_id) do nothing""",
                    (owner, course, note, material))

    async def topics_rows(self, conn, course):
        rows = await many(conn, f"""select * from {TOPICS} where course_id = %s and not archived
            order by lower(name), id""", (course,))
        objectives = await many(conn, f"""select id, topic_id, description from {OBJECTIVES}
            where course_id = %s and not archived order by description, id""", (course,))
        grouped = {}
        for objective in objectives:
            grouped.setdefault(objective["topic_id"], []).append(objective)
        for row in rows:
            row["objectives"] = grouped.get(row["id"], [])
        return rows

    async def topics(self, owner, course):
        async with self.scope(owner, course) as conn:
            return await decorate_refs(conn, course, await self.topics_rows(conn, course))

    async def topic_row(self, conn, course, topic):
        return await required(conn, f"""select * from {TOPICS}
            where course_id = %s and id = %s and not archived""", (course, topic))

    async def topic_match(self, conn, course, name, exclude=None):
        key = topic_key(name)
        if not key:
            raise AppError(422, "invalid_topic_name", "Enter a topic name with letters or numbers.")
        rows = await many(conn, f"""select id, name, name_key from {TOPICS}
            where course_id = %s and not archived and id is distinct from %s""", (course, exclude))
        for row in rows:
            old = row["name_key"]
            same_plural = [word.removesuffix("s") for word in old.split()] == [
                word.removesuffix("s") for word in key.split()]
            if old == key or same_plural or min(len(old), len(key)) >= 9 and SequenceMatcher(None, old, key).ratio() >= .92:
                return row["id"]
        return None

    async def topic_source_refs(self, conn, course, sources):
        selected = await self.knowledge.selected(conn, course, sources)
        if not selected:
            return []
        refs = []
        for material in selected:
            rows = await search(conn, course, "", [material], 4)
            row = next((item for item in rows if len(item["content"]) >= 8), None)
            if not row:
                raise AppError(422, "insufficient_learning_evidence", "Select only sources with a published text preview.")
            refs.append(citation(row, 0, min(320, len(row["content"]))))
        return refs

    async def set_objectives(self, conn, owner, course, topic, descriptions):
        existing = await many(conn, f"""select * from {OBJECTIVES}
            where topic_id = %s order by archived, id""", (topic,))
        prior = {}
        for row in existing:
            prior.setdefault(row["description"].casefold(), row)
        used = set()
        for description in dict.fromkeys(descriptions):
            old = prior.get(description.casefold())
            if old and old["id"] in used:
                continue
            if old:
                await conn.execute(f"update {OBJECTIVES} set description = %s, archived = false where id = %s",
                                   (description, old["id"]))
                used.add(old["id"])
            else:
                row = await one(conn, f"""insert into {OBJECTIVES} (owner_id, course_id, topic_id, description)
                    values (%s,%s,%s,%s) returning id""", (owner, course, topic, description))
                prior[description.casefold()] = row
                used.add(row["id"])
        await conn.execute(f"update {OBJECTIVES} set archived = true where topic_id = %s and not (id = any(%s::uuid[]))",
                           (topic, list(used)))

    async def put_topic(self, owner, course, payload, topic=None):
        async with self.scope(owner, course, write=True) as conn:
            old = await self.topic_row(conn, course, topic) if topic else None
            parent = payload.parent_id
            while parent:
                if parent == topic:
                    raise AppError(422, "topic_cycle", "A topic cannot be its own ancestor.")
                parent = (await self.topic_row(conn, course, parent))["parent_id"]
            if await self.topic_match(conn, course, payload.name, topic):
                raise AppError(409, "duplicate_topic", "A topic with a very similar name already exists.")
            refs = old["citations"] if old else []
            if payload.source_ids is not None:
                refs = await self.topic_source_refs(conn, course, payload.source_ids)
            if topic:
                await conn.execute(f"""update {TOPICS} set name = %s, name_key = %s,
                    description = %s, parent_id = %s, citations = %s where id = %s""",
                    (payload.name, topic_key(payload.name), payload.description, payload.parent_id, Jsonb(refs), topic))
            else:
                row = await one(conn, f"""insert into {TOPICS}
                    (owner_id, course_id, name, name_key, description, parent_id, citations)
                    values (%s,%s,%s,%s,%s,%s,%s) returning id""",
                    (owner, course, payload.name, topic_key(payload.name), payload.description, payload.parent_id, Jsonb(refs)))
                topic = row["id"]
            await self.set_objectives(conn, owner, course, topic, payload.objectives)
            rows = [row for row in await self.topics_rows(conn, course) if row["id"] == topic]
            return (await decorate_refs(conn, course, rows))[0]

    async def default_topic(self, conn, owner, course, ref, filename):
        name = PurePath(filename).stem.strip()[:100]
        if not topic_key(name):
            name = "Course materials"
        existing = await self.topic_match(conn, course, name)
        if existing:
            return existing
        row = await one(conn, f"""insert into {TOPICS} (owner_id, course_id, name, name_key, citations)
            values (%s,%s,%s,%s,%s) returning id""", (owner, course, name, topic_key(name), Jsonb([ref])))
        return row["id"]

    async def archive_topic(self, owner, course, topic, target=None):
        async with self.scope(owner, course, write=True) as conn:
            old = await self.topic_row(conn, course, topic)
            if target == topic:
                raise AppError(422, "topic_cycle", "Choose a different topic to merge.")
            if target:
                destination = await self.topic_row(conn, course, target)
                ancestor = destination["parent_id"]
                while ancestor:
                    if ancestor == topic:
                        raise AppError(422, "topic_cycle", "Move the destination outside this topic before merging.")
                    ancestor = (await self.topic_row(conn, course, ancestor))["parent_id"]
                refs = citations_unique([*destination["citations"], *old["citations"]])
                if len(refs) > 160:
                    raise AppError(422, "too_many_topic_sources", "The combined topic has too many source references.")
                await conn.execute(f"update {TOPICS} set citations = %s where id = %s", (Jsonb(refs), target))
                await conn.execute(f"update {OBJECTIVES} set topic_id = %s where topic_id = %s", (target, topic))
                for table in (QUESTIONS, DECKS, EVIDENCE):
                    await conn.execute(f"update {table} set topic_id = %s where topic_id = %s", (target, topic))
            await conn.execute(f"update {TOPICS} set parent_id = %s where parent_id = %s", (target or old["parent_id"], topic))
            await conn.execute(f"update {TOPICS} set archived = true where id = %s", (topic,))
