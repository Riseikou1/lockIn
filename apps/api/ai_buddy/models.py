from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .knowledge.status import Processing

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1F\x7F]+$")]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^[^\x00-\x08\x0B\x0C\x0E-\x1F\x7F]*$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=180)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(BaseModel):
    id: UUID
    email: str | None = None
    provider: str | None = None


class CourseFields(Payload):
    title: Title
    description: Description = ""


class Course(BaseModel):
    id: UUID
    title: str
    description: str
    status: Literal["active", "deleting"]
    created_at: datetime
    updated_at: datetime
    parent_id: UUID | None = None
    trashed_at: datetime | None = None


class MaterialName(Payload):
    display_name: Name


class Material(BaseModel):
    id: UUID
    upload_id: UUID = Field(validation_alias="request_id")
    course_id: UUID
    display_name: str
    extension: str
    media_type: str
    size_bytes: int
    status: Literal["uploading", "uploaded", "failed", "deleting"]
    created_at: datetime
    updated_at: datetime
    processing: Processing | None = None
    library_folder_id: UUID | None = None


class Download(BaseModel):
    url: str
    expires_in: int


class Limits(BaseModel):
    max_upload_bytes: int
    allowed_extensions: list[str]
