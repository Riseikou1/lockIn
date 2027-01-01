import os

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



def pytest_addoption(parser):
    parser.addoption("--require-mandatory", action="store_true", help="Fail on a skipped mandatory test")


def pytest_collection_finish(session):
    if not session.config.getoption("--require-mandatory"):
        return
    if os.environ.get("RUN_SUPABASE_INTEGRATION") != "1":
        raise pytest.UsageError("--require-mandatory needs RUN_SUPABASE_INTEGRATION=1")
    for marker in ("integration", "parser_fixture"):
        if not any(item.get_closest_marker(marker) for item in session.items):
            raise pytest.UsageError(f"--require-mandatory needs collected {marker} tests")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if (report.skipped and item.config.getoption("--require-mandatory")
            and item.get_closest_marker("live_provider") is None):
        report.outcome = "failed"
        report.longrepr = f"Mandatory test skipped: {item.nodeid} ({report.longrepr})"
    return report
