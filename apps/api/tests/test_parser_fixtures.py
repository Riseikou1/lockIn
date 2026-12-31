"""Opt-in real CPU parser and OCR fixtures. No model-provider HTTP calls."""
import os
import subprocess
from pathlib import Path
from time import perf_counter

import pytest

from ai_buddy.knowledge.parser import ProcessingError, WorkerSettings, parse_document

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DOCLING_FIXTURES") != "1", reason="requires parser lock, weights and OCR")


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    settings = WorkerSettings()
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
