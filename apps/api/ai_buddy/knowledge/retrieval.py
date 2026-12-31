import json
from collections import Counter
from uuid import UUID

from ..database import many
from .chunks import bounded_text
from .providers import terms, vector_literal

SCHEMA = "ai_buddy_private"
SOURCE_ROWS = f"""
    from {SCHEMA}.document_chunks d
    join {SCHEMA}.document_revisions r on (r.owner_id, r.course_id, r.material_id, r.id) =
      (d.owner_id, d.course_id, d.material_id, d.revision_id)
    join public.materials m on (m.owner_id, m.course_id, m.id) = (d.owner_id, d.course_id, d.material_id)
    join public.courses c on (c.owner_id, c.id) = (d.owner_id, d.course_id)
    where d.course_id = %s and m.status = 'uploaded' and c.status = 'active'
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


async def hybrid(conn, course: UUID, question: str, sources: list[UUID] | None, model: str,
                 vector: list[float], limit: int) -> list[dict]:
    await conn.execute("set local search_path = pg_catalog, extensions, public")
    keywords = [bounded_text(term, 96) for term in terms(question)[:18]]
    scope = f"""{SOURCE_ROWS} and (%s::uuid[] is null or d.material_id = any(%s::uuid[]))
        and r.embedding_model = %s and r.embedding_dimension = 1536 and d.embedding is not null"""
    scope_args = (course, sources, sources, model)
    candidates = min(48, limit * 4)
    semantic = await many(conn, f"""select {FIELDS}, d.embedding <=> %s::vector as distance
        {scope} order by distance, m.original_name, d.ordinal, d.id limit %s""", (vector_literal(vector), *scope_args, candidates))
    lexical = await many(conn, f"""select {FIELDS}, (
        select count(*) from unnest(%s::text[]) word where strpos(lower(d.content), word) > 0
        ) as hits {scope} and exists (
          select 1 from unnest(%s::text[]) word where strpos(lower(d.content), word) > 0
        ) order by hits desc, m.original_name, d.ordinal, d.id limit %s""", (keywords, *scope_args, keywords, candidates))
    rows, scores = {}, Counter()
    for weight, ranked in ((1.0, semantic), (1.0, lexical)):
        for rank, row in enumerate(ranked, 1):
            key = row["chunk_id"]
            rows.setdefault(key, row)
            scores[key] += weight / (20 + rank)
    ordered = sorted(rows.values(), key=lambda row: (-scores[row["chunk_id"]], row["filename"], str(row["chunk_id"])))
    # Keep the strongest result first and diversify early context without
    # starving questions whose evidence lives entirely in one material.
    selected, later, seen = [], [], set()
    for row in ordered:
        material = row["material_id"]
        (later if material in seen else selected).append(row)
        seen.add(material)
    if ordered:
        selected = [ordered[0], *selected[1:min(3, limit)], *sorted(
            [*selected[min(3, limit):], *later], key=lambda row: -scores[row["chunk_id"]])]
    return selected[:limit]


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
