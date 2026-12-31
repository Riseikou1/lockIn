from uuid import UUID

from ..database import many, one, scoped
from ..errors import AppError
from ..library import Library, missing_file
from .contracts import ProviderSettings
from .status import PROCESSING_FIELDS, PROCESSING_JOIN, Processing
from .providers import OpenAI
from .retrieval import FIELDS, SCHEMA, SNIPPET, SOURCE_ROWS, search

NOT_FOUND = AppError(404, "source_not_found", "This source is unavailable.")


class Knowledge:
    def __init__(self, pool, library: Library, settings, provider):
        self.pool = pool
        self.library = library
        self.settings = settings
        self.provider = provider

    async def allow_external(self, conn, course: UUID) -> bool:
        row = await one(conn, f"select allow_openai from {SCHEMA}.knowledge_preferences where course_id = %s", (course,))
        return bool(row and row["allow_openai"])

    async def configuration(self, owner: UUID, course: UUID, consent: bool | None = None) -> ProviderSettings:
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True, lock=consent is not None)
            if consent is not None:
                await conn.execute(f"""insert into {SCHEMA}.knowledge_preferences (owner_id, course_id, allow_openai)
                    values (%s,%s,%s) on conflict (owner_id, course_id) do update
                    set allow_openai = excluded.allow_openai""", (owner, course, consent))
                if not consent and self.settings.knowledge_provider == "openai":
                    await conn.execute(f"""update {SCHEMA}.tutor_turns set status = 'canceled',
                        error_code = 'external_consent_required', finished_at = now()
                        where course_id = %s and status = 'pending'""", (course,))
            allow = await self.allow_external(conn, course)
        available = bool(self.provider and (not isinstance(self.provider, OpenAI) or allow))
        return ProviderSettings(provider=self.settings.knowledge_provider, allow_openai=allow,
                                embedding_model=self.provider.index_model if available else None,
                                can_embed=available and not self.settings.knowledge_parse_only, can_tutor=available)

    async def process(self, owner: UUID, course: UUID, material: UUID, cancel: bool) -> Processing:
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, lock=True, active=True)
            row = await self.library.material(conn, course, material)
            if not row or row["status"] != "uploaded":
                raise missing_file()
            if cancel:
                await conn.execute(f"""update {SCHEMA}.knowledge_jobs set phase = 'canceled', lease_token = null,
                    lease_until = null, error_code = null, finished_at = now(), updated_at = now()
                    where material_id = %s and phase in ('queued','parsing','indexing')""", (material,))
            else:
                await conn.execute(f"""insert into {SCHEMA}.knowledge_jobs (owner_id, course_id, material_id)
                    values (%s,%s,%s) on conflict (material_id) do update set generation = gen_random_uuid(),
                    phase = 'queued', attempts = 0, processing_version = '1', available_at = now(), error_code = null,
                    started_at = null, finished_at = null, heartbeat_at = null, lease_token = null,
                    lease_until = null, updated_at = now()
                    where knowledge_jobs.phase not in ('queued','parsing','indexing')""", (owner, course, material))
            status = await one(conn, f"""select {PROCESSING_FIELDS} from public.materials m {PROCESSING_JOIN}
                where m.id = %s""", (material,))
        return Processing.model_validate(status["processing"])

    async def preview(self, owner: UUID, course: UUID, material: UUID, offset: int) -> dict:
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            result = await one(conn, f"""select r.id as revision_id, r.material_id, m.original_name as filename,
                r.warnings, jsonb_array_length(r.blocks) as total,
                (select jsonb_agg(b.value order by b.ordinality) from (
                    select * from jsonb_array_elements(r.blocks) with ordinality offset %s limit 24
                ) b) as blocks
                from {SCHEMA}.document_revisions r join public.materials m
                  on (m.owner_id, m.course_id, m.id) = (r.owner_id, r.course_id, r.material_id)
                join public.courses c on (c.owner_id, c.id) = (r.owner_id, r.course_id)
                where r.course_id = %s and r.material_id = %s and m.status = 'uploaded' and c.status = 'active'""",
                (offset, course, material))
        if not result:
            raise NOT_FOUND
        result["blocks"] = result["blocks"] or []
        result["next_offset"] = offset + 24 if offset + 24 < result["total"] else None
        return result

    async def search_sources(self, owner: UUID, course: UUID, query: str, material: UUID | None, limit: int):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            return await search(conn, course, query, [material] if material else None, limit)

    async def evidence(self, owner: UUID, course: UUID, chunk: UUID):
        async with scoped(self.pool, owner) as conn:
            row = await one(conn, f"select {FIELDS}, {SNIPPET} {SOURCE_ROWS} and d.id = %s", (course, chunk))
        if not row:
            raise NOT_FOUND
        return row

    async def selected(self, conn, course: UUID, sources: list[UUID] | None) -> list[UUID] | None:
        if sources is None:
            return None
        distinct = list(dict.fromkeys(sources))
        rows = await many(conn, """select id from public.materials where course_id = %s
            and id = any(%s::uuid[]) and status = 'uploaded'""", (course, distinct))
        if len(rows) != len(distinct):
            raise AppError(404, "source_not_found", "One or more selected sources are unavailable.")
        return distinct
