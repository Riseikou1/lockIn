"""Repeat completed Storage deletions after the delayed-write safety window."""
import asyncio
import json

import httpx

from .config import Settings
from .database import one, pool_for
from .supabase import Supabase


async def reconcile() -> None:
    settings = Settings()
    pool = pool_for(settings)
    await pool.open()
    completed = 0
    try:
        async with httpx.AsyncClient(base_url=settings.supabase_url, timeout=35, trust_env=False) as client:
            storage = Supabase(settings, client)
            while True:
                async with pool.connection() as conn:
                    row = await one(conn, """select object_key from ai_buddy_private.storage_cleanup
                        where recheck_after <= now() order by recheck_after limit 1 for update skip locked""")
                    if row is None:
                        break
                    await storage.remove(row["object_key"])
                    await conn.execute("delete from ai_buddy_private.storage_cleanup where object_key = %s", (row["object_key"],))
                    completed += 1
    finally:
        await pool.close()
    print(json.dumps({"event": "storage_reconciliation", "completed": completed}))


if __name__ == "__main__":
    asyncio.run(reconcile())
