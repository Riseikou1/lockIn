from typing import BinaryIO, Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from .database import many, one, scoped
from .errors import AppError, StorageError
from .knowledge.status import PROCESSING_FIELDS, PROCESSING_JOIN
from .models import CourseFields
from .supabase import Supabase
from .validation import ValidatedFile, filename

COURSE_FIELDS = "id, title, description, status, created_at, updated_at, parent_id, trashed_at"
ORDER = {"recent": "updated_at desc, id", "title": "lower(title), id", "oldest": "created_at, id"}


def missing_file() -> AppError:
    return AppError(404, "file_not_found", "This file could not be found.")


class Library:
    def __init__(self, pool: AsyncConnectionPool, storage: Supabase) -> None:
        self.pool = pool
        self.storage = storage

    async def courses(self, owner: UUID, query: str, sort: Literal["recent", "title", "oldest"]) -> list[dict]:
        async with scoped(self.pool, owner) as conn:
            return await many(conn, f"""select {COURSE_FIELDS} from public.courses
                where %s = '' or strpos(lower(title || ' ' || description), lower(%s)) > 0
                order by {ORDER[sort]}""", (query, query))

    async def create_course(self, owner: UUID, payload: CourseFields) -> dict:
        async with scoped(self.pool, owner) as conn:
            return await one(conn, f"""insert into public.courses (owner_id, title, description)
                values (%s, %s, %s) returning {COURSE_FIELDS}""", (owner, payload.title, payload.description))

    async def course(self, conn: AsyncConnection, course: UUID, *, lock: bool = False,
                     active: bool = False, required: bool = True) -> dict | None:
        clause = " for update" if lock else ""
        result = await one(conn, f"select {COURSE_FIELDS} from public.courses where id = %s{clause}", (course,))
        if required and not result:
            raise AppError(404, "course_not_found", "This course could not be found.")
        if active and result and result["status"] != "active":
            raise AppError(409, "course_deleting", "This course is being deleted. Retry deletion to finish cleanup.")
        return result

    async def get_course(self, owner: UUID, course: UUID) -> dict:
        async with scoped(self.pool, owner) as conn:
            return await self.course(conn, course)

    async def change_course(self, owner: UUID, course: UUID, payload: CourseFields) -> dict:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, active=True)
            return await one(conn, f"""update public.courses set title = %s, description = %s
                where id = %s returning {COURSE_FIELDS}""", (payload.title, payload.description, course))

    async def material_processing(self, conn, course: UUID, material: UUID | None = None) -> list[dict]:
        return await many(conn, f"""select m.*, {PROCESSING_FIELDS} from public.materials m {PROCESSING_JOIN}
            where m.course_id = %s and (%s::uuid is null or m.id = %s)
            order by m.created_at desc, m.id""", (course, material, material))

    async def materials(self, owner: UUID, course: UUID) -> list[dict]:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course)
            return await self.material_processing(conn, course)

    async def material(self, conn: AsyncConnection, course: UUID, material: UUID) -> dict | None:
        return await one(conn, "select * from public.materials where course_id = %s and id = %s", (course, material))

    async def get_material(self, owner: UUID, course: UUID, material: UUID) -> dict:
        async with scoped(self.pool, owner) as conn:
            rows = await self.material_processing(conn, course, material)
            if not rows:
                raise missing_file()
            return rows[0]

    async def rename(self, owner: UUID, course: UUID, material: UUID, name: str) -> dict:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, active=True)
            row = await self.material(conn, course, material)
            if row is None:
                raise missing_file()
            if row["status"] != "uploaded":
                raise AppError(409, "file_busy", "Only available files can be renamed.")
            name, _ = filename(name, row["extension"])
            await self.touch_course(conn, course)
            await conn.execute("update public.materials set display_name = %s where id = %s", (name, material))
            return (await self.material_processing(conn, course, material))[0]

    async def reserve(self, owner: UUID, course: UUID, request_id: UUID, upload: ValidatedFile) -> dict:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, active=True)
            row = await one(conn, """select * from public.materials where course_id = %s and request_id = %s""",
                            (course, request_id))
            if row is not None:
                if (row["content_sha256"], row["extension"], row["size_bytes"]) != (
                    upload.digest, upload.extension, upload.size
                ):
                    raise AppError(409, "idempotency_conflict", "Retry with the same file or start a new upload.")
                return row
            return await one(conn, """insert into public.materials
                (owner_id, course_id, request_id, display_name, extension, media_type, size_bytes, content_sha256)
                values (%s, %s, %s, %s, %s, %s, %s, %s) returning *""",
                             (owner, course, request_id, upload.name, upload.extension, upload.media_type, upload.size, upload.digest))

    async def upload(self, owner: UUID, course: UUID, request_id: UUID, source: BinaryIO, upload: ValidatedFile) -> dict:
        reservation = await self.reserve(owner, course, request_id, upload)
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, active=True)
            row = await self.material(conn, course, reservation["id"])
            if row is None or row["status"] == "deleting":
                raise AppError(409, "file_removed", "This upload was removed. Select the file to start a new upload.")
            if row["status"] == "uploaded":
                return (await self.material_processing(conn, course, row["id"]))[0]
            try:
                await self.storage.write(row["object_key"], source, upload)
                progress = "uploaded"
            except StorageError:
                progress = "failed"
            row = await one(conn, "update public.materials set status = %s where id = %s returning *",
                            (progress, row["id"]))
            if progress == "uploaded":
                await self.touch_course(conn, course)
                row = (await self.material_processing(conn, course, row["id"]))[0]
        if progress == "failed":
            raise AppError(503, "upload_pending", "Storage could not confirm the upload. Retry with the same file or remove the pending entry.")
        return row

    async def download(self, owner: UUID, token: str, course: UUID, material: UUID):
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, active=True)
            row = await self.material(conn, course, material)
            if row is None or row["status"] != "uploaded":
                raise missing_file()
        return await self.storage.signed_download(token, row["object_key"], row["display_name"])

    async def touch_course(self, conn: AsyncConnection, course: UUID) -> None:
        await conn.execute("update public.courses set updated_at = now() where id = %s", (course,))

    async def remove_object(self, conn: AsyncConnection, row: dict) -> None:
        key = row["object_key"]
        try:
            await self.storage.remove(key)
        except StorageError:
            raise AppError(503, "cleanup_pending", "Storage cleanup is pending. Retry deletion to finish.") from None
        await conn.execute("insert into ai_buddy_private.storage_cleanup (object_key) values (%s) on conflict do nothing",
                           (key,))
        await conn.execute("delete from public.materials where id = %s", (row["id"],))

    async def delete_file(self, owner: UUID, course: UUID, material: UUID) -> None:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True)
            row = await self.material(conn, course, material)
            if row is None:
                raise missing_file()
            await conn.execute("update public.materials set status = 'deleting' where id = %s", (material,))
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, required=False)
            row = await self.material(conn, course, material)
            if row is not None:
                await self.remove_object(conn, row)
                await self.touch_course(conn, course)

    async def delete_course(self, owner: UUID, course: UUID) -> None:
        async with scoped(self.pool, owner) as conn:
            await conn.execute("select ai_buddy_private.lock_library_tree(%s)", (owner,))
            await self.course(conn, course, lock=True)
            if await one(conn, """select 1 where exists (select 1 from public.courses where parent_id = %s)
                or exists (select 1 from public.materials where library_folder_id = %s
                           or (course_id = %s and library_folder_id is not null))""", (course, course, course)):
                raise AppError(409, "folder_delete_conflict", "Move this folder to Trash to keep its related material.")
            await conn.execute("update public.courses set status = 'deleting' where id = %s", (course,))
            await conn.execute("update public.materials set status = 'deleting' where course_id = %s", (course,))
        while True:
            async with scoped(self.pool, owner) as conn:
                if not await self.course(conn, course, lock=True, required=False):
                    return
                row = await one(conn, "select * from public.materials where course_id = %s order by id limit 1", (course,))
                if row is None:
                    await conn.execute("delete from public.courses where id = %s", (course,))
                    return
                await self.remove_object(conn, row)
