import asyncio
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
VISIBLE = "select ai_buddy_private.visible_library_folders()"
LIVE_MATERIAL = f"m.status = 'uploaded' and coalesce(m.library_folder_id, m.course_id) in ({VISIBLE})"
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
                where not library_removed and trashed_at is null
                and (%s = '' or strpos(lower(title || ' ' || description), lower(%s)) > 0)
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
            where m.course_id = %s and m.status <> 'deleting'
              and coalesce(m.library_folder_id, m.course_id) in ({VISIBLE})
              and (%s::uuid is null or m.id = %s)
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
            row = await one(conn, f"""select m.* from public.materials m where m.id = %s and m.course_id = %s
                and m.status <> 'deleting' and coalesce(m.library_folder_id, m.course_id) in ({VISIBLE})
                for update""", (material, course))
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
            if not await one(conn, f"select 1 where %s in ({VISIBLE})", (course,)):
                raise AppError(404, "folder_not_found", "This folder is no longer available for uploads.")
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
        await self.storage.ensure_upload_ready()
        reservation = await self.reserve(owner, course, request_id, upload)
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, active=True)
            if not await one(conn, f"select 1 where %s in ({VISIBLE})", (course,)):
                raise AppError(409, "file_removed", "This upload was removed.")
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
            raise AppError(503, "upload_pending", "The upload couldn't finish. Try again or remove it.")
        return row

    async def discard_upload(self, owner: UUID, course: UUID, upload_id: UUID) -> str | None:
        """Remove a failed reservation without making the user wait for Storage."""
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, required=False)
            row = await one(conn, """select * from public.materials
                where course_id = %s and request_id = %s for update""", (course, upload_id))
            if row is None:
                return None
            if row["status"] not in {"failed", "uploading"}:
                raise AppError(409, "upload_completed", "This upload has completed. Refresh the library to view it.")
            await self.discard_material(conn, row)
            return row["object_key"]

    async def discard_material(self, conn: AsyncConnection, row: dict) -> None:
        # Keep a durable late-write recheck even if Storage or the API restarts.
        await conn.execute("""insert into ai_buddy_private.storage_cleanup (object_key) values (%s)
            on conflict (object_key) do update set recheck_after = excluded.recheck_after""", (row["object_key"],))
        await conn.execute("delete from public.materials where id = %s", (row["id"],))
        await self.touch_course(conn, row["course_id"])

    async def clean_discarded_upload(self, key: str) -> None:
        try:
            async with asyncio.timeout(8):
                await self.storage.remove(key)
        except (StorageError, TimeoutError):
            pass  # The durable recheck will retry; the failed upload stays removed.

    async def recheck_storage(self, limit: int = 10) -> None:
        # Addresses are generated from immutable owner/course/material UUIDs.
        async with self.pool.connection() as conn:
            keys = await many(conn, """select object_key from ai_buddy_private.storage_cleanup
                where recheck_after <= now() order by recheck_after, object_key limit %s""", (limit,))
        for entry in keys:
            key = entry["object_key"]
            try:
                owner, course, material = (UUID(value) for value in key.split('/'))
                if key != f"{owner}/{course}/{material}":
                    continue
            except (ValueError, AttributeError):
                continue
            async with scoped(self.pool, owner) as conn:
                claim = await one(conn, """select object_key from ai_buddy_private.storage_cleanup
                    where object_key = %s and recheck_after <= now() for update skip locked""", (key,))
                if claim is None:
                    continue
                if await one(conn, "select 1 from public.materials where object_key = %s", (key,)):
                    await conn.execute("""update ai_buddy_private.storage_cleanup
                        set recheck_after = now() + interval '24 hours' where object_key = %s""", (key,))
                    continue
                try:
                    async with asyncio.timeout(8):
                        await self.storage.remove(key)
                except (StorageError, TimeoutError):
                    await conn.execute("""update ai_buddy_private.storage_cleanup
                        set recheck_after = now() + interval '1 minute' where object_key = %s""", (key,))
                else:
                    await conn.execute("delete from ai_buddy_private.storage_cleanup where object_key = %s", (key,))

    async def downloadable(self, owner: UUID, course: UUID, material: UUID):
        async with scoped(self.pool, owner) as conn:
            row = await one(conn, f"""select m.* from public.materials m
                where m.id = %s and m.course_id = %s and {LIVE_MATERIAL}""", (material, course))
            if not row:
                raise missing_file()
            return row

    async def download(self, owner: UUID, token: str, course: UUID, material: UUID):
        row = await self.downloadable(owner, course, material)
        return await self.storage.signed_download(token, row["object_key"], row["display_name"])

    async def touch_course(self, conn: AsyncConnection, course: UUID) -> None:
        await conn.execute("update public.courses set updated_at = now() where id = %s", (course,))

    async def remove_object(self, conn: AsyncConnection, row: dict) -> None:
        key = row["object_key"]
        try:
            async with asyncio.timeout(8):
                await self.storage.remove(key)
        except (StorageError, TimeoutError):
            raise AppError(503, "cleanup_pending", "Storage cleanup is pending. Retry permanent deletion.") from None
        await conn.execute("delete from public.materials where id = %s", (row["id"],))

    async def delete_file(self, owner: UUID, course: UUID, material: UUID) -> str | None:
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, required=False)
            row = await one(conn, """select * from public.materials
                where id = %s and course_id = %s for update""", (material, course))
            if row is None:
                return None
            if row["status"] in {"failed", "uploading", "deleting"}:
                # Covers old clients and already-confirmed deletions left by
                # earlier releases, even when Storage credentials are broken.
                await self.discard_material(conn, row)
                return row["object_key"]
            await conn.execute("""update public.materials set status = 'deleting'
                where id = %s and course_id = %s and status <> 'deleting'""", (material, course))
        async with scoped(self.pool, owner) as conn:
            await self.course(conn, course, lock=True, required=False)
            row = await one(conn, """select * from public.materials
                where id = %s and course_id = %s and status = 'deleting' for update""", (material, course))
            if row is not None:
                await self.remove_object(conn, row)
                await self.touch_course(conn, course)

    async def folder_manifest(self, owner, folder):
        async with scoped(self.pool, owner) as conn:
            files = await many(conn, f"""with recursive tree(id) as (
                select id from public.courses where id = %s and id in ({VISIBLE})
                union all select c.id from public.courses c join tree t on c.parent_id = t.id
            ) select m.id, m.display_name from public.materials m
                where coalesce(m.library_folder_id,m.course_id) in (select id from tree)
                   or m.removal_root = %s order by m.display_name,m.id limit 501""", (folder, folder))
            if len(files) > 500:
                raise AppError(422, "folder_delete_limit", "Remove smaller subfolders or files first. A folder deletion can confirm up to 500 files.")
            return files

    async def delete_course(self, owner: UUID, course: UUID, *, legacy=False,
                            expected: list[UUID] | None = None) -> bool:
        async with scoped(self.pool, owner) as conn:
            await conn.execute("select ai_buddy_private.lock_library_tree(%s)", (owner,))
            root = await one(conn, "select * from public.courses where id = %s for update", (course,))
            if not root or root["library_removed"] and root["removal_root"] is None:
                return True
            if root["trashed_at"] and not legacy and root["removal_root"] is None:
                raise AppError(404, "folder_not_found", "This folder could not be found.")
            if root["removal_root"] and root["removal_root"] != course:
                raise AppError(409, "cleanup_pending", "Resume deletion from the parent folder.")
            if not root["removal_root"]:
                subtree = await many(conn, """with recursive tree(id) as (
                    select %s::uuid union all select c.id from public.courses c join tree t on c.parent_id = t.id
                ) select c.id from public.courses c where c.id in (select id from tree)
                  and not c.library_removed order by c.id for update""", (course,))
                ids = [item["id"] for item in subtree]
                if expected is not None:
                    actual = await many(conn, """select id from public.materials
                        where coalesce(library_folder_id,course_id) = any(%s::uuid[])""", (ids,))
                    if set(expected) != {item["id"] for item in actual}:
                        raise AppError(409, "folder_contents_changed", "Folder contents changed. Review them before confirming again.")
                await conn.execute("""update public.courses set library_removed = true, removal_root = %s
                    where id = any(%s::uuid[])""", (course, ids))
                await conn.execute("""update public.materials set status = 'deleting', removal_root = %s
                    where coalesce(library_folder_id, course_id) = any(%s::uuid[])""", (course, ids))
        for _ in range(3):
            async with scoped(self.pool, owner) as conn:
                await conn.execute("select ai_buddy_private.lock_library_tree(%s)", (owner,))
                row = await one(conn, """select * from public.materials where removal_root = %s
                    order by id limit 1 for update""", (course,))
                if row is None:
                    removed = await many(conn, """update public.courses
                        set removal_root = null, trashed_at = null, status = 'active', parent_id = null
                        where removal_root = %s returning id""", (course,))
                    await conn.execute("""delete from public.courses c where c.id = any(%s::uuid[])
                        and not exists (select 1 from public.courses child where child.parent_id = c.id)
                        and not exists (select 1 from public.materials m where c.id in (m.course_id, m.library_folder_id))
                        and not exists (select 1 from ai_buddy_private.learning_notes n where n.course_id = c.id)
                        and not exists (select 1 from ai_buddy_private.learning_topics t where t.course_id = c.id)
                        and not exists (select 1 from ai_buddy_private.learning_jobs j where j.course_id = c.id)
                        and not exists (select 1 from ai_buddy_private.learning_quizzes q where q.course_id = c.id)
                        and not exists (select 1 from ai_buddy_private.learning_decks d where d.course_id = c.id)
                        and not exists (select 1 from ai_buddy_private.tutor_conversations t where t.course_id = c.id)
                    """, ([item["id"] for item in removed],))
                    return True
                await self.remove_object(conn, row)
        return False
