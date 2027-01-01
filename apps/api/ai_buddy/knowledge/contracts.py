from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from ..models import Payload

TurnStatus = Literal["pending", "complete", "insufficient", "failed", "canceled", "source_removed"]
Mode = Literal["explain", "guide"]
SourceIds = Annotated[list[UUID], Field(min_length=1, max_length=32)] | None


class Locator(BaseModel):
    kind: Literal["page", "slide", "section", "paragraph", "image"]
    start: int = Field(ge=1)
    end: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=240)
    image_ref: int | None = Field(default=None, ge=1)


class Block(BaseModel):
    kind: Literal["heading", "paragraph", "list", "table", "formula", "picture", "code"]
    text: str
    locator: Locator


class DocumentPreview(BaseModel):
    material_id: UUID
    revision_id: UUID
    filename: str
    warnings: list[str]
    blocks: list[Block]
    next_offset: int | None


class Evidence(BaseModel):
    chunk_id: UUID
    material_id: UUID
    revision_id: UUID
    filename: str
    locator: Locator
    excerpt: str
    ordinal: int | None = None


class ProviderSettings(BaseModel):
    provider: Literal["disabled", "openai", "anthropic", "gemini", "offline"]
    allow_openai: bool
    embedding_model: str | None = None
    can_embed: bool
    can_tutor: bool
    model: str | None = None


class ExternalConsent(Payload):
    allow_openai: bool


class NewConversation(Payload):
    source_ids: SourceIds = None


class Conversation(BaseModel):
    id: UUID
    title: str
    source_ids: list[UUID] | None
    created_at: datetime
    updated_at: datetime


class Question(Payload):
    request_id: UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000,
                                           pattern=r"^[^\x00-\x08\x0B\x0C\x0E-\x1F\x7F]+$")]
    mode: Mode = "explain"
    source_ids: SourceIds = None


class Turn(BaseModel):
    id: UUID
    conversation_id: UUID
    question: str
    mode: Mode
    source_ids: list[UUID] | None
    status: TurnStatus
    answer: str | None
    error_code: str | None
    citations: list[Evidence] = Field(default_factory=list)
    sources_changed: bool = False
    created_at: datetime
    finished_at: datetime | None
