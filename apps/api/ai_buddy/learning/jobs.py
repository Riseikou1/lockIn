"""Bounded asynchronous learning work with durable job state and consent fences."""
import asyncio
import json
from dataclasses import dataclass
from random import SystemRandom
from time import perf_counter
from uuid import UUID

from psycopg.types.json import Jsonb

from ..database import many, one, scoped
from ..errors import AppError
from ..knowledge.providers import OpenAI, ProviderError
from ..knowledge.retrieval import search
from .assessment import Assessment, objective, offline_grade, rubric_results
from .contracts import Generation
from .generation import (GRADE_SYSTEM, OUTPUT_TOKENS, SAFE, SCHEMAS, TASKS, GradingOutput, build_exercises,
                         build_notes, build_topics, localized, offline_generate, preview_context, topic_key)
from .workspace import (ATTEMPTS, CARDS, DECKS, JOBS, OBJECTIVES, QUESTIONS, QUIZZES, SCHEMA, TOPICS,
                        Workspace, conflict, current_refs, decorate_refs, live_refs, missing, required)


OPTION_ORDER = SystemRandom()


class Stopped(Exception):
    pass


@dataclass
class Usage:
    started: float
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0

    def record(self, result):
        body, self.model, input_tokens, output_tokens = result
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        return body

    def fields(self):
        return self.model, self.input_tokens, self.output_tokens, round((perf_counter() - self.started) * 1000)


class Learning(Assessment, Workspace):
    def __init__(self, knowledge):
        super().__init__(knowledge)
        self.slots = asyncio.Semaphore(4)

    async def consent(self, conn, course):
        provider = self.knowledge.provider
        if not provider or not hasattr(provider, "structured"):
            raise AppError(503, "learning_ai_unavailable", "Learning generation is unavailable in this workspace.")
        if isinstance(provider, OpenAI):
            row = await one(conn, f"""select consent_revision from {SCHEMA}.knowledge_preferences
                where course_id = %s and allow_openai""", (course,))
            if not row:
                raise AppError(403, "external_consent_required", "Enable external AI for this course in AI Tutor before continuing.")
            return row["consent_revision"]
        return None

    async def expire(self, conn, *, reset_course=None):
        await conn.execute(f"""update {JOBS} set status = 'failed', error_code = 'learning_timeout',
            finished_at = now() where status = 'pending' and deadline <= clock_timestamp()""")
        if reset_course:
            await conn.execute(f"""update {ATTEMPTS} a set status = 'in_progress' from {JOBS} j
                where a.course_id = %s and a.grading_job_id = j.id and a.status = 'grading'
                and j.status in ('canceled','failed')""", (reset_course,))

    async def reserve_job(self, conn, owner, course, request_id, kind, payload):
        await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 50531))", (str(owner),))
        await self.expire(conn)
        existing = await one(conn, f"select * from {JOBS} where course_id = %s and request_id = %s", (course, request_id))
        if existing:
            if existing["kind"] != kind or existing["input"] != payload:
                raise conflict("This request identifier was already used for different work.")
            return existing, False
        consent = await self.consent(conn, course)
        allowance = await one(conn, f"""select count(*) filter (where created_at >= now() - interval '1 hour') as hourly,
            bool_or(status = 'pending') as pending from {JOBS}
            where owner_id = %s and (created_at >= now() - interval '1 hour' or status = 'pending')""", (owner,))
        if allowance["pending"]:
            raise AppError(409, "learning_job_pending", "Wait for the current learning job or cancel it.")
        if allowance["hourly"] >= 16:
            raise AppError(429, "learning_rate_limit", "The hourly learning AI limit has been reached. Try again later.")
        row = await one(conn, f"""insert into {JOBS} (owner_id, course_id, request_id, kind, input, consent_revision)
            values (%s,%s,%s,%s,%s,%s) returning *""", (owner, course, request_id, kind, Jsonb(payload), consent))
        return row, True

    async def targets(self, conn, course, config):
        topics = {row["id"]: row for row in await self.topics_rows(conn, course)}
        objectives = {row["id"]: row for topic in topics.values() for row in topic["objectives"]}
        selected = list(dict.fromkeys([*config.topic_ids, *(objectives[obj]["topic_id"]
                                     for obj in config.objective_ids if obj in objectives)]))
        if any(topic not in topics for topic in selected) or any(obj not in objectives for obj in config.objective_ids):
            raise missing()
        result = {}
        for topic_id in config.topic_ids:
            row = topics[topic_id]
            result[str(topic_id)] = {"id": str(topic_id), "topic_id": str(topic_id), "name": row["name"]}
        for obj_id in config.objective_ids:
            row = objectives[obj_id]
            result[str(obj_id)] = {"id": str(obj_id), "topic_id": str(row["topic_id"]), "name": row["description"][:150]}
        return result, [topics[topic_id] for topic_id in selected]

    async def start_job(self, owner, course, config):
        payload = config.model_dump(mode="json", exclude={"request_id"})
        async with self.scope(owner, course, write=True) as conn:
            existing = await one(conn, f"select * from {JOBS} where course_id = %s and request_id = %s",
                                 (course, config.request_id))
            if not existing:
                await self.knowledge.selected(conn, course, config.source_ids)
                await self.targets(conn, course, config)
            row, new = await self.reserve_job(conn, owner, course, config.request_id, config.kind, payload)
            return await self.describe_job(conn, course, row), new

    async def describe_job(self, conn, course, row):
        result = row["result"]
        if result and "draft" in result:
            await decorate_refs(conn, course, [result["draft"]])
            if not all(ref["available"] for ref in result["draft"]["citations"]):
                row["error_code"] = "sources_changed"
                # Existing notes remain editable, but unpublished stale drafts are withheld.
                row["result"] = None
        if result and "topics" in result:
            await decorate_refs(conn, course, result["topics"])
        return row

    async def jobs(self, owner, course):
        async with self.scope(owner, course, write=True) as conn:
            await self.expire(conn, reset_course=course)
            rows = await many(conn, f"""select * from {JOBS} where course_id = %s
                order by created_at desc, id limit 20""", (course,))
            return [await self.describe_job(conn, course, row) for row in rows]

    async def get_job(self, owner, course, job):
        async with self.scope(owner, course, write=True) as conn:
            await self.expire(conn, reset_course=course)
            row = await required(conn, f"select * from {JOBS} where course_id = %s and id = %s", (course, job))
            return await self.describe_job(conn, course, row)

    async def cancel_job(self, owner, course, job):
        async with self.scope(owner, course, write=True) as conn:
            row = await required(conn, f"select * from {JOBS} where course_id = %s and id = %s", (course, job))
            if row["status"] == "pending" or row["status"] == "complete" and row["kind"] in {"notes", "topics"}:
                row = await one(conn, f"""update {JOBS} set status = 'canceled', result = null, finished_at = now()
                    where id = %s returning *""", (job,))
                await conn.execute(f"""update {ATTEMPTS} set status = 'in_progress'
                    where grading_job_id = %s and status = 'grading'""", (job,))
            return await self.describe_job(conn, course, row)

    async def retry_job(self, owner, course, job, request_id):
        original = await self.get_job(owner, course, job)
        if original["kind"] == "grade" or original["status"] not in {"failed", "canceled"} and original["error_code"] != "sources_changed":
            raise conflict("This job does not need a generation retry.")
        config = Generation.model_validate({**original["input"], "request_id": request_id})
        return await self.start_job(owner, course, config)

    async def accept_topics(self, owner, course, job):
        async with self.scope(owner, course, write=True) as conn:
            result = await required(conn, f"""select result from {JOBS}
                where id = %s and course_id = %s and status = 'complete' and kind = 'topics'""", (job, course))
            accepted = []
            for candidate in result["result"]["topics"]:
                await current_refs(conn, course, candidate["citations"])
                existing = await self.topic_match(conn, course, candidate["name"])
                if existing:
                    accepted.append(existing)
                    continue
                row = await one(conn, f"""insert into {TOPICS} (owner_id, course_id, name, name_key, citations)
                    values (%s,%s,%s,%s,%s) returning id""",
                    (owner, course, candidate["name"], topic_key(candidate["name"]), Jsonb(candidate["citations"])))
                await self.set_objectives(conn, owner, course, row["id"], candidate["objectives"])
                accepted.append(row["id"])
            rows = [row for row in await self.topics_rows(conn, course) if row["id"] in accepted]
            return await decorate_refs(conn, course, rows)

    async def active_job(self, conn, course, job):
        row = await one(conn, f"""select j.* from {JOBS} j join public.courses c
            on (c.owner_id, c.id) = (j.owner_id, j.course_id)
            where j.course_id = %s and j.id = %s and j.status = 'pending'
                and j.deadline > clock_timestamp() and c.status = 'active'""", (course, job))
        if not row:
            raise Stopped
        try:
            if await self.consent(conn, course) != row["consent_revision"]:
                raise ProviderError("external_consent_changed")
        except AppError as exc:
            raise ProviderError(exc.code) from exc
        return row

    async def model_call(self, owner, course, job, usage, name, schema, instructions, data, tokens, offline):
        async def request():
            async with asyncio.timeout(20):
                return await self.knowledge.provider.structured(name, schema, instructions, data, tokens, offline)

        for attempt in range(2):
            async with scoped(self.pool, owner) as conn:
                await self.active_job(conn, course, job)
            task = asyncio.create_task(request())
            try:
                while not task.done():
                    done, _ = await asyncio.wait({task}, timeout=.75)
                    if not done:
                        async with scoped(self.pool, owner) as conn:
                            await self.active_job(conn, course, job)
                return usage.record(task.result())
            except (TimeoutError, ProviderError) as exc:
                transient = isinstance(exc, TimeoutError) or exc.transient
                if not transient or attempt:
                    if isinstance(exc, TimeoutError):
                        raise ProviderError("provider_timeout") from exc
                    raise
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(.35)

    async def run_job(self, owner, course, job):
        usage = Usage(perf_counter())
        try:
            async with asyncio.timeout(110), self.slots:
                async with scoped(self.pool, owner) as conn:
                    row = await self.active_job(conn, course, job)
                if row["kind"] == "grade":
                    await self.grade_job(owner, course, job, usage, UUID(row["input"]["attempt"]))
                else:
                    await self.generate_job(owner, course, job, usage, row)
        except Stopped:
            return
        except (ProviderError, AppError, TimeoutError, ValueError) as exc:
            code = getattr(exc, "code", "learning_timeout" if isinstance(exc, TimeoutError) else "invalid_learning_output")
            await self.fail_job(owner, course, job, usage, code)
        except Exception:
            # Avoid logging model messages, scope inputs or query parameters.
            await self.fail_job(owner, course, job, usage, "learning_unavailable")

    async def fail_job(self, owner, course, job, usage, code):
        async with scoped(self.pool, owner) as conn:
            parent = await self.knowledge.library.course(conn, course, lock=True, required=False)
            if not parent or parent["status"] != "active":
                return
            await conn.execute(f"""update {JOBS} set status = 'failed', error_code = %s, model = %s,
                input_tokens = %s, output_tokens = %s, elapsed_ms = %s, finished_at = now()
                where course_id = %s and id = %s and status = 'pending'""", (code, *usage.fields(), course, job))
            await conn.execute(f"""update {ATTEMPTS} set status = 'in_progress'
                where grading_job_id = %s and status = 'grading'""", (job,))

    async def complete(self, conn, job, result, usage):
        await conn.execute(f"""update {JOBS} set status = 'complete', result = %s, model = %s,
            input_tokens = %s, output_tokens = %s, elapsed_ms = %s, finished_at = now()
            where id = %s""", (Jsonb(result), *usage.fields(), job))

    async def generate_job(self, owner, course, job, usage, row):
        config = Generation.model_validate({**row["input"], "request_id": row["request_id"]})
        config.question_types = list(dict.fromkeys(config.question_types))
        async with self.scope(owner, course) as conn:
            sources = await self.knowledge.selected(conn, course, config.source_ids)
            targets, topics = await self.targets(conn, course, config)
            if sources is None:
                refs = await live_refs(conn, course, [ref for topic in topics for ref in topic["citations"]])
                sources = list({UUID(ref["material_id"]) for ref in refs if ref["available"]}) or None
                if refs and sources is None:
                    raise ProviderError("sources_changed")
            query = " ".join(target["name"] for target in targets.values())[:360]
            ranked = await search(conn, course, query, sources, 24) if query else []
            broad = await search(conn, course, "", sources, 32)
            if sources and set(sources) - {item["material_id"] for item in broad}:
                # A sizeable first material may use the shared search limit.
                for material in set(sources) - {item["material_id"] for item in broad}:
                    first = await search(conn, course, "", [material], 1)
                    if not first:
                        raise ProviderError("insufficient_learning_evidence")
                    broad = first + broad
            unique = {item["chunk_id"]: item for item in [*ranked, *broad]}
            groups = {}
            for item in unique.values():
                groups.setdefault(item["material_id"], []).append(item)
            rows = [group[index] for index in range(max(map(len, groups.values()), default=0))
                    for group in groups.values() if index < len(group)]
        data, offered = preview_context(config, rows, targets, self.knowledge.settings.knowledge_context_bytes)
        if not offered:
            raise ProviderError("insufficient_learning_evidence")
        body = await self.model_call(owner, course, job, usage, f"learning_{config.kind}", SCHEMAS[config.kind],
                                     SAFE + TASKS[config.kind], data, OUTPUT_TOKENS, offline_generate)
        if config.kind == "notes":
            draft = build_notes(body, config, offered)
            result, items = {"draft": draft}, [draft]
        elif config.kind == "topics":
            items = build_topics(body, offered)
            result = {"topics": items}
        else:
            result, items = {}, build_exercises(body, config, offered, targets)
        async with self.scope(owner, course, write=True) as conn:
            await self.active_job(conn, course, job)
            await self.targets(conn, course, config)
            refs = [cite for item in items for cite in item["citations"]]
            await current_refs(conn, course, refs)
            if config.kind in {"quiz", "cards"}:
                result["artifact_id"] = str(await self.save_artifact(conn, owner, course, config, items, topics, offered))
            await self.complete(conn, job, result, usage)

    async def save_artifact(self, conn, owner, course, config, items, topics, offered):
        first = items[0]["citations"][0]
        row = offered[first["chunk_id"]]
        name = topics[0]["name"] if len(topics) == 1 else row["filename"]
        if config.kind == "cards":
            topic = topics[0]["id"] if len(topics) == 1 else await self.default_topic(
                conn, owner, course, first, row["filename"])
            label = localized(config.language, "Flashcards", "플래시카드")
            deck = await one(conn, f"""insert into {DECKS} (owner_id, course_id, topic_id, title)
                values (%s,%s,%s,%s) returning id""", (owner, course, topic, f"{label} · {name}"[:120]))
            for item in items:
                await conn.execute(f"""insert into {CARDS} (owner_id, course_id, deck_id, front, back, citations)
                    values (%s,%s,%s,%s,%s,%s)""",
                    (owner, course, deck["id"], item["front"], item["back"], Jsonb(item["citations"])))
            return deck["id"]
        label = localized(config.language, "Quiz", "퀴즈")
        quiz = await one(conn, f"""insert into {QUIZZES} (owner_id, course_id, title, language)
            values (%s,%s,%s,%s) returning id""", (owner, course, f"{label} · {name}"[:120], config.language))
        for ordinal, item in enumerate(items):
            ref = item["citations"][0]
            if item["kind"] == "choice":
                OPTION_ORDER.shuffle(item["options"])
            topic = item.get("topic_id") or await self.default_topic(
                conn, owner, course, ref, offered[ref["chunk_id"]]["filename"])
            await conn.execute(f"""insert into {QUESTIONS} (owner_id, course_id, quiz_id, topic_id, objective_id,
                ordinal, kind, prompt, options, accepted, rubric, explanation, difficulty, citations)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (owner, course, quiz["id"], topic, item.get("objective_id"), ordinal, item["kind"],
                 item["prompt"], Jsonb(item["options"]), Jsonb(item["accepted"]), Jsonb(item["rubric"]),
                 item["explanation"], item["difficulty"], Jsonb(item["citations"])))
        return quiz["id"]

    async def grade_job(self, owner, course, job, usage, attempt):
        async with self.scope(owner, course) as conn:
            record = await self.attempt_row(conn, course, attempt)
            questions = await self.assessment_questions(conn, course, record)
            quiz = await required(conn, f"select language from {QUIZZES} where id = %s", (record["quiz_id"],))
        results = {str(question["id"]): objective(question) for question in questions}
        semantic = [{"question": str(question["id"]), "prompt": question["prompt"], "answer": question["answer"],
                     "rubric": question["rubric"], "source": question["citations"][0]["excerpt"]}
                    for question in questions if results[str(question["id"])] is None]
        # One bounded batch, even for 20 maximum-length answers. Long answers that
        # would exceed the shared budget for an external call require a shorter retry.
        data = {"language": quiz["language"], "answers": semantic}
        if semantic:
            if len(json.dumps(data, ensure_ascii=False).encode()) > 32_000:
                raise ProviderError("grading_input_limit")
            body = await self.model_call(owner, course, job, usage, "learning_grade", GradingOutput, GRADE_SYSTEM,
                                         data, 4500, offline_grade)
            results.update(rubric_results(body, {item["question"] for item in semantic}))
        async with self.scope(owner, course, write=True) as conn:
            await self.active_job(conn, course, job)
            record = await self.attempt_row(conn, course, attempt)
            if record["status"] != "grading" or record["grading_job_id"] != job:
                raise Stopped
            current = await self.assessment_questions(conn, course, record)
            for question in current:
                if question["sources_changed"]:
                    results[str(question["id"])] = objective(question)
            await self.finish_attempt(conn, owner, course, record, current, results)
            await self.complete(conn, job, {"artifact_id": str(attempt)}, usage)
