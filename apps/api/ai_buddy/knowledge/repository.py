from uuid import UUID

from ..database import many, one, scoped
from ..errors import AppError
from ..library import Library
from .contracts import ProviderSettings
from .retrieval import FIELDS, SCHEMA, SNIPPET, SOURCE_ROWS, search

NOT_FOUND = AppError(404, "source_not_found", "This source is unavailable.")


class Knowledge:
    def __init__(self, pool, library: Library, credentials):
        self.pool = pool
        self.library = library
        self.credentials = credentials

    async def configuration(self, owner: UUID, course: UUID) -> ProviderSettings:
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            try:
                provider, model = await self.credentials.selection(conn)
            except AppError:
                return ProviderSettings(provider="disabled", allow_openai=False, can_embed=False, can_tutor=False)
        return ProviderSettings(provider=provider, allow_openai=False, can_embed=False, can_tutor=True, model=model)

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
                where r.course_id = %s and r.material_id = %s and m.status = 'uploaded' and c.status = 'active'
                  and coalesce(m.library_folder_id, m.course_id) in (select ai_buddy_private.visible_library_folders())""",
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
            and id = any(%s::uuid[]) and status = 'uploaded'
            and coalesce(library_folder_id, course_id) in (select ai_buddy_private.visible_library_folders())""", (course, distinct))
        if len(rows) != len(distinct):
            raise AppError(404, "source_not_found", "One or more selected sources are unavailable.")
        return distinct
