"""Read legacy tutor transcripts while all new requests use BYOK Chat."""
from ..database import many, one, scoped
from ..errors import AppError
from .repository import Knowledge
from .status import SCHEMA

MISSING_THREAD = AppError(404, "conversation_not_found", "This conversation could not be found.")
TURNS = f"{SCHEMA}.tutor_turns"
THREADS = f"{SCHEMA}.tutor_conversations"
CITATIONS = f"{SCHEMA}.tutor_citations"


class Tutor:
    def __init__(self, knowledge: Knowledge) -> None:
        self.pool = knowledge.pool
        self.library = knowledge.library

    async def conversations(self, owner, course):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            return await many(conn, f"select * from {THREADS} where course_id = %s order by updated_at desc, id limit 80",
                              (course,))

    async def conversation(self, conn, course, thread):
        row = await one(conn, f"select * from {THREADS} where course_id = %s and id = %s", (course, thread))
        if not row:
            raise MISSING_THREAD
        return row

    async def expire(self, conn):
        await conn.execute(f"""update {TURNS} set status = 'failed', error_code = 'answer_timeout', finished_at = now()
            where status = 'pending' and deadline <= clock_timestamp()""")

    async def decorate(self, conn, course, rows):
        ids = [row["id"] for row in rows]
        if not ids:
            return rows
        links = await many(conn, f"""select a.turn_id, a.ordinal, d.id as chunk_id, a.material_id, a.revision_id,
                m.original_name as filename, d.locator,
                substring(d.content from a.quote_start + 1 for a.quote_length) as excerpt
            from {CITATIONS} a
            left join {SCHEMA}.document_chunks d on
              (d.owner_id, d.course_id, d.material_id, d.revision_id, d.id) =
              (a.owner_id, a.course_id, a.material_id, a.revision_id, a.chunk_id)
            left join public.materials m on (m.id, m.status) = (a.material_id, 'uploaded')
            where a.course_id = %s and a.turn_id = any(%s::uuid[]) order by a.ordinal""", (course, ids))
        by_id = {row["id"]: row for row in rows}
        for link in links:
            turn = by_id[link["turn_id"]]
            if link["chunk_id"] and link["filename"]:
                turn.setdefault("citations", []).append(link)
            else:
                turn["sources_changed"] = True
        return rows

    async def turns(self, owner, course, thread, before=None):
        async with scoped(self.pool, owner) as conn:
            await self.library.course(conn, course, active=True)
            await self.conversation(conn, course, thread)
            await self.expire(conn)
            rows = await many(conn, f"""select * from {TURNS} where course_id = %s and conversation_id = %s
                and (%s::timestamptz is null or created_at < %s) order by created_at desc, id desc limit 40""",
                (course, thread, before, before))
            return await self.decorate(conn, course, list(reversed(rows)))
