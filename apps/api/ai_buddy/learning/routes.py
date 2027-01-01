from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.routing import APIRoute

from ..errors import AppError
from ..models import Profile
from . import contracts as c
from .jobs import Learning

Offset = Annotated[int, Query(ge=0, le=100_000)]
Revision = Annotated[int, Query(ge=1)]


class BoundedLearningRequests(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            if self.body_field is not None:
                limit = 416 * 1024 if "/notes" in self.path else 24 * 1024
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > limit:
                        raise AppError(413, "request_too_large", "The learning request exceeds its size limit.")
                    body.extend(chunk)
                request._body = bytes(body)
            return await original(request)

        return handler


def learning_routes(auth):
    router = APIRouter(prefix="/v1/courses/{course}/learning", tags=["Learning"], route_class=BoundedLearningRequests)
    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    def get_service(request: Request) -> Learning:
        return request.app.state.learning

    Service = Annotated[Learning, Depends(get_service)]

    @router.get("/notes", response_model=list[c.NoteSummary])
    async def notes(course: UUID, identity: Identity, service: Service, offset: Offset = 0,
                    q: Annotated[str, Query(max_length=120, pattern=r"^[^\x00-\x1F]*$")] = ""):
        return await service.notes(identity[0].id, course, q.strip(), offset)

    @router.post("/notes", response_model=c.Note, status_code=201)
    async def create_note(course: UUID, body: c.NewNote, identity: Identity, service: Service):
        return await service.create_note(identity[0].id, course, body)

    @router.get("/notes/{note}", response_model=c.Note)
    async def get_note(course: UUID, note: UUID, identity: Identity, service: Service):
        return await service.note(identity[0].id, course, note)

    @router.put("/notes/{note}", response_model=c.Note)
    async def save_note(course: UUID, note: UUID, body: c.NoteEdit, identity: Identity, service: Service):
        return await service.edit_note(identity[0].id, course, note, body)

    @router.delete("/notes/{note}", status_code=204)
    async def delete_note(course: UUID, note: UUID, revision: Revision, identity: Identity, service: Service):
        await service.delete_note(identity[0].id, course, note, revision)

    @router.get("/notes/{note}/attachments", response_model=list[c.Attachment])
    async def attachments(course: UUID, note: UUID, identity: Identity, service: Service):
        return await service.attachments(identity[0].id, course, note)

    @router.put("/notes/{note}/attachments/{material}", status_code=204)
    async def attach(course: UUID, note: UUID, material: UUID, identity: Identity, service: Service):
        await service.change_attachment(identity[0].id, course, note, material)

    @router.delete("/notes/{note}/attachments/{material}", status_code=204)
    async def detach(course: UUID, note: UUID, material: UUID, identity: Identity, service: Service):
        await service.change_attachment(identity[0].id, course, note, material, remove=True)

    @router.get("/topics", response_model=list[c.Topic])
    async def topics(course: UUID, identity: Identity, service: Service):
        return await service.topics(identity[0].id, course)

    @router.post("/topics", response_model=c.Topic, status_code=201)
    async def create_topic(course: UUID, body: c.TopicEdit, identity: Identity, service: Service):
        return await service.put_topic(identity[0].id, course, body)

    @router.put("/topics/{topic}", response_model=c.Topic)
    async def edit_topic(course: UUID, topic: UUID, body: c.TopicEdit, identity: Identity, service: Service):
        return await service.put_topic(identity[0].id, course, body, topic)

    @router.delete("/topics/{topic}", status_code=204)
    async def archive_topic(course: UUID, topic: UUID, identity: Identity, service: Service):
        await service.archive_topic(identity[0].id, course, topic)

    @router.post("/topics/{topic}/merge", status_code=204)
    async def merge_topic(course: UUID, topic: UUID, body: c.TopicMerge, identity: Identity, service: Service):
        await service.archive_topic(identity[0].id, course, topic, body.target_id)

    @router.post("/topics/from-job/{job}", response_model=list[c.Topic])
    async def accept_topics(course: UUID, job: UUID, identity: Identity, service: Service):
        return await service.accept_topics(identity[0].id, course, job)

    @router.get("/jobs", response_model=list[c.Job], response_model_exclude_none=True)
    async def jobs(course: UUID, identity: Identity, service: Service):
        return await service.jobs(identity[0].id, course)

    @router.get("/jobs/{job}", response_model=c.Job, response_model_exclude_none=True)
    async def get_job(course: UUID, job: UUID, identity: Identity, service: Service):
        return await service.get_job(identity[0].id, course, job)

    @router.post("/jobs", response_model=c.Job, response_model_exclude_none=True, status_code=202)
    async def start_job(course: UUID, body: c.Generation, identity: Identity, service: Service):
        row, start = await service.start_job(identity[0].id, course, body)
        if start:
            await service.run_job(identity[0].id, course, row["id"])
            row = await service.get_job(identity[0].id, course, row["id"])
        return row

    @router.delete("/jobs/{job}", response_model=c.Job, response_model_exclude_none=True)
    async def cancel_job(course: UUID, job: UUID, identity: Identity, service: Service):
        return await service.cancel_job(identity[0].id, course, job)

    @router.post("/jobs/{job}/retry", response_model=c.Job, response_model_exclude_none=True, status_code=202)
    async def retry_job(course: UUID, job: UUID, body: c.RetryGeneration, identity: Identity, service: Service):
        row, start = await service.retry_job(identity[0].id, course, job, body.request_id, body.consent)
        if start:
            await service.run_job(identity[0].id, course, row["id"])
            row = await service.get_job(identity[0].id, course, row["id"])
        return row

    @router.get("/quizzes", response_model=list[c.Quiz])
    async def quizzes(course: UUID, identity: Identity, service: Service):
        return await service.quizzes(identity[0].id, course)

    @router.get("/attempts", response_model=list[c.AttemptSummary])
    async def attempts(course: UUID, identity: Identity, service: Service, quiz: UUID | None = None, offset: Offset = 0):
        return await service.attempts(identity[0].id, course, quiz, offset)

    @router.post("/quizzes/{quiz}/attempts", response_model=c.AttemptSummary, status_code=201)
    async def start_attempt(course: UUID, quiz: UUID, body: c.AttemptStart, identity: Identity, service: Service):
        return await service.start_attempt(identity[0].id, course, quiz, body.request_id)

    @router.get("/attempts/{attempt}", response_model=c.Attempt, response_model_exclude_none=True)
    async def attempt(course: UUID, attempt: UUID, identity: Identity, service: Service):
        return await service.attempt(identity[0].id, course, attempt)

    @router.put("/attempts/{attempt}/answers/{question}", response_model=c.AttemptSummary)
    async def save_answer(course: UUID, attempt: UUID, question: UUID, body: c.AnswerEdit, identity: Identity, service: Service):
        return await service.save_answer(identity[0].id, course, attempt, question, body)

    @router.post("/attempts/{attempt}/submit", response_model=c.AttemptSummary)
    async def submit(course: UUID, attempt: UUID, body: c.AttemptSubmit, identity: Identity, service: Service):
        row, job = await service.submit_attempt(identity[0].id, course, attempt, body)
        if job:
            await service.run_job(identity[0].id, course, job)
            row = await service.attempt(identity[0].id, course, attempt)
        return row

    @router.get("/decks", response_model=list[c.Deck])
    async def decks(course: UUID, identity: Identity, service: Service):
        return await service.decks(identity[0].id, course)

    @router.post("/decks", response_model=c.Deck, status_code=201)
    async def create_deck(course: UUID, body: c.DeckEdit, identity: Identity, service: Service):
        return await service.save_deck(identity[0].id, course, body)

    @router.put("/decks/{deck}", response_model=c.Deck)
    async def edit_deck(course: UUID, deck: UUID, body: c.DeckEdit, identity: Identity, service: Service):
        return await service.save_deck(identity[0].id, course, body, deck)

    @router.get("/decks/{deck}/cards", response_model=list[c.Card])
    async def cards(course: UUID, deck: UUID, identity: Identity, service: Service, offset: Offset = 0):
        return await service.cards(identity[0].id, course, deck, offset)

    @router.post("/decks/{deck}/cards", response_model=c.Card, status_code=201)
    async def create_card(course: UUID, deck: UUID, body: c.CardEdit, identity: Identity, service: Service):
        return await service.save_card(identity[0].id, course, deck, body)

    @router.put("/decks/{deck}/cards/{card}", response_model=c.Card)
    async def edit_card(course: UUID, deck: UUID, card: UUID, body: c.CardEdit, identity: Identity, service: Service):
        return await service.save_card(identity[0].id, course, deck, body, card)

    @router.delete("/decks/{deck}/cards/{card}", status_code=204)
    async def delete_card(course: UUID, deck: UUID, card: UUID, identity: Identity, service: Service):
        await service.delete_card(identity[0].id, course, deck, card)

    @router.post("/decks/{deck}/reviews/sessions", response_model=c.ReviewSession, status_code=201)
    async def start_review(course: UUID, deck: UUID, identity: Identity, service: Service):
        return await service.review_session(identity[0].id, course, deck)

    @router.post("/decks/{deck}/reviews/sessions/{session}/finish", response_model=c.ReviewSession)
    async def finish_review(course: UUID, deck: UUID, session: UUID, identity: Identity, service: Service):
        return await service.review_session(identity[0].id, course, deck, session)

    @router.get("/decks/{deck}/reviews", response_model=list[c.Review])
    async def reviews(course: UUID, deck: UUID, identity: Identity, service: Service, offset: Offset = 0):
        return await service.review_history(identity[0].id, course, deck, offset)

    @router.put("/decks/{deck}/reviews/sessions/{session}/cards/{card}", response_model=c.Review)
    async def review_card(course: UUID, deck: UUID, session: UUID, card: UUID, body: c.ReviewEdit, identity: Identity, service: Service):
        return await service.review_card(identity[0].id, course, deck, session, card, body.rating)

    @router.get("/progress", response_model=c.Progress)
    async def progress(course: UUID, identity: Identity, service: Service):
        return await service.progress(identity[0].id, course)

    @router.get("/mistakes", response_model=list[c.Mistake])
    async def mistakes(course: UUID, identity: Identity, service: Service, offset: Offset = 0):
        return await service.mistakes(identity[0].id, course, offset)

    return router
