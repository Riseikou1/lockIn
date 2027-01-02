import re
from pathlib import Path
from urllib.parse import urlsplit

from typing import Literal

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


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV, env_file_encoding="utf-8", extra="ignore",
        hide_input_in_errors=True, populate_by_name=True,
    )

    byok_encryption_key: SecretStr | None = None
    byok_key_version: int = Field(default=1, ge=1)
    byok_previous_keys: dict[int, SecretStr] = Field(default_factory=dict)
    supabase_url: str = Field(validation_alias=AliasChoices("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL"))
    supabase_public_key: SecretStr = Field(
        min_length=1, validation_alias=AliasChoices("SUPABASE_PUBLIC_KEY", "NEXT_PUBLIC_SUPABASE_KEY"),
    )
    supabase_storage_key: SecretStr = Field(min_length=1)
    database_url: SecretStr = Field(min_length=1)
    allowed_origins: list[str] = Field(min_length=1)
    max_upload_bytes: int = Field(default=25 * 1024**2, ge=1, le=50 * 1024**2)
    download_ttl_seconds: int = Field(default=60, ge=15, le=300)
    openai_api_key: SecretStr | None = None
    dodo_api_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("DODO_PAYMENTS_API_KEY", "DODO_API_KEY"))
    dodo_webhook_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("DODO_PAYMENTS_WEBHOOK_KEY", "DODO_WEBHOOK_SECRET"))
    dodo_environment: Literal["test_mode", "live_mode"] = "test_mode"
    dodo_product_id: str = "pdt_0NvOv6FBRVyuZHSuY31Oy"
    app_site_url: str | None = Field(default=None, validation_alias=AliasChoices("APP_SITE_URL", "NEXT_PUBLIC_SITE_URL"))
    pro_ai_model: str = "gpt-6.1-terra"
    pro_daily_requests: int = Field(default=100, ge=1, le=10000)
    pro_daily_output_tokens: int = Field(default=100000, ge=8192, le=10000000)
    pro_max_output_tokens: int = Field(default=8192, ge=1024, le=32000)
    pro_max_input_chars: int = Field(default=64000, ge=8000, le=200000)

    _supabase_origin = field_validator("supabase_url")(origin)

    @field_validator("app_site_url")
    @classmethod
    def validate_site(cls, value: str | None) -> str | None:
        return origin(value) if value else None

    @field_validator("pro_ai_model")
    @classmethod
    def validate_pro_model(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}", value):
            raise ValueError("PRO_AI_MODEL must be a valid OpenAI model ID")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(origin(value) for value in values))

    @field_validator("database_url")
    @classmethod
    def validate_database(cls, value: SecretStr) -> SecretStr:
        return database_url_for(value, "ai_buddy_api")
