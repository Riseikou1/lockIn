from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .database import one, scoped
from .errors import AppError
from .folders import lock_tree, visible_folder
from .models import Payload, Title

TABLE = "ai_buddy_private.study_plans"
MAX_TASKS = 100


class PlanInput(Payload):
    starts_on: date
    exam_on: date
    minutes_per_day: int = Field(ge=15, le=480)
    session_minutes: int = Field(ge=10, le=120)
    folder_ids: list[UUID] = Field(min_length=1, max_length=8)


class GeneratePlan(PlanInput):
    revision: int = Field(ge=0)


class PlanTask(BaseModel):
    id: UUID
    folder_id: UUID
    topic_id: UUID | None
    title: str
    reason: Literal["review", "coverage", "materials", "recall"]
    score: int | None = None
    first_questions: int = 0
    day: date
    minutes: int
    status: Literal["proposed", "accepted", "dismissed", "completed"] = "proposed"


class Plan(BaseModel):
    revision: int
    input: PlanInput
    tasks: list[PlanTask]


class EditTask(Payload):
    revision: int = Field(ge=1)
    status: Literal["proposed", "accepted", "dismissed", "completed"]
    title: Title
    day: date


def plan_tasks(config: PlanInput, folders: list[tuple]) -> list[PlanTask]:
    candidates = []
    for folder, topic_rows in folders:
        for topic in topic_rows:
            score = topic["score"]
            count = topic["first_objective"]
            if score is not None and score < 65:
                order, reason = (0, score, count), "review"
            elif count < 5:
                order, reason = (1, count, score or 0), "coverage"
            else:
                order, reason = (3, score, count), "recall"
            candidates.append((order, folder, topic, reason))
        if not topic_rows:
            candidates.append(((2, 0, 0), folder, None, "materials"))
    candidates.sort(key=lambda item: (*item[0], str(item[1]["id"]), str(item[2]["id"]) if item[2] else ""))
    slots_per_day = config.minutes_per_day // config.session_minutes
    days = (config.exam_on - config.starts_on).days
    jobs = []
    for index, (_, folder, topic, reason) in enumerate(candidates[:min(MAX_TASKS, slots_per_day * days)]):
        jobs.append(PlanTask(
            id=uuid4(), folder_id=folder["id"], topic_id=topic["id"] if topic else None,
            title=topic["name"] if topic else folder["title"], reason=reason,
            score=topic["score"] if topic else None, first_questions=topic["first_objective"] if topic else 0,
            day=config.starts_on + timedelta(days=index // slots_per_day), minutes=config.session_minutes,
        ))
    return jobs


def conflict() -> AppError:
    return AppError(409, "study_plan_conflict", "The plan changed. Reload it before saving.")


def study_plan_routes(auth) -> APIRouter:
    router = APIRouter(prefix="/v1/study-plan")
    Identity = Annotated[tuple, Depends(auth)]

    @router.get("", response_model=Plan | None)
    async def get(request: Request, identity: Identity):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            return await one(conn, f"select revision, input, tasks from {TABLE}")

    @router.post("", response_model=Plan, status_code=201)
    async def generate(request: Request, identity: Identity, body: GeneratePlan):
        owner = identity[0].id
        config = PlanInput.model_validate(body.model_dump(exclude={"revision"}))
        today = date.today()
        dates_valid = (today - timedelta(days=1) <= config.starts_on <= today + timedelta(days=180)
                       and 1 <= (config.exam_on - config.starts_on).days <= 180)
        if not dates_valid or config.session_minutes > config.minutes_per_day or len(set(config.folder_ids)) != len(config.folder_ids):
            raise AppError(422, "invalid_study_plan", "Choose a start before the exam and a session that fits your daily time.")
        state = request.app.state
        sources = []
        for folder_id in config.folder_ids:
            async with scoped(state.pool, owner) as conn:
                await visible_folder(conn, folder_id)
                folder = await state.library.course(conn, folder_id)
            progress = await state.learning.progress(owner, folder_id)
            sources.append((folder, progress["topics"]))
        tasks = plan_tasks(config, sources)
        async with scoped(state.pool, owner) as conn:
            await lock_tree(conn, owner)
            for folder_id in config.folder_ids:
                await visible_folder(conn, folder_id)
            current = await one(conn, f"select revision from {TABLE} for update")
            if body.revision != (current["revision"] if current else 0):
                raise conflict()
            return await one(conn, f"""insert into {TABLE} (owner_id, revision, input, tasks)
                values (%s, 1, %s, %s) on conflict (owner_id) do update
                set revision = {TABLE}.revision + 1, input = excluded.input, tasks = excluded.tasks,
                    updated_at = now() returning revision, input, tasks""",
                             (owner, Jsonb(config.model_dump(mode="json")), Jsonb([task.model_dump(mode="json") for task in tasks])))

    @router.put("/tasks/{task_id}", response_model=Plan)
    async def update(request: Request, identity: Identity, task_id: UUID, body: EditTask):
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            row = await one(conn, f"select revision, input, tasks from {TABLE} for update")
            if not row or row["revision"] != body.revision:
                raise conflict()
            plan = Plan.model_validate(row)
            task = next((item for item in plan.tasks if item.id == task_id), None)
            if not task:
                raise AppError(404, "study_task_not_found", "This study task could not be found.")
            if not plan.input.starts_on <= body.day < plan.input.exam_on:
                raise AppError(422, "study_task_date", "Choose a day within the study plan.")
            allotted = sum(item.minutes for item in plan.tasks if item.id != task.id and item.day == body.day
                           and item.status != "dismissed")
            if body.status != "dismissed" and allotted + task.minutes > plan.input.minutes_per_day:
                raise AppError(409, "study_task_budget", "This task would exceed that day's available study time.")
            task.status, task.title, task.day = body.status, body.title, body.day
            return await one(conn, f"""update {TABLE} set revision = revision + 1, updated_at = now(), tasks = %s
                where owner_id = %s returning revision, input, tasks""",
                             (Jsonb([item.model_dump(mode="json") for item in plan.tasks]), owner))

    return router
