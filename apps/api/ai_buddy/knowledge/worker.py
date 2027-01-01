"""Run one ingestion process per CPU slot. Clocks and leases belong to PostgreSQL."""
import argparse
import asyncio
import logging
import os
import shutil
import signal
import stat
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from time import perf_counter, time

import httpx
import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from ..config import BUCKET
from ..database import connection_pool, one, scoped
from ..learning.explanations import explanation_loop, explanation_once
from ..supabase import storage_headers
from .chunks import CHUNK_VERSION, make_chunks
from .parser import ProcessingError, WorkerSettings, parse_document
from .providers import DIMENSION, OpenAI, ProviderError, embed_batches, provider_for, vector_literal

log = logging.getLogger(__name__)
SCHEMA = "ai_buddy_private"
HEARTBEAT_SECONDS = 5
EMBEDDING_TIMEOUT = 180


def scratch_directory(configured: Path | None) -> Path:
    root = (configured or Path(gettempdir()) / f"lockin-worker-{os.getuid()}").absolute()
    root.mkdir(mode=0o700, parents=False, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ProcessingError("scratch_directory_unsafe")
    return root


def clean_abandoned_scratch(root: Path) -> None:
    # Lease recovery cannot clean files after the OS kills a worker. Current
    # jobs finish well inside the minimum age, including on shared worker hosts.
    cutoff, removed = time() - 3600, 0
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name.startswith("job-") and entry.is_dir(follow_symlinks=False):
                try:
                    if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                        shutil.rmtree(entry.path)
                        removed += 1
                except FileNotFoundError:
                    continue
            if removed == 32:
                break


class LeaseLost(Exception):
    pass


class Worker:
    def __init__(self, pool, storage: httpx.AsyncClient, provider: httpx.AsyncClient, settings: WorkerSettings):
        self.pool = pool
        self.storage = storage
        self.settings = settings
        self.provider = provider_for(settings, provider)

    async def claim(self) -> dict | None:
        async with self.pool.connection() as conn:
            await conn.execute("set local statement_timeout = '8s'")
            return await one(conn, f"select * from {SCHEMA}.claim_knowledge_job()")

    @asynccontextmanager
    async def scope(self, job):
        async with scoped(self.pool, job["owner_id"]) as conn:
            await conn.execute("set local search_path = pg_catalog, extensions, public")
            await conn.execute("""select set_config('ai_buddy.material_id', %s, true),
                set_config('ai_buddy.lease_token', %s, true), set_config('ai_buddy.generation', %s, true)""",
                tuple(str(job[key]) for key in ("material_id", "lease_token", "generation")))
            yield conn

    async def source(self, job, conn=None, *, lock=False) -> dict:
        if conn is None:
            async with self.scope(job) as scoped_conn:
                return await self.source(job, scoped_conn)
        row = await one(conn, f"select * from {SCHEMA}.knowledge_job_snapshot(%s)", (lock,))
        if not row:
            raise LeaseLost
        return row

    async def phase(self, job, phase: str) -> None:
        async with self.scope(job) as conn:
            await self.source(job, conn)
            changed = await conn.execute(f"""update {SCHEMA}.knowledge_jobs set phase = %s,
                heartbeat_at = clock_timestamp(), lease_until = clock_timestamp() + interval '45 seconds',
                updated_at = clock_timestamp() where material_id = %s""", (phase, job["material_id"]))
            if changed.rowcount != 1:
                raise LeaseLost

    async def heartbeat(self, job, work: asyncio.Task) -> None:
        while not work.done():
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                async with self.scope(job) as conn:
                    await self.source(job, conn)
                    changed = await conn.execute(f"""update {SCHEMA}.knowledge_jobs set heartbeat_at = clock_timestamp(),
                        lease_until = clock_timestamp() + interval '45 seconds'
                        where material_id = %s""", (job["material_id"],))
                    if changed.rowcount != 1:
                        raise LeaseLost
            except (LeaseLost, psycopg.Error, PoolTimeout):
                work.cancel()
                return

    async def download(self, job, path: Path) -> None:
        source = await self.source(job)
        expected_key = "/".join(str(job[key]) for key in ("owner_id", "course_id", "material_id"))
        if source["object_key"] != expected_key or source["extension"] != path.suffix[1:]:
            raise ProcessingError("original_integrity_failed")
        headers = storage_headers(self.settings.worker_storage_key.get_secret_value())
        digest, written = sha256(), 0
        try:
            async with asyncio.timeout(45):
                async with self.storage.stream("GET", f"/storage/v1/object/{BUCKET}/{expected_key}",
                                               headers=headers) as response:
                    if not response.is_success:
                        raise ProcessingError("original_unavailable", transient=True)
                    with path.open("xb") as out:
                        async for data in response.aiter_bytes(128 * 1024):
                            written += len(data)
                            if written > source["size_bytes"]:
                                raise ProcessingError("original_integrity_failed")
                            digest.update(data)
                            out.write(data)
        except (httpx.HTTPError, TimeoutError) as exc:
            raise ProcessingError("original_unavailable", transient=True) from exc
        if written != source["size_bytes"] or digest.hexdigest() != source["content_sha256"]:
            raise ProcessingError("original_integrity_failed")

    def index_blocker(self, source) -> str | None:
        if self.settings.knowledge_parse_only or self.settings.knowledge_provider == "disabled":
            return "local_preview_only"
        if self.settings.knowledge_provider == "openai" and not source["allow_openai"]:
            return "external_consent_required"
        if self.provider is None:
            return "missing_ai_credentials"
        return None

    async def ingest(self, job) -> None:
        original = await self.source(job)
        start = perf_counter()
        root = scratch_directory(self.settings.knowledge_scratch_dir)
        with TemporaryDirectory(prefix="job-", dir=root) as temp:
            path = Path(temp) / f"source.{original['extension']}"
            await self.download(job, path)
            parsed = await parse_document(path, self.settings)
        parse_ms = round((perf_counter() - start) * 1000)
        await self.phase(job, "indexing")
        index_start = perf_counter()
        target, overlap = self.settings.knowledge_chunk_tokens, self.settings.knowledge_chunk_overlap
        try:
            chunks = make_chunks(parsed.searchable, target, overlap)
        except ValueError as exc:
            raise ProcessingError("chunk_limit") from exc
        if not chunks:
            raise ProcessingError("no_extractable_text")

        source = await self.source(job)
        blocker = self.index_blocker(source)
        vectors, retry = None, False
        consent_revision = source["consent_revision"] if isinstance(self.provider, OpenAI) else None
        if not blocker and consent_revision is not None:
            bound = 2 * sum(len(text.encode()) for text in {chunk.text for chunk in chunks})
            async with self.scope(job) as conn:
                result = await one(conn, f"select {SCHEMA}.reserve_embedding_budget(%s) as reserved", (bound,))
            if not result["reserved"]:
                blocker = self.index_blocker(await self.source(job)) or "embedding_daily_limit"
        if not blocker:
            async def before_batch():
                latest = await self.source(job)
                stopped = self.index_blocker(latest) or self.consent_change(latest, consent_revision)
                if stopped:
                    raise ProviderError(stopped)
            try:
                async with asyncio.timeout(EMBEDDING_TIMEOUT):
                    vectors = await embed_batches(self.provider, [chunk.text for chunk in chunks], before_batch)
            except TimeoutError:
                blocker, retry = "embedding_timeout", True
            except ProviderError as exc:
                blocker, retry = exc.code, exc.transient
        await self.publish(job, parsed, chunks, vectors, blocker, parse_ms, index_start,
                           consent_revision=consent_revision, retry=retry)

    @staticmethod
    def consent_change(source, expected_revision: int | None) -> str | None:
        if expected_revision is not None and expected_revision != source["consent_revision"]:
            return "external_consent_changed"
        return None

    async def publish(self, job, parsed, chunks, vectors, blocker, parse_ms, index_started, *,
                      consent_revision=None, retry=False) -> None:
        async with self.scope(job) as conn:
            source = await self.source(job, conn, lock=True)
            consent_blocker = self.consent_change(source, consent_revision)
            if consent_blocker:
                blocker, vectors, retry = consent_blocker, None, False
            elif vectors is not None:
                blocker = self.index_blocker(source)
                if blocker:
                    vectors, retry = None, False
            model = self.provider.index_model if vectors is not None else None
            identity = tuple(job[key] for key in ("owner_id", "course_id", "material_id", "generation"))
            material = job["material_id"]
            # If a re-index suffers a provider outage, keep the prior complete index
            # until a new compatible revision can be published.
            previous = await one(conn, f"""select embedding_model from {SCHEMA}.document_revisions
                where material_id = %s""", (material,))
            if not (previous and previous["embedding_model"] and vectors is None and blocker not in {
                "local_preview_only", "external_consent_required", "external_consent_changed",
            }):
                await conn.execute(f"delete from {SCHEMA}.document_revisions where material_id = %s", (material,))
                chunk_config = {"version": CHUNK_VERSION, "target": self.settings.knowledge_chunk_tokens,
                                "overlap": self.settings.knowledge_chunk_overlap, "token_count": "estimated"}
                await conn.execute(f"""insert into {SCHEMA}.document_revisions
                    (owner_id, course_id, material_id, id, parser_config, chunker_config, embedding_model,
                     embedding_dimension, warnings, markdown, blocks, parse_ms, index_ms)
                    values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (*identity, Jsonb(parsed.config), Jsonb(chunk_config), model, DIMENSION if model else None,
                     parsed.warnings, parsed.markdown, Jsonb([item.model_dump() for item in parsed.blocks]),
                     parse_ms, round((perf_counter() - index_started) * 1000)))
                async with conn.cursor() as cursor:
                    await cursor.executemany(f"""insert into {SCHEMA}.document_chunks
                        (owner_id, course_id, material_id, revision_id, ordinal, locator, content,
                         checksum, token_count, embedding) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)""", [
                        (*identity, index, Jsonb(chunk.locator.model_dump()), chunk.text, chunk.checksum,
                         chunk.tokens, vector_literal(vectors[index]) if vectors is not None else None)
                        for index, chunk in enumerate(chunks)
                    ])
            phase = "partial" if parsed.warnings or blocker else "ready"
            await self.finish_attempt(conn, phase, blocker or (parsed.warnings[0] if parsed.warnings else None), retry)

    async def finish_attempt(self, conn, phase, code, retry=False):
        completed = await one(conn, f"select {SCHEMA}.finish_knowledge_attempt(%s,%s,%s) as completed",
                              (phase, code, retry))
        if not completed["completed"]:
            raise LeaseLost

    async def reject(self, job, error: ProcessingError) -> None:
        async with self.scope(job) as conn:
            await self.source(job, conn)
            await self.finish_attempt(conn, "failed", error.code, error.transient)

    async def work_once(self) -> bool:
        job = await self.claim()
        if not job:
            return False
        work = asyncio.create_task(self.ingest(job))
        ping = asyncio.create_task(self.heartbeat(job, work))
        try:
            await work
        except (LeaseLost, asyncio.CancelledError):
            if asyncio.current_task().cancelling():
                raise
        except (psycopg.Error, PoolTimeout):
            # The durable lease will recover if the database was lost mid-attempt.
            log.warning("knowledge_worker_database_error")
        except Exception as exc:
            error = exc if isinstance(exc, ProcessingError) else ProcessingError("processing_failed", transient=True)
            try:
                await self.reject(job, error)
            except LeaseLost:
                pass
            log.warning("knowledge_worker_attempt_finished: %s", error.code)
        finally:
            ping.cancel()
            await asyncio.gather(ping, return_exceptions=True)
        return True


async def cleanup_once(pool, storage, headers: dict) -> bool:
    async def remove(key: str) -> bool:
        try:
            async with asyncio.timeout(12):
                response = await storage.request("DELETE", f"/storage/v1/object/{BUCKET}",
                                                 headers=headers, json={"prefixes": [key]})
                response.raise_for_status()
                return True
        except (httpx.HTTPError, TimeoutError):
            log.warning("worker_storage_cleanup_retry")
            return False

    async with pool.connection() as conn:
        await conn.execute("set local statement_timeout = '8s'")
        item = await one(conn, f"select * from {SCHEMA}.claim_storage_deletion()")
        if item and item["material_id"]:
            removed = await remove(item["object_key"])
            await conn.execute(f"select {SCHEMA}.finish_storage_deletion(%s, %s)", (item["material_id"], removed))
    async with pool.connection() as conn:
        await conn.execute("set local statement_timeout = '8s'")
        item_due = await one(conn, f"select {SCHEMA}.claim_storage_recheck() as object_key")
        if key := item_due["object_key"]:
            removed = await remove(key)
            await conn.execute(f"select {SCHEMA}.finish_storage_recheck(%s, %s)", (key, removed))
    return item is not None or key is not None


async def cleanup_loop(pool, storage, settings: WorkerSettings) -> None:
    headers = storage_headers(settings.worker_storage_key.get_secret_value())
    while True:
        try:
            worked = await cleanup_once(pool, storage, headers)
        except (psycopg.Error, PoolTimeout):
            log.warning("worker_storage_cleanup_database_unavailable")
            worked = False
        await asyncio.sleep(0.25 if worked else 5)


async def readiness(pool, settings: WorkerSettings) -> None:
    async with pool.connection() as conn:
        await conn.execute("set local statement_timeout = '5s'")
        row = await one(conn, """select not pg_is_in_recovery() and coalesce(
            has_function_privilege(current_user,
                to_regprocedure('ai_buddy_private.knowledge_job_snapshot(boolean)'), 'execute'),
            false) and coalesce(has_function_privilege(current_user,
                to_regprocedure('ai_buddy_private.claim_storage_deletion()'), 'execute'), false)
                and coalesce(has_function_privilege(current_user,
                to_regprocedure('ai_buddy_private.claim_explanation(text,text)'), 'execute'), false) as ready""")
    scratch_directory(settings.knowledge_scratch_dir)
    if not row["ready"] or not all(path.is_file() for path in
                                    (settings.knowledge_parser_python, settings.knowledge_parser_script)):
        raise SystemExit("Worker requires the latest database migration, worker grants and CPU parser runtime.")
    if settings.knowledge_model_cache and not settings.knowledge_model_cache.is_dir():
        raise SystemExit("Configured Docling model cache does not exist.")
    print("LockIn worker ready.")


async def serve(args) -> None:
    settings = WorkerSettings()
    pool = connection_pool(settings.worker_database_url.get_secret_value(), 3)
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        async with pool:
            if args.check:
                await readiness(pool, settings)
                return
            if args.backfill is not None:
                async with pool.connection() as conn:
                    row = await one(conn, f"select {SCHEMA}.backfill_knowledge_jobs(%s) as queued", (args.backfill,))
                    print(f"Queued {row['queued']} previously uploaded materials.")
                return
            clean_abandoned_scratch(scratch_directory(settings.knowledge_scratch_dir))
            async with httpx.AsyncClient(base_url=settings.supabase_url, trust_env=False, timeout=18) as storage:
                async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(15, connect=4)) as provider:
                    worker = Worker(pool, storage, provider, settings)
                    if args.once:
                        await cleanup_once(pool, storage, storage_headers(settings.worker_storage_key.get_secret_value()))
                        await explanation_once(pool, worker.provider, settings)
                        await worker.work_once()
                        return
                    cleanup = asyncio.create_task(cleanup_loop(pool, storage, settings))
                    explanations = asyncio.create_task(explanation_loop(pool, worker.provider, settings))
                    try:
                        while True:
                            try:
                                worked = await worker.work_once()
                            except (psycopg.Error, PoolTimeout):
                                log.warning("knowledge_worker_database_unavailable")
                                worked = False
                            if not worked:
                                await asyncio.sleep(2)
                    finally:
                        cleanup.cancel()
                        explanations.cancel()
                        await asyncio.gather(cleanup, explanations, return_exceptions=True)
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group()
    option.add_argument("--check", action="store_true", help="Check worker configuration and database access.")
    option.add_argument("--once", action="store_true", help="Claim and process at most one eligible job.")
    option.add_argument("--backfill", type=int, choices=range(1, 501), metavar="1-500",
                        help="Queue a bounded batch of verified uploads with no prior job.")
    logging.basicConfig(level=logging.WARNING)
    try:
        asyncio.run(serve(parser.parse_args()))
    except asyncio.CancelledError:
        pass


if __name__ == "__main__":
    main()
