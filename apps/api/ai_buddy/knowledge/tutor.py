import asyncio
import logging
import re
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

from ..database import many, one, scoped
from ..errors import AppError
from .chunks import bounded_text
from .contracts import Question
from .grounding import CitationError, Verdict, resolve_question, validate_answer
from .providers import INSUFFICIENT, Answer, OpenAI, ProviderError, check_vectors
from .repository import Knowledge
from .retrieval import SCHEMA, SOURCE_ROWS, context, hybrid

log = logging.getLogger(__name__)
MISSING_THREAD = AppError(404, "conversation_not_found", "This conversation could not be found.")
MISSING_TURN = AppError(404, "turn_not_found", "This question could not be found.")
TURNS = f"{SCHEMA}.tutor_turns"
THREADS = f"{SCHEMA}.tutor_conversations"
CITATIONS = f"{SCHEMA}.tutor_citations"
DEADLINE = 55


@dataclass
class Timings:
    retrieval_ms: int | None = None
    generation_ms: int | None = None
    grounding_us: int | None = None

    def params(self):
        return self.retrieval_ms, self.generation_ms, self.grounding_us


class TurnStopped(Exception):
    pass


def abstention(question: str, reason: str | None) -> str:
    korean = re.search(r"[가-힣]|in Korean", question, re.IGNORECASE)
    english_requested = re.search(r"in English|영어로", question, re.IGNORECASE)
    if korean and not english_requested:
        return {
            "ambiguous_followup": "어떤 개념을 말하는지 특정하기 어려워요. 궁금한 개념의 이름을 적어 주세요.",
            "conflicting_evidence": "자료마다 이 내용에 대한 설명이 달라서 하나의 답을 확인하기 어려워요.",
        }.get(reason, "선택한 학습 자료에서 이 질문에 답할 만한 근거를 충분히 찾지 못했어요.")
    return {
        "ambiguous_followup": "Which concept are you referring to? Name it so I can find the right course evidence.",
        "conflicting_evidence": "The retrieved materials disagree on this point. I couldn’t verify a single answer.",
    }.get(reason, INSUFFICIENT)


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

    async def guarded(self, owner, course, turn, request):
        async with scoped(self.pool, owner) as conn:
            if not await self.pending(conn, course, turn):
                raise TurnStopped
        task = asyncio.create_task(request())
        try:
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=1)
                if not done:
                    async with scoped(self.pool, owner) as conn:
                        if not await self.pending(conn, course, turn):
                            raise TurnStopped
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def run(self, owner, course, thread, turn):
        started, timings = perf_counter(), Timings()
        try:
            async with asyncio.timeout(DEADLINE - 3):
                async with self.capacity:
                    await self.generate(owner, course, thread, turn, started, timings)
        except TurnStopped:
            return
        except (ProviderError, TimeoutError) as exc:
            code = exc.code if isinstance(exc, ProviderError) else "answer_timeout"
            await self.fail(owner, turn, code, started, timings)
        except Exception as exc:
            log.warning("tutor_background_error: %s", type(exc).__name__)
            await self.fail(owner, turn, "answer_failed", started, timings)

    async def generate(self, owner, course, thread, turn, started, timings):
        async with scoped(self.pool, owner) as conn:
            row = await self.pending(conn, course, turn)
            if not row:
                return
            prior = await many(conn, f"""select question from {TURNS} where conversation_id = %s
                and created_at < %s and (status = 'complete' or
                  (status = 'insufficient' and error_code is distinct from 'ambiguous_followup'))
                order by created_at desc limit 3""", (thread, row["created_at"]))
            ready = await one(conn, f"""select 1 from {SCHEMA}.document_revisions r
                join public.materials m on (m.owner_id, m.course_id, m.id) = (r.owner_id, r.course_id, r.material_id)
                where r.course_id = %s and m.status = 'uploaded' and r.embedding_model = %s
                and (%s::uuid[] is null or r.material_id = any(%s::uuid[])) limit 1""",
                (course, self.provider.index_model, row["source_ids"], row["source_ids"]))
        history = [item["question"] for item in reversed(prior)]
        query = resolve_question(row["question"], history)
        if not query or not ready:
            reason = "ambiguous_followup" if not query else "insufficient_evidence"
            await self.finish(owner, course, turn, {}, Verdict(reason=reason), None, started, timings)
            return
        phase = perf_counter()
        try:
            vectors = await self.guarded(owner, course, turn, lambda: self.provider.embed([bounded_text(query, 4900)]))
            vector = check_vectors(vectors, 1)[0]
            async with scoped(self.pool, owner) as conn:
                if not await self.pending(conn, course, turn):
                    return
                rows = await hybrid(conn, course, query, row["source_ids"], self.provider.index_model, vector,
                                    self.settings.knowledge_top_k)
            envelope, offered = context(row["question"], row["mode"], history, rows, self.settings.knowledge_context_bytes)
        finally:
            timings.retrieval_ms = round((perf_counter() - phase) * 1000)
        if not offered:
            await self.finish(owner, course, turn, {}, Verdict(reason="insufficient_evidence"), None, started, timings)
            return
        phase = perf_counter()
        try:
            result = await self.guarded(owner, course, turn, lambda: self.provider.answer(envelope))
        finally:
            timings.generation_ms = round((perf_counter() - phase) * 1000)
        phase = perf_counter()
        try:
            verdict = validate_answer(result, offered, query)
        except CitationError:
            timings.grounding_us = round((perf_counter() - phase) * 1_000_000)
            await self.fail(owner, turn, "unverified_answer", started, timings, result)
            return
        timings.grounding_us = round((perf_counter() - phase) * 1_000_000)
        await self.finish(owner, course, turn, offered, verdict, result, started, timings)

    async def fail(self, owner, turn, code, started, timings, usage: Answer | None = None):
        async with scoped(self.pool, owner) as conn:
            await self.record_failure(conn, turn, code, started, timings, usage)

    async def record_failure(self, conn, turn, code, started, timings, usage):
        await conn.execute(f"""update {TURNS} set status = 'failed', error_code = %s, finished_at = now(),
            elapsed_ms = %s, model = %s, input_tokens = %s, output_tokens = %s,
            retrieval_ms = %s, generation_ms = %s, grounding_us = %s where id = %s and status = 'pending'""",
            (code, *self.usage(started, usage), *timings.params(), turn))

    @staticmethod
    def usage(started, usage: Answer | None):
        return (round((perf_counter() - started) * 1000), usage.model if usage else None,
                usage.input_tokens if usage else None, usage.output_tokens if usage else None)

    async def finish(self, owner, course, turn, offered, verdict, result, started, timings):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True, lock=True)
            pending = await self.pending(conn, course, turn)
            if not pending:
                return
            if offered:
                current = await many(conn, f"""select d.id {SOURCE_ROWS}
                    and d.id = any(%s::uuid[]) and r.embedding_model = %s""",
                    (course, [UUID(source_id) for source_id in offered], self.provider.index_model))
                if len(current) != len(offered):
                    await self.record_failure(conn, turn, "sources_changed", started, timings, result)
                    return
            text = verdict.text or abstention(pending["question"], verdict.reason)
            changed = await conn.execute(f"""update {TURNS} set status = %s, answer = %s, error_code = %s, elapsed_ms = %s,
                model = %s, input_tokens = %s, output_tokens = %s, retrieval_ms = %s, generation_ms = %s,
                grounding_us = %s, finished_at = now() where id = %s and status = 'pending' and deadline > clock_timestamp()""",
                ("complete" if verdict.citations else "insufficient", text, verdict.reason,
                 *self.usage(started, result), *timings.params(), turn))
            if changed.rowcount and verdict.citations:
                async with conn.cursor() as cursor:
                    await cursor.executemany(f"""insert into {CITATIONS} (owner_id, course_id, turn_id, material_id,
                        chunk_id, revision_id, ordinal, quote_start, quote_length) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        [(owner, course, turn, cite.row["material_id"], cite.row["chunk_id"], cite.row["revision_id"],
                          index, cite.start, len(cite.quote)) for index, cite in enumerate(verdict.citations)])
