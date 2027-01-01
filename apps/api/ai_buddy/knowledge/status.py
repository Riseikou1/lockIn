from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Phase = Literal["unprocessed", "queued", "parsing", "indexing", "ready", "partial", "failed", "canceled"]
SCHEMA = "ai_buddy_private"


class Processing(BaseModel):
    phase: Phase
    attempts: int = 0
    error_code: str | None = None
    indexed: bool = False
    embedding_model: str | None = None
    has_preview: bool = False
    completed_units: int = 0
    total_units: int | None = None
    updated_at: datetime | None = None


PROCESSING_FIELDS = f"""jsonb_build_object(
    'phase', coalesce(j.phase, 'unprocessed'), 'attempts', coalesce(j.attempts, 0),
    'error_code', j.error_code, 'indexed', r.embedding_model is not null, 'embedding_model', r.embedding_model,
    'has_preview', r.id is not null, 'updated_at', j.updated_at,
    'total_units', j.total_units, 'completed_units', case when r.id is not null then coalesce(j.total_units, 0)
      else (select count(*) from {SCHEMA}.extraction_units x where x.material_id = m.id) end
) as processing"""
PROCESSING_JOIN = f"""left join {SCHEMA}.knowledge_jobs j on j.material_id = m.id
    left join {SCHEMA}.document_revisions r on r.material_id = m.id"""
