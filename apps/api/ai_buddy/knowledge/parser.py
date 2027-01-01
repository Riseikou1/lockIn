import asyncio
import json
import os
import re
import signal
from dataclasses import dataclass
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator

from ..config import API_DIR, KnowledgeSettings, origin
from .contracts import Block, Locator

MAX_TEXT = 400_000
MAX_BLOCKS = 2400
PICTURE_MARKER = re.compile(r"^\[Picture \d+\]$")


class WorkerSettings(KnowledgeSettings):
    supabase_url: str = Field(validation_alias=AliasChoices("SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_URL"))
    worker_storage_key: SecretStr = Field(min_length=1, validation_alias=AliasChoices("WORKER_STORAGE_KEY", "SUPABASE_STORAGE_KEY"))
    worker_database_url: SecretStr
    knowledge_parser_script: Path = API_DIR.parent / "parser" / "parse.py"
    knowledge_parser_python: Path = API_DIR.parent / "parser" / ".venv" / "bin" / "python"
    knowledge_model_cache: Path | None = None
    knowledge_scratch_dir: Path | None = None
    knowledge_ocr_languages: str = Field(default="eng+kor", pattern=r"^[a-z_]+(\+[a-z_]+){0,3}$")
    knowledge_parse_timeout: int = Field(default=120, ge=30, le=600)
    knowledge_parser_memory_mib: int = Field(default=4096, ge=1024, le=8192)
    knowledge_cpu_threads: int = Field(default=1, ge=1, le=4)
    knowledge_max_pages: int = Field(default=60, ge=1, le=150)
    knowledge_chunk_tokens: int = Field(default=600, ge=300, le=800)
    knowledge_chunk_overlap: int = Field(default=80, ge=0, le=150)

    _supabase_origin = field_validator("supabase_url")(origin)

    @field_validator("worker_database_url")
    @classmethod
    def check_worker_role(cls, value: SecretStr) -> SecretStr:
        from urllib.parse import urlsplit
        url = urlsplit(value.get_secret_value())
        if (url.scheme not in {"postgresql", "postgres"} or not url.hostname or not url.path[1:]
                or (url.username or "").split(".")[0] != "ai_buddy_worker"):
            raise ValueError("Use the ai_buddy_worker database role")
        return value


class ProcessingError(Exception):
    def __init__(self, code: str, *, transient: bool = False):
        super().__init__(code)
        self.code = code
        self.transient = transient


@dataclass
class Parsed:
    blocks: list[Block]
    warnings: list[str]
    config: dict

    @property
    def markdown(self) -> str:
        return "\n\n".join(markdown(block) for block in self.blocks)

    @property
    def searchable(self) -> list[Block]:
        return [block for block in self.blocks if not PICTURE_MARKER.fullmatch(block.text)]


def markdown(block: Block) -> str:
    if block.kind == "heading":
        return "## " + block.text
    if block.kind == "list" and not re.match(r"^(?:[-+*]|[0-9]+\.)\s", block.text):
        return "- " + block.text
    if block.kind == "formula":
        return block.text if block.text.startswith("$$") else f"$$\n{block.text}\n$$"
    return block.text


def text_document(text: str, extension: str) -> Parsed:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    if len(text) > MAX_TEXT:
        raise ProcessingError("document_limit")
    blocks: list[Block] = []
    section: str | None = None
    pending: list[str] = []
    fence: str | None = None

    def add(kind, content):
        content = content.strip()
        if content:
            blocks.append(Block(kind=kind, text=content, locator=Locator(
                kind="paragraph", start=len(blocks) + 1, section=section,
            )))

    def flush(kind=None):
        if pending:
            content = "\n".join(pending)
            if kind is None and extension == "md":
                if re.search(r"^\s*[-+*]\s|^\s*[0-9]+\.\s", content):
                    kind = "list"
                elif re.search(r"(?m)^\s*\|?\s*:?-{3,}.*\|", content):
                    kind = "table"
            add(kind or "paragraph", content)
            pending.clear()

    for line in text.splitlines():
        if fence:
            pending.append(line)
            if line.lstrip().startswith(fence):
                flush("formula" if fence == "$$" else "code")
                fence = None
            continue
        heading = re.fullmatch(r" {0,3}#{1,6}[ \t]+(.+?)\s*", line) if extension == "md" else None
        marker = re.match(r" {0,3}(`{3,}|~{3,}|\$\$)\s*(.*)", line) if extension == "md" else None
        if heading:
            flush()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[1]).strip()
            section = title[:240]
            add("heading", title)
        elif extension == "md" and len(pending) == 1 and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line):
            title = pending.pop().strip()
            section = title[:240]
            add("heading", title)
        elif marker:
            flush()
            if marker[1] == "$$" and marker[2].endswith("$$"):
                add("formula", line)
            else:
                fence = marker[1]
                pending.append(line)
        elif line.strip():
            pending.append(line)
        else:
            flush()
    flush("formula" if fence == "$$" else "code" if fence else None)
    if not blocks:
        raise ProcessingError("no_extractable_text")
    if len(blocks) > MAX_BLOCKS:
        raise ProcessingError("document_limit")
    return Parsed(blocks, ["unclosed_markdown_block"] if fence else [], {"engine": "native-text", "version": "1"})


async def parse_document(source: Path, settings: WorkerSettings) -> Parsed:
    extension = source.suffix.lstrip(".")
    if extension in {"txt", "md"}:
        if source.stat().st_size > MAX_TEXT * 4:
            raise ProcessingError("document_limit")
        return text_document(source.read_text("utf-8-sig"), extension)
    python = settings.knowledge_parser_python.resolve()
    runner = settings.knowledge_parser_script.resolve()
    if not python.is_file() or not runner.is_file():
        raise ProcessingError("parser_unavailable")
    # Keep the venv executable path. Resolving the symlink would bypass the venv.
    python = settings.knowledge_parser_python.absolute()
    output = source.parent / "parsed.json"
    arguments = [
        str(python), "-I", str(runner), str(source), str(output),
        "--languages", settings.knowledge_ocr_languages, "--max-pages", str(settings.knowledge_max_pages),
        "--seconds", str(settings.knowledge_parse_timeout - 3), "--threads", str(settings.knowledge_cpu_threads),
        "--memory-mib", str(settings.knowledge_parser_memory_mib),
    ]
    if settings.knowledge_model_cache:
        arguments.extend(["--models", str(settings.knowledge_model_cache.resolve())])
    # No database, Storage, or provider credentials are inherited by the parser.
    environment = {key: os.environ[key] for key in ("PATH", "LANG", "TESSDATA_PREFIX", "LD_LIBRARY_PATH") if key in os.environ}
    environment.update({
        "HOME": str(source.parent), "TMPDIR": str(source.parent), "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
        "OMP_NUM_THREADS": str(settings.knowledge_cpu_threads), "MKL_NUM_THREADS": str(settings.knowledge_cpu_threads),
        "OPENBLAS_NUM_THREADS": str(settings.knowledge_cpu_threads), "OMP_THREAD_LIMIT": str(settings.knowledge_cpu_threads),
    })
    process = await asyncio.create_subprocess_exec(
        *arguments, cwd=source.parent, env=environment, start_new_session=True, close_fds=True,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(settings.knowledge_parse_timeout):
            if await process.wait() or not output.is_file() or output.stat().st_size > 8 * 1024**2:
                raise ProcessingError("parse_failed")
    except TimeoutError as exc:
        raise ProcessingError("parse_timeout") from exc
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if process.returncode is None:
            await process.wait()
    result = json.loads(output.read_text())
    if "error" in result:
        raise ProcessingError(result["error"])
    blocks = [Block.model_validate(item) for item in result["blocks"]]
    parsed = Parsed(blocks, result["warnings"], result["config"])
    if not parsed.searchable:
        raise ProcessingError("no_extractable_text")
    return parsed
