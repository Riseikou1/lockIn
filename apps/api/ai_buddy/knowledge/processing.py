import asyncio
import hashlib
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..ai import Image
from ..config import BUCKET
from ..database import many, one, scoped
from ..errors import AppError, StorageError
from ..library import LIVE_MATERIAL as LIVE, missing_file
from .chunks import MAX_CHUNKS, make_chunks
from .contracts import Block
from .status import PROCESSING_FIELDS, PROCESSING_JOIN, SCHEMA

JOBS = f"{SCHEMA}.knowledge_jobs"
REVISIONS = f"{SCHEMA}.document_revisions"
UNITS = f"{SCHEMA}.extraction_units"


class ProcessingService:
    def __init__(self, library):
        self.library = library
        self.pool = library.pool
        self.storage = library.storage
        self.slots = asyncio.Semaphore(2)

    @asynccontextmanager
    async def original(self, row):
        with TemporaryDirectory(prefix="lockin-extract-") as scratch:
            path = Path(scratch) / "source"
            digest = hashlib.sha256()
            count = 0
            try:
                async with asyncio.timeout(18):
                    async with self.storage.client.stream("GET", f"/storage/v1/object/{BUCKET}/{row['object_key']}",
                                                          headers=self.storage.write_headers) as response:
                        if not response.is_success:
                            raise StorageError
                        with path.open("wb") as target:
                            async for data in response.aiter_bytes(128 * 1024):
                                count += len(data)
                                if count > row["size_bytes"]:
                                    raise StorageError
                                digest.update(data)
                                target.write(data)
            except TimeoutError:
                raise StorageError from None
            if count != row["size_bytes"] or digest.hexdigest() != row["content_sha256"]:
                raise StorageError
            yield path

    @asynccontextmanager
    async def slot(self):
        if self.slots.locked():
            raise AppError(429, "extraction_busy", "Document processing is busy. Try again shortly.")
        async with self.slots:
            yield

    async def run(self, row, start, mode="text"):
        async with self.slot(), self.original(row) as path:
            output = path.with_name("result")
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "ai_buddy.knowledge.extract", mode, str(path), row["extension"],
                str(start), str(output), cwd=Path(__file__).resolve().parents[2],
                env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(9):
                    status = await process.wait()
            except TimeoutError:
                return None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            if status or not output.is_file():
                return None
            return output.read_bytes()

    async def visual(self, row, ordinal):
        data = await self.run(row, ordinal, "image")
        if not data:
            raise AppError(422, "image_unavailable", "The selected page or image could not be rendered.")
        return Image("image/jpeg", data)

    async def step(self, owner, course, material, cancel=False):
        claim = uuid4()
        async with scoped(self.pool, owner) as conn:
            row = await one(conn, f"""select m.* from public.materials m
                where m.id = %s and m.course_id = %s and {LIVE} for update""", (material, course))
            if not row:
                raise missing_file()
            status = await self.status(conn, material)
            if cancel:
                await conn.execute(f"""update {JOBS} set phase = 'canceled', lease_token = null,
                    lease_until = null where material_id = %s and phase in ('queued','parsing','indexing')""", (material,))
                return await self.status(conn, material)
            if status["has_preview"]:
                return status
            job = await one(conn, f"""insert into {JOBS} (owner_id, course_id, material_id,
                phase, processing_version, lease_token, lease_until)
                values (%s,%s,%s,'parsing','lightweight-1',%s,now() + interval '35 seconds')
                on conflict (material_id) do update set phase = 'parsing', error_code = null,
                processing_version = 'lightweight-1', lease_token = excluded.lease_token, lease_until = excluded.lease_until
                where knowledge_jobs.lease_until is null or knowledge_jobs.lease_until <= now()
                returning material_id""", (owner, course, material, claim))
            if not job:
                raise AppError(409, "extraction_in_progress", "This file is being processed. Try again shortly.")
            progress = await one(conn, f"select coalesce(max(ordinal), 0) as done from {UNITS} where material_id = %s", (material,))
        try:
            data = await self.run(row, progress["done"] + 1)
            batch = json.loads(data) if data else {"error": "extraction_limit"}
        except (AppError, StorageError):
            await self.release(owner, material, claim)
            raise
        async with scoped(self.pool, owner) as conn:
            live = await one(conn, f"""select m.id from public.materials m where m.id = %s and {LIVE} for update""", (material,))
            job = await one(conn, f"select material_id from {JOBS} where material_id = %s and lease_token = %s for update",
                            (material, claim))
            if not live or not job:
                raise AppError(409, "sources_changed", "The document changed while processing.")
            if batch.get("error"):
                await conn.execute(f"""update {JOBS} set phase = 'failed', error_code = %s, lease_token = null,
                    lease_until = null, updated_at = now() where material_id = %s""", (batch["error"], material))
                return await self.status(conn, material)
            for unit in batch["units"]:
                await conn.execute(f"""insert into {UNITS} values (%s,%s,%s,%s,%s,%s) on conflict do nothing""",
                                   (owner, course, material, unit["ordinal"], Jsonb(unit["blocks"]), unit["warnings"]))
            total = batch["total"]
            phase = "queued"
            if progress["done"] + len(batch["units"]) == total:
                phase = await self.publish(conn, owner, course, material, total, row["extension"])
            await conn.execute(f"""update {JOBS} set phase = %s, total_units = %s, lease_token = null,
                lease_until = null, updated_at = now() where material_id = %s""", (phase, total, material))
            return await self.status(conn, material)

    async def release(self, owner, material, claim):
        async with scoped(self.pool, owner) as conn:
            await conn.execute(f"""update {JOBS} set phase = 'queued', lease_token = null, lease_until = null
                where material_id = %s and lease_token = %s""", (material, claim))

    async def status(self, conn, material):
        row = await one(conn, f"""select {PROCESSING_FIELDS} from public.materials m {PROCESSING_JOIN}
            where m.id = %s""", (material,))
        return row["processing"]

    async def publish(self, conn, owner, course, material, total, extension):
        data = await many(conn, f"select blocks, warnings from {UNITS} where material_id = %s order by ordinal", (material,))
        raw = [block for unit in data for block in unit["blocks"]]
        warnings = list(dict.fromkeys(issue for unit in data for issue in unit["warnings"]))
        blocks = [Block.model_validate(item) for item in raw]
        chunks = []
        for block in blocks:
            chunks.extend(make_chunks([block]))
            if len(chunks) > MAX_CHUNKS:
                chunks = chunks[:MAX_CHUNKS]
                warnings.append("lexical_limit")
                break
        revision = uuid4()
        config = {"parser": "lightweight-1", "page_count": total if extension == "pdf" else None,
                  "slide_count": total if extension == "pptx" else None, "total_units": total}
        await conn.execute(f"""insert into {REVISIONS}
            (id,owner_id,course_id,material_id,parser_config,chunker_config,warnings,markdown,blocks,parse_ms,index_ms)
            values (%s,%s,%s,%s,%s,'{{}}',%s,%s,%s,0,0)""",
            (revision, owner, course, material, Jsonb(config), warnings, "\n\n".join(b.text for b in blocks), Jsonb(raw)))
        rows = [{"ordinal": index, "locator": chunk.locator.model_dump(mode="json"), "content": chunk.text,
                 "checksum": chunk.checksum, "token_count": max(1, chunk.tokens)} for index, chunk in enumerate(chunks)]
        await conn.execute(f"""insert into {SCHEMA}.document_chunks
            (owner_id,course_id,material_id,revision_id,ordinal,locator,content,checksum,token_count)
            select %s,%s,%s,%s,x.* from jsonb_to_recordset(%s) as
              x(ordinal int,locator jsonb,content text,checksum text,token_count int)""",
            (owner, course, material, revision, Jsonb(rows)))
        await conn.execute(f"delete from {UNITS} where material_id = %s", (material,))
        return "partial" if warnings or not chunks else "ready"
