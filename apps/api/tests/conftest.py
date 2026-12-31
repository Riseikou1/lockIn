import pytest
from fastapi.testclient import TestClient

from ai_buddy.config import Settings
from ai_buddy.main import create_app


@pytest.fixture
def test_settings():
    return Settings(_env_file=None, supabase_url="http://127.0.0.1:54321", supabase_public_key="test-public",
                    supabase_storage_key="test-secret", database_url="postgresql://ai_buddy_api@127.0.0.1:54322/postgres",
                    allowed_origins=["http://127.0.0.1:3000"], max_upload_bytes=1024)


@pytest.fixture
def anonymous_client(test_settings):
    with TestClient(create_app(test_settings)) as client:
        yield client

