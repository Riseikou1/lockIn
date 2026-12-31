from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.routing import APIRoute

from ..errors import AppError
from ..models import Profile
from .contracts import (
    Conversation, DocumentPreview, Evidence, ExternalConsent, NewConversation,
    ProviderSettings, Question, Turn,
)

from .status import Processing


class SmallRequests(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            if request.method in {"POST", "PUT"} and self.body_field is not None:
                body = bytearray()
                async for part in request.stream():
                    if len(body) + len(part) > 24 * 1024:
                        raise AppError(413, "request_too_large", "The request exceeds the tutor input limit.")
                    body.extend(part)
                # The normal FastAPI request parser still validates the same body.
                request._body = bytes(body)
            return await original(request)

        return handler


def knowledge_routes(auth):
    router = APIRouter(prefix="/v1/courses/{course}", route_class=SmallRequests, tags=["Knowledge"])
    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    @router.get("/knowledge/config", response_model=ProviderSettings)
    async def config(course: UUID, identity: Identity, request: Request):
        return await request.app.state.knowledge.configuration(identity[0].id, course)

    @router.put("/knowledge/config", response_model=ProviderSettings)
    async def consent(course: UUID, body: ExternalConsent, identity: Identity, request: Request):
        return await request.app.state.knowledge.configuration(identity[0].id, course, body.allow_openai)

    @router.post("/files/{material}/processing", response_model=Processing, status_code=202)
    async def process(course: UUID, material: UUID, identity: Identity, request: Request):
        return await request.app.state.knowledge.process(identity[0].id, course, material, cancel=False)

    @router.delete("/files/{material}/processing", response_model=Processing)
    async def cancel_processing(course: UUID, material: UUID, identity: Identity, request: Request):
        return await request.app.state.knowledge.process(identity[0].id, course, material, cancel=True)

    @router.get("/files/{material}/preview", response_model=DocumentPreview)
    async def preview(course: UUID, material: UUID, identity: Identity, request: Request,
                      offset: Annotated[int, Query(ge=0, le=2400)] = 0):
        return await request.app.state.knowledge.preview(identity[0].id, course, material, offset)

    @router.get("/knowledge/search", response_model=list[Evidence])
    async def search(course: UUID, identity: Identity, request: Request, material: UUID | None = None,
                     q: Annotated[str, Query(max_length=180, pattern=r"^[^\x00-\x1F\x7F]*$")] = "",
                     limit: Annotated[int, Query(ge=1, le=32)] = 16):
        return await request.app.state.knowledge.search_sources(identity[0].id, course, q.strip(), material, limit)

    @router.get("/knowledge/evidence/{chunk}", response_model=Evidence)
    async def evidence(course: UUID, chunk: UUID, identity: Identity, request: Request):
        return await request.app.state.knowledge.evidence(identity[0].id, course, chunk)

    @router.get("/tutor/conversations", response_model=list[Conversation])
    async def conversations(course: UUID, identity: Identity, request: Request):
        return await request.app.state.tutor.conversations(identity[0].id, course)

    @router.post("/tutor/conversations", response_model=Conversation, status_code=201)
    async def create(course: UUID, body: NewConversation, identity: Identity, request: Request):
        return await request.app.state.tutor.create(identity[0].id, course, body.source_ids)

    @router.get("/tutor/conversations/{thread}/turns", response_model=list[Turn])
    async def turns(course: UUID, thread: UUID, identity: Identity, request: Request, before: datetime | None = None):
        return await request.app.state.tutor.turns(identity[0].id, course, thread, before)

    @router.post("/tutor/conversations/{thread}/turns", response_model=Turn, status_code=202)
    async def ask(course: UUID, thread: UUID, body: Question, identity: Identity, request: Request,
                  tasks: BackgroundTasks):
        tutor = request.app.state.tutor
        turn, fresh = await tutor.submit(identity[0].id, course, thread, body)
        if fresh:
            tasks.add_task(tutor.run, identity[0].id, course, thread, turn["id"])
        return turn

    @router.delete("/tutor/conversations/{thread}/turns/{turn}", response_model=Turn)
    async def cancel_turn(course: UUID, thread: UUID, turn: UUID, identity: Identity, request: Request):
        return await request.app.state.tutor.cancel(identity[0].id, course, thread, turn)

    return router
