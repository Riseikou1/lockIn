import asyncio
import logging
import re
from time import perf_counter
from uuid import UUID

from ..database import many, one, scoped
from ..errors import AppError
from .chunks import bounded_text
from .contracts import Question
from .providers import INSUFFICIENT, Answer, OpenAI, ProviderError, check_vectors, terms
from .repository import Knowledge
from .retrieval import FIELDS, SCHEMA, SOURCE_ROWS, context, hybrid

log = logging.getLogger(__name__)
MISSING_THREAD = AppError(404, "conversation_not_found", "This conversation could not be found.")
MISSING_TURN = AppError(404, "turn_not_found", "This question could not be found.")
TURNS = f"{SCHEMA}.tutor_turns"
THREADS = f"{SCHEMA}.tutor_conversations"
CITATIONS = f"{SCHEMA}.tutor_citations"
DEADLINE = 55


def validate_answer(result: Answer, offered: dict) -> tuple[str, list[tuple[dict, int, int]]]:
    if not result.body.sufficient:
        return INSUFFICIENT, []
    if not 1 <= len(result.body.segments) <= 4:
        raise ProviderError("unverified_answer")
    answer, citations, seen = [], [], {}
    for segment in result.body.segments:
        if not 1 <= len(segment.text.strip()) <= 1600 or not 1 <= len(segment.evidence) <= 2:
            raise ProviderError("unverified_answer")
        markers = []
        for citation in segment.evidence:
            row = offered.get(citation.id)
            quote = citation.quote.strip()
            start = row["offered"].find(quote) if row and 8 <= len(quote) <= 320 else -1
            if start < 0:
                raise ProviderError("unverified_answer")
            key = (citation.id, start, len(quote))
            if key not in seen:
                citations.append((row, start, len(quote)))
                seen[key] = len(citations)
            markers.append(f"[{seen[key]}]")
        answer.append(f"{segment.text.strip()} {''.join(dict.fromkeys(markers))}")
    return "\n\n".join(answer), citations


class Tutor:
    def __init__(self, knowledge: Knowledge) -> None:
        self.knowledge = knowledge
        self.pool = knowledge.pool
        self.library = knowledge.library
        self.provider = knowledge.provider
        self.settings = knowledge.settings
        self.capacity = asyncio.Semaphore(6)

    async def conversations(self, owner, course):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            return await many(conn, f"select * from {THREADS} where course_id = %s order by updated_at desc, id limit 80",
                              (course,))

    async def conversation(self, conn, course, thread):
        row = await one(conn, f"select * from {THREADS} where course_id = %s and id = %s", (course, thread))
        if not row:
            raise MISSING_THREAD
        return row

    async def create(self, owner, course, sources):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True, lock=True)
            selection = await self.knowledge.selected(conn, course, sources)
            total = await one(conn, f"select count(*) as n from {THREADS} where course_id = %s", (course,))
            if total["n"] >= 80:
                raise AppError(409, "conversation_limit", "This course has reached its conversation limit.")
            return await one(conn, f"""insert into {THREADS} (owner_id, course_id, title, source_ids)
                values (%s,%s,'New conversation',%s) returning *""", (owner, course, selection))

    async def expire(self, conn):
        await conn.execute(f"""update {TURNS} set status = 'failed', error_code = 'answer_timeout', finished_at = now()
            where status = 'pending' and deadline <= clock_timestamp()""")

    async def decorate(self, conn, course, rows):
        ids = [row["id"] for row in rows]
        if not ids:
            return rows
        links = await many(conn, f"""select a.turn_id, a.ordinal, d.id as chunk_id, a.material_id, a.revision_id,
                m.original_name as filename, d.locator,
                substring(d.content from a.quote_start + 1 for a.quote_length) as excerpt
            from {CITATIONS} a
            left join {SCHEMA}.document_chunks d on
              (d.owner_id, d.course_id, d.material_id, d.revision_id, d.id) =
              (a.owner_id, a.course_id, a.material_id, a.revision_id, a.chunk_id)
            left join public.materials m on (m.id, m.status) = (a.material_id, 'uploaded')
            where a.course_id = %s and a.turn_id = any(%s::uuid[]) order by a.ordinal""", (course, ids))
        by_id = {row["id"]: row for row in rows}
        for link in links:
            turn = by_id[link["turn_id"]]
            if link["chunk_id"] and link["filename"]:
                turn.setdefault("citations", []).append(link)
            else:
                turn["sources_changed"] = True
        return rows

    async def turns(self, owner, course, thread, before=None):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            await self.conversation(conn, course, thread)
            await self.expire(conn)
            rows = await many(conn, f"""select * from {TURNS} where course_id = %s and conversation_id = %s
                and (%s::timestamptz is null or created_at < %s) order by created_at desc, id desc limit 40""",
                (course, thread, before, before))
            return await self.decorate(conn, course, list(reversed(rows)))

    async def submit(self, owner, course, thread, question: Question) -> tuple[dict, bool]:
        async with scoped(self.pool, owner) as conn:
            await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 121))", (str(owner),))
            await self.library.course(conn, course, active=True, lock=True)
            await self.conversation(conn, course, thread)
            await self.expire(conn)
            old = await one(conn, f"select * from {TURNS} where conversation_id = %s and request_id = %s",
                            (thread, question.request_id))
            request = list(dict.fromkeys(question.source_ids)) if question.source_ids is not None else None
            if old:
                if (old["question"], old["mode"], old["source_ids"]) != (question.text, question.mode, request):
                    raise AppError(409, "idempotency_conflict", "A retry must use the same question and sources.")
                return (await self.decorate(conn, course, [old]))[0], False
            if not self.provider:
                raise AppError(503, "ai_unavailable", "AI Tutor is unavailable. The server needs an AI provider and credentials.")
            if isinstance(self.provider, OpenAI) and not await self.knowledge.allow_external(conn, course):
                raise AppError(409, "external_consent_required", "Enable OpenAI for this course before asking the tutor.")
            selected = await self.knowledge.selected(conn, course, question.source_ids)
            active = await one(conn, f"select id from {TURNS} where status = 'pending' limit 1")
            if active:
                raise AppError(409, "answer_pending", "Wait for your current answer or cancel it first.")
            count = await one(conn, f"""insert into {SCHEMA}.tutor_rate (owner_id, window_start, requests)
                values (%s, date_bin(interval '1 hour', now(), '2000-01-01 00:00+00'::timestamptz), 1) on conflict (owner_id, window_start)
                do update set requests = tutor_rate.requests + 1 returning requests""", (owner,))
            if count["requests"] > self.settings.knowledge_turns_per_hour:
                raise AppError(429, "tutor_rate_limit", "The hourly tutor limit has been reached. Try again next hour.")
            await conn.execute(f"delete from {SCHEMA}.tutor_rate where window_start < now() - interval '1 day'")
            row = await one(conn, f"""insert into {TURNS}
                (owner_id, course_id, conversation_id, request_id, question, mode, source_ids, deadline)
                values (%s,%s,%s,%s,%s,%s,%s,now() + %s * interval '1 second') returning *""",
                (owner, course, thread, question.request_id, question.text, question.mode, selected, DEADLINE))
            await conn.execute(f"""update {THREADS} set updated_at = now(), source_ids = %s,
                title = case when title = 'New conversation' then %s else title end where id = %s""",
                (selected, question.text.splitlines()[0][:96], thread))
            return row, True

    async def cancel(self, owner, course, thread, turn):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            await self.conversation(conn, course, thread)
            await conn.execute(f"""update {TURNS} set status = 'canceled', finished_at = now()
                where id = %s and conversation_id = %s and status = 'pending'""", (turn, thread))
            row = await one(conn, f"select * from {TURNS} where id = %s and conversation_id = %s", (turn, thread))
            if not row:
                raise MISSING_TURN
            return (await self.decorate(conn, course, [row]))[0]

    async def pending(self, conn, course, turn):
        pending = await one(conn, f"""select t.* from {TURNS} t join public.courses c
            on (c.owner_id, c.id) = (t.owner_id, t.course_id)
            where t.id = %s and t.course_id = %s and t.status = 'pending'
              and t.deadline > clock_timestamp() and c.status = 'active'""", (turn, course))
        if pending and isinstance(self.provider, OpenAI) and not await self.knowledge.allow_external(conn, course):
            return None
        return pending

    async def run(self, owner, course, thread, turn):
        started = perf_counter()
        try:
            async with asyncio.timeout(DEADLINE - 3):
                async with self.capacity:
                    await self.generate(owner, course, thread, turn, started)
        except (ProviderError, TimeoutError) as exc:
            code = exc.code if isinstance(exc, ProviderError) else "answer_timeout"
            await self.fail(owner, turn, code, started)
        except Exception as exc:
            log.warning("tutor_background_error: %s", type(exc).__name__)
            await self.fail(owner, turn, "answer_failed", started)

    async def generate(self, owner, course, thread, turn, started):
        async with scoped(self.pool, owner) as conn:
            row = await self.pending(conn, course, turn)
            if not row:
                return
            prior = await many(conn, f"""select question from {TURNS} where conversation_id = %s
                and created_at < %s and status in ('complete','insufficient')
                order by created_at desc limit 3""", (thread, row["created_at"]))
            ready = await one(conn, f"""select 1 from {SCHEMA}.document_revisions r
                join public.materials m on (m.owner_id, m.course_id, m.id) = (r.owner_id, r.course_id, r.material_id)
                where r.course_id = %s and m.status = 'uploaded' and r.embedding_model = %s
                and (%s::uuid[] is null or r.material_id = any(%s::uuid[])) limit 1""",
                (course, self.provider.index_model, row["source_ids"], row["source_ids"]))
        if not ready:
            await self.finish(owner, course, turn, {}, INSUFFICIENT, [], None, started)
            return
        history = [item["question"] for item in reversed(prior)]
        query = row["question"]
        if history and (len(terms(query)) < 5 or query.casefold().startswith(("and ", "what about ", "why ", "how "))):
            query = bounded_text(history[-1], 900) + "\n" + query
        vector = check_vectors(await self.provider.embed([bounded_text(query, 4900)]), 1)[0]
        async with scoped(self.pool, owner) as conn:
            if not await self.pending(conn, course, turn):
                return
            rows = await hybrid(conn, course, query, row["source_ids"], self.provider.index_model, vector,
                                self.settings.knowledge_top_k)
        envelope, offered = context(row["question"], row["mode"], history, rows, self.settings.knowledge_context_bytes)
        if not offered:
            await self.finish(owner, course, turn, {}, INSUFFICIENT, [], None, started)
            return
        async with scoped(self.pool, owner) as conn:
            if not await self.pending(conn, course, turn):
                return
        model_task = asyncio.create_task(self.provider.answer(envelope))
        try:
            while not model_task.done():
                done, _ = await asyncio.wait({model_task}, timeout=1)
                if not done:
                    async with scoped(self.pool, owner) as conn:
                        if not await self.pending(conn, course, turn):
                            return
            result = model_task.result()
        finally:
            if not model_task.done():
                model_task.cancel()
                await asyncio.gather(model_task, return_exceptions=True)
        try:
            text, citations = validate_answer(result, offered)
        except ProviderError as exc:
            await self.fail(owner, turn, exc.code, started, result)
            return
        await self.finish(owner, course, turn, offered, text, citations, result, started)

    async def fail(self, owner, turn, code, started, usage: Answer | None = None):
        async with scoped(self.pool, owner) as conn:
            await conn.execute(f"""update {TURNS} set status = 'failed', error_code = %s, finished_at = now(),
                elapsed_ms = %s, model = %s, input_tokens = %s, output_tokens = %s
                where id = %s and status = 'pending'""", (code, *self.usage(started, usage), turn))

    @staticmethod
    def usage(started, usage: Answer | None):
        return (round((perf_counter() - started) * 1000), usage.model if usage else None,
                usage.input_tokens if usage else None, usage.output_tokens if usage else None)

    async def finish(self, owner, course, turn, offered, text, citations, result, started):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True, lock=True)
            pending = await self.pending(conn, course, turn)
            if not pending:
                return
            korean = re.search(r"[가-힣]|in Korean", pending["question"], re.IGNORECASE)
            english_requested = re.search(r"in English|영어로", pending["question"], re.IGNORECASE)
            if not citations and korean and not english_requested:
                text = "선택한 학습 자료에서 이 질문에 답할 만한 근거를 충분히 찾지 못했어요."
            if offered:
                current = await many(conn, f"""select {FIELDS} {SOURCE_ROWS}
                    and d.id = any(%s::uuid[]) and r.embedding_model = %s""",
                    (course, [UUID(source_id) for source_id in offered], self.provider.index_model))
                if len(current) != len(offered):
                    await conn.execute(f"""update {TURNS} set status = 'failed', error_code = 'sources_changed',
                        elapsed_ms = %s, model = %s, input_tokens = %s, output_tokens = %s, finished_at = now()
                        where id = %s and status = 'pending'""",
                        (*self.usage(started, result), turn))
                    return
            changed = await conn.execute(f"""update {TURNS} set status = %s, answer = %s, elapsed_ms = %s,
                model = %s, input_tokens = %s, output_tokens = %s, finished_at = now()
                where id = %s and status = 'pending' and deadline > clock_timestamp()""",
                ("complete" if citations else "insufficient", text, *self.usage(started, result), turn))
            if changed.rowcount and citations:
                async with conn.cursor() as cursor:
                    await cursor.executemany(f"""insert into {CITATIONS} (owner_id, course_id, turn_id, material_id,
                        chunk_id, revision_id, ordinal, quote_start, quote_length) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        [(owner, course, turn, row["material_id"], row["chunk_id"], row["revision_id"], index, start, size)
                         for index, (row, start, size) in enumerate(citations)])
