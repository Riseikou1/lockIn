"""Opt-in real CPU parser and OCR fixtures. No model-provider HTTP calls."""
import os
import subprocess
from pathlib import Path
from time import perf_counter

import pytest

from ai_buddy.knowledge.parser import ProcessingError, WorkerSettings, parse_document

pytestmark = [
    pytest.mark.parser_fixture,
    pytest.mark.skipif(os.environ.get("RUN_DOCLING_FIXTURES") != "1" and os.environ.get("RUN_SUPABASE_INTEGRATION") != "1",
                       reason="set RUN_DOCLING_FIXTURES=1 for standalone CPU parser checks"),
]


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    settings = WorkerSettings(worker_database_url="postgresql://ai_buddy_worker@127.0.0.1:54322/postgres",
                              supabase_url="http://127.0.0.1:54321", worker_storage_key="unused-by-parser")
    directory = tmp_path_factory.mktemp("local-documents")
    font = os.environ.get("KNOWLEDGE_FIXTURE_FONT", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    subprocess.run([str(settings.knowledge_parser_python), str(settings.knowledge_parser_script.with_name("fixtures.py")),
                    str(directory), font], check=True)
    return directory, settings


@pytest.mark.parametrize("name,locator", [
    ("native.pdf", "page"), ("scanned.pdf", "page"), ("notes.docx", "paragraph"),
    ("lecture.pptx", "slide"), ("scan.png", "image"), ("scan.jpeg", "image"),
    ("scan.webp", "image"), ("notes.txt", "paragraph"), ("notes.md", "paragraph"),
])
async def test_real_parser_formats(documents, name, locator):
    folder, settings = documents
    start = perf_counter()
    parsed = await parse_document(folder / name, settings)
    elapsed = round((perf_counter() - start) * 1000)
    print(f"{name}: {elapsed} ms; locator={locator}; warnings={parsed.warnings}")
    assert "basalt cools quickly" in parsed.markdown.lower()
    assert any(block.locator.kind == locator and block.locator.start >= 1 for block in parsed.blocks)
    if name != "native.pdf":
        assert "한국어" in parsed.markdown
    if name in {"notes.docx", "notes.md", "notes.txt"}:
        assert not any(block.locator.kind == "page" for block in parsed.blocks)
    if name == "notes.docx":
        assert any(block.kind == "table" for block in parsed.blocks)
        assert any(block.kind == "picture" and block.locator.image_ref == 1 for block in parsed.blocks)
        assert any(block.kind == "formula" for block in parsed.blocks) or "formula_text_missing" in parsed.warnings
    if name == "lecture.pptx":
        assert any(block.locator.start == 2 and block.locator.kind == "slide" and "Granite" in block.text
                   for block in parsed.blocks)


@pytest.mark.parametrize("name,code", [("broken.pdf", "parse_failed"), ("blank.png", "no_extractable_text")])
async def test_real_parser_explicit_failures(documents, name, code):
    folder, settings = documents
    with pytest.raises(ProcessingError, match=code):
        await parse_document(folder / name, settings)


async def test_parser_cannot_open_native_sockets_or_inherit_secrets(documents, tmp_path, monkeypatch):
    folder, settings = documents
    runtime = settings.knowledge_parser_script
    runner = tmp_path / "probe.py"
    test_source = tmp_path / "source.pdf"
    test_source.write_bytes((folder / "native.pdf").read_bytes())
    for variable in ("OPENAI_API_KEY", "WORKER_DATABASE_URL", "SUPABASE_STORAGE_KEY", "LOCKIN_TEST_SECRET"):
        monkeypatch.setenv(variable, "synthetic-sentinel")
    runner.write_text(f"""
import ctypes, errno, json, os, runpy, subprocess, sys
from pathlib import Path
guard = runpy.run_path({str(runtime)!r})
assert not any(name in os.environ for name in ('OPENAI_API_KEY', 'WORKER_DATABASE_URL',
                                               'SUPABASE_STORAGE_KEY', 'LOCKIN_TEST_SECRET'))
guard['restrict'](sys.executable, 4096, 20)
probe = 'import ctypes, errno; libc = ctypes.CDLL(None, use_errno=True); assert libc.socket(2, 1, 0) == -1; assert ctypes.get_errno() == errno.EPERM'
exec(probe)
subprocess.run([sys.executable, '-I', '-c', probe], check=True)
Path(sys.argv[2]).write_text(json.dumps({{
    'blocks': [{{'kind': 'paragraph', 'text': 'Isolation probe completed.',
                 'locator': {{'kind': 'page', 'start': 1}}}}],
    'warnings': [], 'config': {{}},
}}))
""")
    selected = settings.model_copy(update={"knowledge_parser_script": runner})
    assert "Isolation probe completed" in (await parse_document(test_source, selected)).markdown
