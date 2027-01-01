import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BUCKET = "course-materials"
API_DIR = Path(__file__).resolve().parent.parent
ROOT_ENV = API_DIR.parent.parent / ".env" if API_DIR.parent.name == "apps" else None


def origin(value: str) -> str:
    url = urlsplit(value)
    if (not url.hostname or url.username is not None or url.path not in ("", "/")
            or url.query or url.fragment or url.scheme != "https" and not (
                url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            )):
        raise ValueError("Use an HTTPS origin, or an HTTP loopback origin for local development")
    _ = url.port
    return f"{url.scheme}://{url.netloc}"


def database_url_for(value: SecretStr, role: str) -> SecretStr:
    url = urlsplit(value.get_secret_value())
    if url.scheme not in {"postgresql", "postgres"} or not url.hostname or not url.path[1:]:
        raise ValueError("Provide a PostgreSQL connection URL")
    if url.hostname.endswith(".pooler.supabase.com"):
        expected = re.escape(role) + r"\.[a-z0-9]{20}"
        if not re.fullmatch(expected, url.username or ""):
            raise ValueError(f"The Supabase shared pooler username must be {role}.<project-ref>")
    elif url.username != role:
        raise ValueError(f"Use the {role} database role")
    return value


class KnowledgeSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV, env_file_encoding="utf-8", extra="ignore",
        hide_input_in_errors=True, populate_by_name=True,
    )

    knowledge_provider: Literal["disabled", "openai", "offline"] = "disabled"
    openai_api_key: SecretStr | None = None
    knowledge_chat_model: str = Field(default="gpt-4.1-mini", pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    knowledge_embedding_model: Literal["text-embedding-3-small", "text-embedding-3-large"] = "text-embedding-3-small"
    knowledge_top_k: int = Field(default=6, ge=1, le=12)
    knowledge_context_bytes: int = Field(default=12000, ge=2000, le=24000)
    knowledge_turns_per_hour: int = Field(default=12, ge=1, le=60)
    knowledge_parse_only: bool = False


class Settings(KnowledgeSettings):
    supabase_url: str = Field(validation_alias=AliasChoices("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL"))
    supabase_public_key: SecretStr = Field(
        min_length=1, validation_alias=AliasChoices("SUPABASE_PUBLIC_KEY", "NEXT_PUBLIC_SUPABASE_KEY"),
    )
    supabase_storage_key: SecretStr = Field(min_length=1)
    database_url: SecretStr = Field(min_length=1)
    allowed_origins: list[str] = Field(min_length=1)
    max_upload_bytes: int = Field(default=25 * 1024**2, ge=1, le=50 * 1024**2)
    download_ttl_seconds: int = Field(default=60, ge=15, le=300)

    _supabase_origin = field_validator("supabase_url")(origin)

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(origin(value) for value in values))

    @field_validator("database_url")
    @classmethod
    def validate_database(cls, value: SecretStr) -> SecretStr:
        return database_url_for(value, "ai_buddy_api")
