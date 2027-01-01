from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from psycopg.errors import CheckViolation
from pydantic import BaseModel

from .database import many, one, scoped
from .errors import AppError
from .knowledge.status import PROCESSING_FIELDS, PROCESSING_JOIN
from .library import COURSE_FIELDS, missing_file
from .models import Course, CourseFields, Material, Payload

VISIBLE = "select ai_buddy_private.visible_library_folders()"


class FolderFields(CourseFields):
    parent_id: UUID | None = None


class MoveFile(Payload):
    folder_id: UUID


class StudyActivity(BaseModel):
    kind: Literal["note", "deck", "attempt"]
    id: UUID
    folder_id: UUID
    title: str


async def visible_folder(conn, folder: UUID) -> None:
    if not await one(conn, f"select id from ({VISIBLE}) as f(id) where id = %s", (folder,)):
        raise AppError(404, "folder_not_found", "This folder could not be found.")


async def lock_tree(conn, owner: UUID) -> None:
    await conn.execute("select ai_buddy_private.lock_library_tree(%s)", (owner,))


def folder_routes(auth) -> APIRouter:
    router = APIRouter(prefix="/v1")
    Identity = Annotated[tuple, Depends(auth)]

    @router.get("/folders", response_model=list[Course])
    async def folders(request: Request, identity: Identity, trash: bool = False):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            condition = "trashed_at is not null" if trash else f"id in ({VISIBLE})"
            return await many(conn, f"""select {COURSE_FIELDS} from public.courses
                where {condition} order by updated_at desc, id""")

    @router.post("/folders", response_model=Course, status_code=201)
    async def create(request: Request, identity: Identity, body: FolderFields):
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            await lock_tree(conn, owner)
            if body.parent_id is not None:
                await visible_folder(conn, body.parent_id)
            return await one(conn, f"""insert into public.courses (owner_id, parent_id, title, description)
                values (%s, %s, %s, %s) returning {COURSE_FIELDS}""",
                             (owner, body.parent_id, body.title, body.description))

    @router.put("/folders/{folder}", response_model=Course)
    async def edit(request: Request, identity: Identity, folder: UUID, body: FolderFields):
        owner = identity[0].id
        try:
            async with scoped(request.app.state.pool, owner) as conn:
                await lock_tree(conn, owner)
                await visible_folder(conn, folder)
                if body.parent_id is not None:
                    await visible_folder(conn, body.parent_id)
                return await one(conn, f"""update public.courses set title = %s, description = %s, parent_id = %s
                    where id = %s returning {COURSE_FIELDS}""", (body.title, body.description, body.parent_id, folder))
        except CheckViolation as exc:
            if exc.diag.constraint_name != "folder_parent_cycle":
                raise
            raise AppError(409, "folder_parent_cycle", "A folder cannot be moved into itself or one of its subfolders.") from None

    @router.delete("/folders/{folder}", status_code=204)
    async def trash_folder(request: Request, identity: Identity, folder: UUID):
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            await lock_tree(conn, owner)
            await visible_folder(conn, folder)
            await conn.execute("update public.courses set trashed_at = now() where id = %s", (folder,))
        return Response(status_code=204)

    @router.post("/folders/{folder}/restore", response_model=Course)
    async def restore(request: Request, identity: Identity, folder: UUID):
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            await lock_tree(conn, owner)
            row = await one(conn, "select parent_id from public.courses where id = %s and trashed_at is not null", (folder,))
            if row is None:
                raise AppError(404, "folder_not_found", "This folder could not be found in Trash.")
            parent = row["parent_id"]
            if parent is not None:
                parent_visible = await one(conn, f"select id from ({VISIBLE}) as f(id) where id = %s", (parent,))
                if not parent_visible:
                    raise AppError(409, "restore_parent_first", "Restore the parent folder first.")
            return await one(conn, f"""update public.courses set trashed_at = null where id = %s
                returning {COURSE_FIELDS}""", (folder,))

    @router.get("/library/files", response_model=list[Material])
    async def files(request: Request, identity: Identity, folder: UUID | None = None,
                    q: str = "", recent: bool = False, offset: int = 0):
        if len(q) > 120 or offset < 0:
            raise AppError(422, "invalid_request", "Check the supplied fields and try again.")
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            if folder is not None:
                await visible_folder(conn, folder)
            return await many(conn, f"""select m.*, {PROCESSING_FIELDS}
                from public.materials m {PROCESSING_JOIN}
                where coalesce(m.library_folder_id, m.course_id) in ({VISIBLE})
                  and (%s::uuid is null or coalesce(m.library_folder_id, m.course_id) = %s)
                  and strpos(lower(m.display_name), lower(%s)) > 0
                order by m.updated_at desc, m.id limit %s offset %s""",
                              (folder, folder, q.strip(), 8 if recent else 100, offset))

    @router.put("/library/files/{material}/folder", status_code=204)
    async def move_file(request: Request, identity: Identity, material: UUID, body: MoveFile):
        owner = identity[0].id
        async with scoped(request.app.state.pool, owner) as conn:
            await lock_tree(conn, owner)
            await visible_folder(conn, body.folder_id)
            row = await one(conn, f"""select m.course_id from public.materials m
                join public.courses c on c.id = m.course_id and c.status = 'active'
                where m.id = %s and m.status = 'uploaded'
                  and coalesce(m.library_folder_id, m.course_id) in ({VISIBLE}) for update of m""", (material,))
            if row is None:
                raise missing_file()
            await conn.execute("update public.materials set library_folder_id = %s where id = %s",
                               (body.folder_id if row["course_id"] != body.folder_id else None, material))
        return Response(status_code=204)

    @router.get("/library/activity", response_model=list[StudyActivity])
    async def activity(request: Request, identity: Identity, kind: Literal["note", "deck", "attempt"] | None = None):
        async with scoped(request.app.state.pool, identity[0].id) as conn:
            return await many(conn, f"""with visible(id) as ({VISIBLE}), activity as (
                select 'note' kind, n.id, n.course_id folder_id, n.title, n.updated_at from ai_buddy_private.learning_notes n
                  join visible v on n.course_id = v.id
                union all
                select 'deck', d.id, d.course_id, d.title, d.created_at from ai_buddy_private.learning_decks d
                  join visible v on d.course_id = v.id
                union all
                select 'attempt', a.id, a.course_id, q.title, a.created_at from ai_buddy_private.learning_attempts a
                  join ai_buddy_private.learning_quizzes q on q.id = a.quiz_id and q.course_id = a.course_id
                  join visible v on a.course_id = v.id
                )
                select kind, id, folder_id, title from activity where (%s::text is null or kind = %s)
                order by updated_at desc, id limit %s""", (kind, kind, 50 if kind else 6))

    return router
