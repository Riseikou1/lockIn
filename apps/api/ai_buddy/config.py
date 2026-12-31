from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BUCKET = "course-materials"


def origin(value: str) -> str:
    url = urlsplit(value)
    if (not url.hostname or url.username is not None or url.path not in ("", "/")
            or url.query or url.fragment or url.scheme != "https" and not (
                url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            )):
        raise ValueError("Use an HTTPS origin, or an HTTP loopback origin for local development")
    _ = url.port
    return f"{url.scheme}://{url.netloc}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    supabase_url: str
    supabase_public_key: SecretStr = Field(min_length=1)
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
        url = urlsplit(value.get_secret_value())
        if url.scheme not in {"postgresql", "postgres"} or not url.hostname or not url.path[1:]:
            raise ValueError("Provide a PostgreSQL connection URL")
        if not url.username or url.username.split(".")[0] != "ai_buddy_api":
            raise ValueError("Use the ai_buddy_api database role")
        return value
