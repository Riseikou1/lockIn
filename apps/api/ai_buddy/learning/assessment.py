"""Assessment, review scheduling, and the versioned mastery calculation."""
from datetime import timedelta
from decimal import Decimal
import re
import unicodedata

from psycopg.types.json import Jsonb

from ..database import many, one
from ..errors import AppError
from ..knowledge.providers import ProviderError
from .workspace import (ANSWERS, ATTEMPTS, CARDS, DECKS, EVIDENCE, JOBS, QUESTIONS, QUIZZES, REVIEWS,
                        SESSIONS, TOPICS, conflict, decorate_refs, live_refs, required)

INTERVALS = {"again": timedelta(minutes=10), "hard": timedelta(days=1),
             "good": timedelta(days=3), "easy": timedelta(days=7)}
CONFIDENCE = {"again": "0", "hard": ".35", "good": ".7", "easy": "1"}
MASTERY_VERSION = 1
SYMBOLS = re.compile(r"[=<>^_+*/\\²³∑∫±×÷−-]")


def answer_key(value, exact=False):
    text = unicodedata.normalize("NFC", value).strip()
    if exact:
        return text
    return " ".join(text.rstrip(".。").split()).casefold()


def grade(method, points, maximum, explanation, missing_concepts=None, misconceptions=None):
    return {"method": method, "awarded_points": points, "maximum_points": maximum, "explanation": explanation,
            "missing_concepts": missing_concepts or [], "misconceptions": misconceptions or []}


def objective(question):
    answer = question.get("answer", "")
    if question.get("flagged") or question.get("sources_changed"):
        explanation = ("The supporting source changed after generation." if question.get("sources_changed")
                       else "You flagged this question as ambiguous. It was excluded from the score.")
        return grade("ungradable", 0, 0, explanation)
    exact = bool(SYMBOLS.search(question["accepted"][0]))
    matches = any(answer_key(answer, exact) == answer_key(value, exact) for value in question["accepted"])
    if question["rubric"] and answer.strip() and not matches:
        return None
    maximum = 2 if question["rubric"] else 1
    return grade("objective", maximum if matches else 0, maximum, question["explanation"])


def rubric_results(body, ids):
    results = {}
    for item in body.grades:
        if (item.question not in ids or item.question in results or not 0 <= item.points <= 2
                or item.ungradable and item.points != 0 or not 1 <= len(item.explanation.strip()) <= 800
                or any(len(group) > 8 or any(not 1 <= len(text.strip()) <= 240 for text in group)
                       for group in (item.missing_concepts, item.misconceptions))):
            raise ProviderError("invalid_rubric_output")
        all_text = [item.explanation, *item.missing_concepts, *item.misconceptions]
        if any("\x00" in value for value in all_text):
            raise ProviderError("invalid_rubric_output")
        results[item.question] = grade("ungradable" if item.ungradable else "rubric", item.points,
                                       0 if item.ungradable else 2, item.explanation,
                                       item.missing_concepts, item.misconceptions)
    if set(results) != ids:
        raise ProviderError("invalid_rubric_output")
    return results


def offline_grade(data):
    # The offline provider deliberately abstains from semantic judgments.
    return {"grades": [{"question": row["question"], "points": 0, "ungradable": True,
                        "explanation": "Offline grading could not verify this paraphrase against the rubric.",
                        "missing_concepts": [], "misconceptions": []} for row in data["answers"]]}


def mastery(summary):
    attempts = summary["attempts"]
    quiz, reviews = summary["quiz"], summary["reviews"]
    if quiz is None:
        return None, "no_evidence"
    combined = quiz if reviews is None else quiz * Decimal(".85") + reviews * Decimal(".15")
    cap = {1: 84, 2: 94}.get(attempts, 100)
    score = min(cap, max(0, round(combined * 100)))
    return score, ("weak" if score < 40 else "developing" if score < 65 else "proficient" if score < 85 else "strong")


class Assessment:
    async def quizzes(self, owner, course):
        async with self.scope(owner, course) as conn:
            return await many(conn, f"select * from {QUIZZES} where course_id = %s order by created_at desc, id", (course,))

    async def attempts(self, owner, course, quiz=None, offset=0):
        async with self.scope(owner, course) as conn:
            return await many(conn, f"""select * from {ATTEMPTS} where course_id = %s and (%s::uuid is null or quiz_id = %s)
                order by created_at desc, id limit 100 offset %s""", (course, quiz, quiz, offset))

    async def start_attempt(self, owner, course, quiz, request_id):
        async with self.scope(owner, course, write=True) as conn:
            await required(conn, f"select id from {QUIZZES} where course_id = %s and id = %s", (course, quiz))
            replay = await one(conn, f"select * from {ATTEMPTS} where quiz_id = %s and request_id = %s", (quiz, request_id))
            active = await one(conn, f"""select * from {ATTEMPTS} where quiz_id = %s
                and status in ('in_progress','grading')""", (quiz,))
            return replay or active or await one(conn, f"""insert into {ATTEMPTS} (owner_id, course_id, quiz_id, request_id)
                values (%s,%s,%s,%s) returning *""", (owner, course, quiz, request_id))

    async def attempt_row(self, conn, course, attempt):
        return await required(conn, f"""select a.*, j.error_code as grading_error from {ATTEMPTS} a
            left join {JOBS} j on j.id = a.grading_job_id where a.course_id = %s and a.id = %s""", (course, attempt))

    async def questions(self, conn, row):
        return await many(conn, f"""select q.*, coalesce(a.answer, '') as answer, coalesce(a.flagged, false) as flagged, a.grade
            from {QUESTIONS} q left join {ANSWERS} a on a.question_id = q.id and a.attempt_id = %s
            where q.quiz_id = %s order by q.ordinal""", (row["id"], row["quiz_id"]))

    async def attempt(self, owner, course, attempt):
        async with self.scope(owner, course, write=True) as conn:
            await self.expire(conn, reset_course=course)
            row = await self.attempt_row(conn, course, attempt)
            rows = await self.questions(conn, row)
            if row["status"] == "submitted":
                row["questions"] = await decorate_refs(conn, course, rows)
            else:
                public_fields = ("id", "topic_id", "objective_id", "ordinal", "kind", "prompt", "options",
                                 "difficulty", "answer", "flagged")
                row["questions"] = [{key: question[key] for key in public_fields} for question in rows]
            return row

    async def save_answer(self, owner, course, attempt, question, payload):
        async with self.scope(owner, course, write=True) as conn:
            row = await self.attempt_row(conn, course, attempt)
            if row["status"] != "in_progress":
                raise conflict("Answers are locked during or after submission.")
            target = await required(conn, f"select options from {QUESTIONS} where quiz_id = %s and id = %s",
                                    (row["quiz_id"], question))
            if target["options"] and payload.answer and payload.answer not in target["options"]:
                raise AppError(422, "invalid_answer_option", "Choose one of the available options.")
            if row["revision"] != payload.revision:
                recent = await one(conn, f"select answer, flagged from {ANSWERS} where attempt_id = %s and question_id = %s",
                                   (attempt, question))
                if (row["revision"] == payload.revision + 1 and recent
                        and recent == {"answer": payload.answer, "flagged": payload.flagged}):
                    return row
                raise conflict("This attempt changed in another tab. Reload it before editing.")
            await conn.execute(f"""insert into {ANSWERS}
                (owner_id, course_id, quiz_id, attempt_id, question_id, answer, flagged) values (%s,%s,%s,%s,%s,%s,%s)
                on conflict (attempt_id, question_id) do update set answer = excluded.answer, flagged = excluded.flagged""",
                (owner, course, row["quiz_id"], attempt, question, payload.answer, payload.flagged))
            return await one(conn, f"update {ATTEMPTS} set revision = revision + 1 where id = %s returning *", (attempt,))

    async def assessment_questions(self, conn, course, attempt):
        questions = await decorate_refs(conn, course, await self.questions(conn, attempt))
        for question in questions:
            question["sources_changed"] = not question["citations"] or any(
                not cite["available"] for cite in question["citations"])
        return questions

    async def submit_attempt(self, owner, course, attempt, payload):
        async with self.scope(owner, course, write=True) as conn:
            row = await self.attempt_row(conn, course, attempt)
            if row["status"] != "in_progress":
                return row, None
            if row["revision"] != payload.revision:
                raise conflict("This attempt changed. Reload it before submitting.")
            questions = await self.assessment_questions(conn, course, row)
            if not any(question["answer"].strip() or question["flagged"] for question in questions):
                raise AppError(422, "empty_attempt", "Answer or flag at least one question before submitting.")
            answers = {str(question["id"]): objective(question) for question in questions}
            if None not in answers.values():
                await self.finish_attempt(conn, owner, course, row, questions, answers)
                return await self.attempt_row(conn, course, attempt), None
            try:
                job, new = await self.reserve_job(conn, owner, course, payload.request_id, "grade", {"attempt": str(attempt)})
            except AppError as exc:
                if exc.code not in {"external_consent_required", "learning_ai_unavailable"}:
                    raise
                results = {key: result if result is not None else grade(
                    "ungradable", 0, 0, "An approved semantic grader was unavailable for this written answer.")
                    for key, result in answers.items()}
                await self.finish_attempt(conn, owner, course, row, questions, results)
                return await self.attempt_row(conn, course, attempt), None
            if not new:
                if job["id"] != row["grading_job_id"]:
                    raise conflict("This submission identifier is already in use.")
                return row, None
            row = await one(conn, f"""update {ATTEMPTS} set status = 'grading', grading_job_id = %s
                where id = %s returning *""", (job["id"], attempt))
            return row, job["id"]

    async def finish_attempt(self, conn, owner, course, row, questions, results):
        total, max_points = 0, 0
        for question in questions:
            result = results[str(question["id"])]
            points, maximum = result["awarded_points"], result["maximum_points"]
            total += points
            max_points += maximum
            await conn.execute(f"""insert into {ANSWERS}
                (owner_id, course_id, quiz_id, attempt_id, question_id, answer, flagged, grade)
                values (%s,%s,%s,%s,%s,%s,%s,%s)
                on conflict (attempt_id, question_id) do update set grade = excluded.grade""",
                (owner, course, row["quiz_id"], row["id"], question["id"], question["answer"],
                 question["flagged"], Jsonb(result)))
            if maximum:
                await conn.execute(f"""insert into {EVIDENCE}
                    (owner_id, course_id, topic_id, attempt_id, question_id, difficulty, outcome)
                    values (%s,%s,%s,%s,%s,%s,%s) on conflict (attempt_id, question_id) do nothing""",
                    (owner, course, question["topic_id"], row["id"], question["id"], question["difficulty"],
                     Decimal(points) / Decimal(maximum)))
        score = round(Decimal(total) * 100 / Decimal(max_points), 2) if max_points else None
        await conn.execute(f"""update {ATTEMPTS} set status = 'submitted', score = %s, submitted_at = now()
            where id = %s""", (score, row["id"]))

    async def decks(self, owner, course):
        async with self.scope(owner, course) as conn:
            return await many(conn, f"""select * from {DECKS}
                where course_id = %s order by created_at desc, id""", (course,))

    async def save_deck(self, owner, course, payload, deck=None):
        async with self.scope(owner, course, write=True) as conn:
            if payload.topic_id:
                await self.topic_row(conn, course, payload.topic_id)
            if deck:
                return await required(conn, f"""update {DECKS} set title = %s, topic_id = %s
                    where course_id = %s and id = %s returning *""", (payload.title, payload.topic_id, course, deck))
            return await one(conn, f"""insert into {DECKS} (owner_id, course_id, title, topic_id)
                values (%s,%s,%s,%s) returning *""", (owner, course, payload.title, payload.topic_id))

    async def deck_row(self, conn, course, deck):
        return await required(conn, f"select * from {DECKS} where course_id = %s and id = %s", (course, deck))

    async def cards(self, owner, course, deck, offset):
        async with self.scope(owner, course) as conn:
            await self.deck_row(conn, course, deck)
            rows = await many(conn, f"""select * from {CARDS} where deck_id = %s and not archived
                order by due_at, id limit 100 offset %s""", (deck, offset))
            return await decorate_refs(conn, course, rows)

    async def save_card(self, owner, course, deck, payload, card=None):
        async with self.scope(owner, course, write=True) as conn:
            await self.deck_row(conn, course, deck)
            if card:
                row = await required(conn, f"""update {CARDS} set front = %s, back = %s,
                    citations = case when front = %s and back = %s then citations else '[]'::jsonb end,
                    due_at = case when front = %s and back = %s then due_at else now() end
                    where deck_id = %s and id = %s and not archived returning *""",
                    (payload.front, payload.back, payload.front, payload.back, payload.front, payload.back, deck, card))
            else:
                row = await one(conn, f"""insert into {CARDS} (owner_id, course_id, deck_id, front, back)
                    values (%s,%s,%s,%s,%s) returning *""", (owner, course, deck, payload.front, payload.back))
            return (await decorate_refs(conn, course, [row]))[0]

    async def delete_card(self, owner, course, deck, card):
        async with self.scope(owner, course, write=True) as conn:
            await self.deck_row(conn, course, deck)
            await required(conn, f"""update {CARDS} set archived = true
                where deck_id = %s and id = %s returning id""", (deck, card))

    async def review_session(self, owner, course, deck, session=None):
        async with self.scope(owner, course, write=True) as conn:
            await self.deck_row(conn, course, deck)
            if session:
                return await required(conn, f"""update {SESSIONS}
                    set finished_at = coalesce(finished_at, now())
                    where deck_id = %s and id = %s returning *""", (deck, session))
            await conn.execute(f"""update {SESSIONS} set finished_at = now() where deck_id = %s
                and finished_at is null and created_at <= now() - interval '10 minutes'""", (deck,))
            active = await one(conn, f"select * from {SESSIONS} where deck_id = %s and finished_at is null", (deck,))
            return active or await one(conn, f"""insert into {SESSIONS} (owner_id, course_id, deck_id)
                values (%s,%s,%s) returning *""", (owner, course, deck))

    async def review_history(self, owner, course, deck, offset):
        async with self.scope(owner, course) as conn:
            await self.deck_row(conn, course, deck)
            return await many(conn, f"""select * from {REVIEWS} where deck_id = %s
                order by reviewed_at desc, id limit 100 offset %s""", (deck, offset))

    async def review_card(self, owner, course, deck, session, card, rating):
        async with self.scope(owner, course, write=True) as conn:
            parent = await self.deck_row(conn, course, deck)
            review = await required(conn, f"select * from {SESSIONS} where deck_id = %s and id = %s", (deck, session))
            existing = await one(conn, f"select * from {REVIEWS} where session_id = %s and card_id = %s", (session, card))
            if existing:
                if existing["rating"] != rating:
                    raise conflict("This card already has a rating in the review session.")
                return existing
            if review["finished_at"]:
                raise conflict("This review session has ended.")
            entry = await required(conn, f"""select *, due_at <= now() as is_due from {CARDS}
                where deck_id = %s and id = %s and not archived""", (deck, card))
            if not entry["is_due"]:
                raise AppError(409, "card_not_due", "This card is scheduled for a later review.")
            if entry["citations"] and not all(ref["available"] for ref in await live_refs(conn, course, entry["citations"])):
                raise AppError(409, "sources_changed", "A card source changed. Update the card or generate a replacement.")
            row = await one(conn, f"""insert into {REVIEWS}
                (owner_id, course_id, deck_id, session_id, card_id, rating, due_at)
                values (%s,%s,%s,%s,%s,%s,now() + %s) returning *""",
                (owner, course, deck, session, card, rating, INTERVALS[rating]))
            await conn.execute(f"update {CARDS} set due_at = %s where id = %s", (row["due_at"], card))
            if parent["topic_id"]:
                await conn.execute(f"""insert into {EVIDENCE} (owner_id, course_id, topic_id, review_id, outcome)
                    values (%s,%s,%s,%s,%s)""", (owner, course, parent["topic_id"], row["id"], Decimal(CONFIDENCE[rating])))
            return row

    async def progress(self, owner, course):
        async with self.scope(owner, course) as conn:
            topics = await self.topics_rows(conn, course)
            summaries = await many(conn, f"""with weighted as (
                select *, case when assessed_at >= now() - interval '14 days' then 1.0
                    when assessed_at >= now() - interval '45 days' then .65
                    when assessed_at >= now() - interval '90 days' then .40 else .20 end as recency,
                    case difficulty when 'beginner' then 1.0 when 'intermediate' then 1.25
                        when 'advanced' then 1.5 else 1 end as weight
                from {EVIDENCE} where course_id = %s
            )
            select t.id, count(w.question_id) as graded_questions, count(distinct w.attempt_id) as attempts,
                count(w.review_id) as review_count, max(w.assessed_at) as last_practice,
                max(w.assessed_at) filter (where w.attempt_id is not null) as last_assessment,
                sum(w.outcome * w.recency * w.weight) filter (where w.attempt_id is not null)
                    / nullif(sum(w.recency * w.weight) filter (where w.attempt_id is not null), 0) as quiz,
                sum(w.outcome * w.recency) filter (where w.review_id is not null)
                    / nullif(sum(w.recency) filter (where w.review_id is not null), 0) as reviews
            from {TOPICS} t left join weighted w on w.topic_id = t.id
            where t.course_id = %s and not t.archived group by t.id""", (course, course))
            lookup = {summary["id"]: summary for summary in summaries}
            records = []
            for topic in topics:
                summary = lookup[topic["id"]]
                score, level = mastery(summary)
                records.append({"id": topic["id"], "name": topic["name"], "score": score, "level": level,
                                "graded_questions": summary["graded_questions"], "attempts": summary["attempts"],
                                "review_count": summary["review_count"], "last_assessment": summary["last_assessment"],
                                "last_practice": summary["last_practice"], "quiz_average": summary["quiz"],
                                "review_average": summary["reviews"]})
            history = await many(conn, f"""select a.id, a.quiz_id, q.title, a.score, a.submitted_at from {ATTEMPTS} a
                join {QUIZZES} q on q.id = a.quiz_id where a.course_id = %s and a.status = 'submitted'
                order by a.submitted_at desc, a.id limit 20""", (course,))
            reviews = await many(conn, f"""select r.id, r.deck_id, d.title, r.rating, r.reviewed_at, r.due_at
                from {REVIEWS} r join {DECKS} d on d.id = r.deck_id where r.course_id = %s
                order by r.reviewed_at desc, r.id limit 20""", (course,))
            assessed = [row["score"] for row in records if row["score"] is not None]
            return {"version": MASTERY_VERSION, "topics": records, "attempts": history, "reviews": reviews,
                    "course_score": round(sum(assessed) / len(assessed)) if assessed else None,
                    "assessed_topics": len(assessed), "total_topics": len(records)}
