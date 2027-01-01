import json
from uuid import UUID

from ..database import many
from .chunks import bounded_text
from .providers import terms

SCHEMA = "ai_buddy_private"
SOURCE_ROWS = f"""
    from {SCHEMA}.document_chunks d
    join {SCHEMA}.document_revisions r on (r.owner_id, r.course_id, r.material_id, r.id) =
      (d.owner_id, d.course_id, d.material_id, d.revision_id)
    join public.materials m on (m.owner_id, m.course_id, m.id) = (d.owner_id, d.course_id, d.material_id)
    join public.courses c on (c.owner_id, c.id) = (d.owner_id, d.course_id)
    where d.course_id = %s and m.status = 'uploaded' and c.status = 'active'
      and coalesce(m.library_folder_id, m.course_id) in (select ai_buddy_private.visible_library_folders())
"""
FIELDS = """d.id as chunk_id, d.material_id, d.revision_id, m.original_name as filename, d.locator, d.content"""
SNIPPET = "left(d.content, 640) as excerpt"


async def search(conn, course: UUID, query: str, source_ids: list[UUID] | None, limit: int) -> list[dict]:
    keywords = [bounded_text(term, 96) for term in terms(query)[:16]]
    return await many(conn, f"""select {FIELDS}, {SNIPPET}, (
      select count(*) from unnest(%s::text[]) word where strpos(lower(d.content), word) > 0
    ) + case when %s <> '' and strpos(lower(d.content), lower(%s)) > 0 then 2 else 0 end as score
    {SOURCE_ROWS} and (%s::uuid[] is null or d.material_id = any(%s::uuid[]))
    and (%s = '' or strpos(lower(d.content), lower(%s)) > 0 or exists (
      select 1 from unnest(%s::text[]) word where strpos(lower(d.content), word) > 0
    ))
    order by score desc, d.ordinal, d.material_id limit %s""",
    (keywords, query, query, course, source_ids, source_ids, query, query, keywords, limit))


def context(question: str, mode: str, history: list[str], rows: list[dict], budget: int) -> tuple[dict, dict]:
    current = bounded_text(question, 4096)
    data = {"question": current, "mode": mode, "previous_questions": [], "sources": []}
    # Context budget covers the serialized envelope. The question itself has a
    # separate bound and can use the full minimum envelope if needed.
    def size() -> int:
        return len(json.dumps(data, ensure_ascii=False).encode())
    if size() > budget - 800:
        data["question"] = bounded_text(current, max(256, (budget - 800) // 2))
    for prior in history[-3:]:
        data["previous_questions"].append(bounded_text(prior, 480))
        if size() > budget - min(1400, budget // 2):
            data["previous_questions"].pop()
    eligible = {}
    for row in rows:
        info = {"id": str(row["chunk_id"]), "text": ""}
        data["sources"].append(info)
        available = budget - size()
        if available < 192:
            data["sources"].pop()
            break
        text = bounded_text(row["content"], min(4100, available))
        info["text"] = text
        while size() > budget:
            text = bounded_text(text, max(0, len(text.encode()) - (size() - budget)))
            info["text"] = text
        eligible[info["id"]] = {**row, "offered": text}
    return data, eligible
