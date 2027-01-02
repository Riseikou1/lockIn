import asyncio
import json
import logging
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from tempfile import SpooledTemporaryFile
from time import perf_counter
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID, uuid4

import httpx
import psycopg
from dodopayments import AsyncDodoPayments
from fastapi import BackgroundTasks, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from .config import BUCKET, Settings
from .database import pool_for
from .errors import AppError, StorageError
from .folders import folder_routes
from .chat import Chat, chat_routes
from .credentials import Credentials, credential_routes
from .billing import Billing, billing_routes
from .knowledge.processing import ProcessingService
from .knowledge.repository import Knowledge
from .knowledge.routes import knowledge_routes
from .knowledge.tutor import Tutor
from .learning.jobs import Learning
from .learning.explanations import explanation_routes
from .learning.routes import learning_routes
from .library import Library
from .models import Course, CourseFields, Download, Limits, Material, MaterialName, Profile
from .study_plan import study_plan_routes
from .supabase import Supabase
from .validation import TYPES, filename, validate_file

log = logging.getLogger("uvicorn.error")
bearer = HTTPBearer(auto_error=False)


def error_response(request: Request, status: int, code: str, message: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse({"error": {"code": code, "message": message, "request_id": request.state.request_id}},
                        status, headers=headers)


def create_app(settings: Settings | None = None, *, model_transport=None, billing_transport=None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = pool_for(settings)
        await pool.open()
        try:
            async with httpx.AsyncClient(base_url=settings.supabase_url, timeout=httpx.Timeout(35, connect=5),
                                         limits=httpx.Limits(max_connections=32), trust_env=False) as client:
                supabase = Supabase(settings, client)
                app.state.pool = pool
                app.state.supabase = supabase
                app.state.library = Library(pool, supabase)
                app.state.upload_slots = asyncio.Semaphore(4)
                async with httpx.AsyncClient(timeout=httpx.Timeout(17, connect=4), trust_env=False,
                                             limits=httpx.Limits(max_connections=12), transport=model_transport) as model_client, AsyncExitStack() as stack:
                    dodo = None
                    if settings.dodo_api_key:
                        dodo = await stack.enter_async_context(AsyncDodoPayments(
                            bearer_token=settings.dodo_api_key.get_secret_value(),
                            webhook_key=settings.dodo_webhook_key.get_secret_value() if settings.dodo_webhook_key else None,
                            environment=settings.dodo_environment, base_url=None, max_retries=0,
                            http_client=httpx.AsyncClient(timeout=10, trust_env=False, transport=billing_transport),
                        ))
                    app.state.billing = Billing(pool, dodo, settings)
                    app.state.credentials = Credentials(pool, model_client, settings, app.state.billing)
                    app.state.processing = ProcessingService(app.state.library)
                    app.state.chat = Chat(pool, app.state.credentials, app.state.processing)
                    knowledge = Knowledge(pool, app.state.library, app.state.credentials)
                    app.state.knowledge = knowledge
                    app.state.tutor = Tutor(knowledge)
                    app.state.learning = Learning(knowledge)
                    async def recheck_storage():
                        while True:
                            await asyncio.sleep(30)
                            try:
                                await app.state.library.recheck_storage()
                            except Exception as exc:
                                log.warning(json.dumps({"event": "storage_recheck_failed", "type": type(exc).__name__}))
                    cleanup = asyncio.create_task(recheck_storage())
                    try:
                        yield
                    finally:
                        cleanup.cancel()
                        with suppress(asyncio.CancelledError):
                            await cleanup
        finally:
            await pool.close()

    app = FastAPI(title="LockIn API", version="5.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_metadata(request: Request, call_next):
        request.state.request_id = str(uuid4())
        start = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            log.error(json.dumps({"event": "unhandled_error", "type": type(exc).__name__, "request_id": request.state.request_id}))
            response = error_response(request, 500, "internal_error", "The request could not be completed.")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        log.info(json.dumps({"event": "request", "method": request.method, "route": getattr(route, "path", None),
                             "status": response.status_code, "duration_ms": round((perf_counter() - start) * 1000),
                             "request_id": request.state.request_id}))
        return response

    @app.exception_handler(AppError)
    async def handle_app(request: Request, exc: AppError):
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, _: RequestValidationError):
        return error_response(request, 422, "invalid_request", "Check the supplied fields and try again.")

    @app.exception_handler(HTTPException)
    async def handle_http(request: Request, exc: HTTPException):
        return error_response(request, exc.status_code, "http_error", str(exc.detail))

    async def unavailable(request: Request, exc: Exception):
        dependency = getattr(request.state, "dependency", None)
        if dependency is None and isinstance(exc, (psycopg.Error, PoolTimeout)):
            dependency = "postgres"
        if dependency is None and isinstance(exc, StorageError):
            dependency = "storage"
        log.warning(json.dumps({"event": "dependency_error", "type": type(exc).__name__,
                                "dependency": dependency, "sqlstate": getattr(exc, "sqlstate", None),
                                "request_id": request.state.request_id}))
        return error_response(request, 503, "service_unavailable", "A required service is temporarily unavailable. Try again.")

    for error in (psycopg.Error, PoolTimeout, StorageError, httpx.HTTPError):
        app.add_exception_handler(error, unavailable)

    async def auth(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> tuple[Profile, str]:
        if credentials is None or len(credentials.credentials) > 8192:
            raise AppError(401, "unauthorized", "Sign in to continue.")
        token = credentials.credentials
        return await request.app.state.supabase.profile(token), token

    Identity = Annotated[tuple[Profile, str], Depends(auth)]

    def library(request: Request) -> Library:
        return request.app.state.library

    Store = Annotated[Library, Depends(library)]
    app.include_router(knowledge_routes(auth))
    app.include_router(credential_routes(auth))
    app.include_router(chat_routes(auth))
    app.include_router(learning_routes(auth))
    app.include_router(folder_routes(auth))
    app.include_router(study_plan_routes(auth))
    app.include_router(explanation_routes(auth))
    app.include_router(billing_routes(auth))

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def ready(request: Request) -> dict[str, str]:
        request.state.dependency = "postgres"
        async with request.app.state.pool.connection() as conn:
            await conn.execute("select provider from ai_buddy_private.ai_credentials limit 0")
            await conn.execute("select id, parent_id from public.courses limit 0")
            await conn.execute("select id from public.materials limit 0")
            await conn.execute("select consent_revision from ai_buddy_private.knowledge_preferences limit 0")
            await conn.execute("select grounding_us from ai_buddy_private.tutor_turns limit 0")
            await conn.execute("select note_id from ai_buddy_private.learning_note_attachments limit 0")
            await conn.execute("select revision from ai_buddy_private.study_plans limit 0")
            await conn.execute("select version from ai_buddy_private.explanation_jobs limit 0")
            if request.app.state.billing.enabled:
                await conn.execute("select paid_until from ai_buddy_private.billing_subscriptions limit 0")
                await conn.execute("select output_tokens from ai_buddy_private.billing_ai_usage limit 0")
        service = request.app.state.supabase
        request.state.dependency = "auth"
        response = await service.client.get("/auth/v1/health", headers={"apikey": service.public_key})
        response.raise_for_status()
        request.state.dependency = "storage"
        bucket = await service.storage("GET", f"/bucket/{BUCKET}")
        if bucket.json().get("public") is not False:
            raise StorageError
        return {"status": "ready"}

    @app.get("/v1/me")
    async def me(identity: Identity) -> Profile:
        return identity[0]

    @app.get("/v1/limits")
    async def limits(identity: Identity) -> Limits:
        return Limits(max_upload_bytes=settings.max_upload_bytes, allowed_extensions=list(TYPES))

    @app.get("/v1/courses", response_model=list[Course])
    async def courses(identity: Identity, store: Store, q: Annotated[str, Query(max_length=120, pattern=r"^[^\x00-\x1F\x7F]*$")] = "",
                      sort: Literal["recent", "title", "oldest"] = "recent"):
        return await store.courses(identity[0].id, q.strip(), sort)

    @app.post("/v1/courses", response_model=Course, status_code=201)
    async def create_course(payload: CourseFields, identity: Identity, store: Store):
        return await store.create_course(identity[0].id, payload)

    @app.get("/v1/courses/{course}", response_model=Course)
    async def get_course(course: UUID, identity: Identity, store: Store):
        return await store.get_course(identity[0].id, course)

    @app.patch("/v1/courses/{course}", response_model=Course)
    async def edit_course(course: UUID, payload: CourseFields, identity: Identity, store: Store):
        return await store.change_course(identity[0].id, course, payload)

    @app.delete("/v1/courses/{course}", status_code=204)
    async def delete_course(course: UUID, identity: Identity, store: Store) -> Response:
        done = await store.delete_course(identity[0].id, course)
        return Response(status_code=204 if done else 202)

    files_path = "/v1/courses/{course}/files"

    @app.delete(files_path + "/uploads/{upload_id}", status_code=204)
    async def discard_upload(course: UUID, upload_id: UUID, identity: Identity, store: Store, background: BackgroundTasks):
        key = await store.discard_upload(identity[0].id, course, upload_id)
        if key:
            background.add_task(store.clean_discarded_upload, key)
        return Response(status_code=204)

    @app.get(files_path, response_model=list[Material])
    async def files(course: UUID, identity: Identity, store: Store):
        return await store.materials(identity[0].id, course)

    @app.put(files_path + "/uploads/{upload_id}", response_model=Material, openapi_extra={
        "requestBody": {"required": True, "content": {"application/octet-stream": {
            "schema": {"type": "string", "format": "binary"},
        }}},
    })
    async def upload_file(course: UUID, upload_id: UUID, identity: Identity, store: Store, request: Request,
                          x_filename: Annotated[str, Header(max_length=2048)]):
        await store.get_course(identity[0].id, course)
        try:
            name = unquote(x_filename, errors="strict")
        except UnicodeDecodeError:
            raise AppError(422, "invalid_filename", "The original filename is not valid UTF-8.") from None
        filename(name)
        content_length = request.headers.get("content-length")
        if content_length is not None and (not content_length.isascii() or not content_length.isdecimal() or len(content_length) > 20):
            raise AppError(400, "invalid_content_length", "The upload has an invalid size header.")
        too_large = AppError(413, "file_too_large", "The file exceeds this workspace’s per-file upload limit.")
        if content_length is not None and int(content_length) > settings.max_upload_bytes:
            raise too_large
        slots = request.app.state.upload_slots
        if slots.locked():
            raise AppError(429, "upload_busy", "Uploads are busy. Try again shortly.")
        try:
            async with asyncio.timeout(55), slots:
                with SpooledTemporaryFile(max_size=1024**2) as stream:
                    size = 0
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > settings.max_upload_bytes:
                            raise too_large
                        await run_in_threadpool(stream.write, chunk)
                    if not size:
                        raise AppError(422, "empty_file", "Choose a file that is not empty.")
                    validated = await run_in_threadpool(validate_file, stream, name, size)
                    return await store.upload(identity[0].id, course, upload_id, stream, validated)
        except TimeoutError:
            raise AppError(408, "upload_interrupted", "The upload took too long. Retry with the same file.") from None

    @app.get(files_path + "/{material}", response_model=Material)
    async def get_file(course: UUID, material: UUID, identity: Identity, store: Store):
        return await store.get_material(identity[0].id, course, material)

    @app.patch(files_path + "/{material}", response_model=Material)
    async def rename_file(course: UUID, material: UUID, payload: MaterialName, identity: Identity, store: Store):
        return await store.rename(identity[0].id, course, material, payload.display_name)

    @app.post(files_path + "/{material}/download")
    async def download_file(course: UUID, material: UUID, identity: Identity, store: Store) -> Download:
        return await store.download(identity[0].id, identity[1], course, material)

    @app.get(files_path + "/{material}/content")
    async def file_content(course: UUID, material: UUID, identity: Identity, store: Store):
        row = await store.downloadable(identity[0].id, course, material)
        storage = store.storage
        path = f"/storage/v1/object/{BUCKET}/{row['object_key']}"
        upstream = await storage.client.send(storage.client.build_request("GET", path, headers=storage.write_headers),
                                             stream=True)
        if not upstream.is_success:
            await upstream.aclose()
            raise StorageError

        async def body():
            try:
                async for chunk in upstream.aiter_bytes(128 * 1024):
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(body(), media_type=row["media_type"], headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['display_name'], safe='')}",
            "Content-Length": str(row["size_bytes"]),
            "X-Content-Type-Options": "nosniff",
        })

    @app.delete(files_path + "/{material}", status_code=204)
    async def delete_file(course: UUID, material: UUID, identity: Identity, store: Store, background: BackgroundTasks) -> Response:
        key = await store.delete_file(identity[0].id, course, material)
        if key:
            background.add_task(store.clean_discarded_upload, key)
        return Response(status_code=204)

    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Filename"], expose_headers=["X-Request-ID"])
    return app
