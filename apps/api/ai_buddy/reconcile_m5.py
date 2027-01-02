"""One-time reconciliation. Run read-only first and pass explicit apply flags."""
import argparse
import asyncio
import os
from uuid import UUID

import httpx
import psycopg
from psycopg.rows import dict_row

from .config import Settings
from .database import pool_for
from .errors import AppError, StorageError
from .library import Library
from .supabase import Supabase


def valid_address(key):
    try:
        fields = key.split("/")
        return len(fields) == 3 and all(str(UUID(value)) == value for value in fields)
    except ValueError:
        return False


async def run(args):
    settings = Settings()
    admin_url = os.environ.get("LOCKIN_RECONCILE_DATABASE_URL")
    if not admin_url:
        raise SystemExit("Set the operator PostgreSQL URL in LOCKIN_RECONCILE_DATABASE_URL.")
    pool = pool_for(settings)
    await pool.open()
    failures = 0
    try:
        async with httpx.AsyncClient(base_url=settings.supabase_url, timeout=12, trust_env=False) as transport:
            storage = Supabase(settings, transport)
            library = Library(pool, storage)
            async with await psycopg.AsyncConnection.connect(admin_url, row_factory=dict_row) as admin:
                rows = await (await admin.execute("""select status, count(*) from public.materials
                    where status <> 'uploaded' group by status""")).fetchall()
                print("Interrupted or deleting material counts:", rows)
                jobs = await (await admin.execute("""select phase, count(*) from ai_buddy_private.knowledge_jobs
                    group by phase""")).fetchall()
                print("Retained processing job counts:", jobs)
                cleanup = await (await admin.execute("""select count(*) total,
                    count(*) filter (where recheck_after <= now()) due from ai_buddy_private.storage_cleanup""")).fetchone()
                print("Legacy Storage rechecks:", cleanup)
                trash = await (await admin.execute("select count(*) as folders from public.courses where trashed_at is not null")).fetchone()
                print("Legacy Trash counts:", trash)
                if not args.apply:
                    return
                await admin.commit()
                pending = await (await admin.execute("""select owner_id, course_id, id from public.materials
                    where status = 'deleting' and removal_root is null order by id limit %s""", (args.limit,))).fetchall()
                for item in pending:
                    try:
                        key = await library.delete_file(item["owner_id"], item["course_id"], item["id"])
                        if key:
                            await library.clean_discarded_upload(key)
                    except AppError:
                        failures += 1
                with_trash = args.purge_legacy_trash
                roots = await (await admin.execute("""select owner_id,id from public.courses
                    where id = removal_root or (status = 'deleting' and not library_removed)
                       or (%s and trashed_at is not null and not library_removed)
                    order by created_at,id limit %s""", (with_trash, args.limit))).fetchall()
                for folder in roots:
                    try:
                        await library.delete_course(folder["owner_id"], folder["id"], legacy=with_trash)
                    except AppError:
                        failures += 1
                await admin.commit()
                keys = await (await admin.execute("""select object_key from ai_buddy_private.storage_cleanup
                    where recheck_after <= now() order by recheck_after,object_key limit %s""", (args.limit,))).fetchall()
                await admin.commit()
                for entry in keys:
                    key = entry["object_key"]
                    async with admin.transaction():
                        claim = await (await admin.execute("""select object_key from ai_buddy_private.storage_cleanup s
                            where s.object_key = %s and s.recheck_after <= now()
                              and not exists (select 1 from public.materials m where m.object_key = s.object_key)
                            for update skip locked""", (key,))).fetchone()
                        if not claim or not valid_address(key):
                            continue
                        try:
                            await storage.remove(key)
                        except StorageError:
                            failures += 1
                            continue
                        await admin.execute("delete from ai_buddy_private.storage_cleanup where object_key = %s", (key,))
    finally:
        await pool.close()
    print(f"One pass finished. Failed actions: {failures}. Run read-only inventory to review remaining rows.")
    if failures:
        raise SystemExit(1)


def main():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--apply", action="store_true", help="Resume committed deletions and remove eligible late objects")
    command.add_argument("--purge-legacy-trash", action="store_true", help="Also permanently remove legacy Trash folders")
    command.add_argument("--limit", type=int, choices=range(1, 101), default=25, metavar="1-100")
    args = command.parse_args()
    if args.purge_legacy_trash and not args.apply:
        command.error("--purge-legacy-trash requires --apply")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
