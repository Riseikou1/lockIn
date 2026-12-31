import re
from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby

from .contracts import Block, Locator

# Approximate token targets used for chunk construction. UTF-8 byte limits are
# enforced independently before provider requests; a byte is an upper token bound.
UNITS = re.compile(r"[A-Za-z0-9]{1,4}|[^\s]")
CHUNK_VERSION = "structure-1"
MAX_CHUNK_BYTES = 5600
MAX_CHUNKS = 320


@dataclass(frozen=True)
class Chunk:
    text: str
    locator: Locator
    tokens: int
    checksum: str


def bounded_text(text: str, maximum: int) -> str:
    return text.encode("utf-8")[:maximum].decode("utf-8", errors="ignore")


def units(text: str) -> int:
    return sum(1 for _ in UNITS.finditer(text))


def split_block(text: str, target: int) -> list[str]:
    # Prefer natural whitespace boundaries such as table rows, formula lines,
    # or words. Very long uninterrupted text still receives a hard bound.
    remaining = text.strip()
    parts = []
    while len(remaining.encode()) > MAX_CHUNK_BYTES - 1000 or units(remaining) > target:
        byte_boundary = len(bounded_text(remaining, MAX_CHUNK_BYTES - 1000))
        matches = list(UNITS.finditer(remaining, 0, byte_boundary))
        token_boundary = matches[target - 1].end() if len(matches) >= target else byte_boundary
        boundary = min(token_boundary, byte_boundary)
        for separator in ("\n", " "):
            end = remaining.rfind(separator, boundary // 2, boundary)
            if end != -1:
                boundary = end + 1
                break
        parts.append(remaining[:boundary].strip())
        remaining = remaining[boundary:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def make_chunks(blocks: list[Block], target: int = 600, overlap: int = 80) -> list[Chunk]:
    def group(block: Block) -> tuple:
        loc = block.locator
        # Paragraph ranges can span a section, but pages, slides and pictures
        # are kept independent. The locator describes every block in a chunk.
        return loc.kind, loc.section, loc.image_ref, loc.start if loc.kind in {"page", "slide", "image"} else None

    def sections():
        boundary = 0
        for index, block in enumerate(blocks):
            if block.kind == "heading":
                boundary = index
            yield (boundary, group(block)), block

    chunks = []
    for _, members in groupby(sections(), key=lambda pair: pair[0]):
        pending: list[tuple[str, Locator]] = []
        previous_tail: tuple[str, Locator] | None = None
        for _, block in members:
            for piece in split_block(block.text, target):
                candidate = "\n\n".join([*(text for text, _ in pending), piece])
                if pending and (units(candidate) > target or len(candidate.encode()) > MAX_CHUNK_BYTES - 1000):
                    chunk = assemble(pending, previous_tail)
                    chunks.append(chunk)
                    last, locator = pending[-1]
                    fragment = tail(last, overlap)
                    previous_tail = (fragment, locator) if fragment else None
                    pending = []
                pending.append((piece, block.locator))
        if pending:
            chunks.append(assemble(pending, previous_tail))
    if len(chunks) > MAX_CHUNKS:
        raise ValueError("chunk_limit")
    return chunks


def tail(text: str, count: int) -> str:
    positions = list(UNITS.finditer(text))
    if not count or not positions:
        return ""
    return text[positions[max(0, len(positions) - count)].start():].strip()


def assemble(items: list[tuple[str, Locator]], overlap: tuple[str, Locator] | None) -> Chunk:
    if overlap:
        combined = [overlap, *items]
        if len("\n\n".join(text for text, _ in combined).encode()) <= MAX_CHUNK_BYTES:
            items = combined
    text = "\n\n".join(content for content, _ in items)
    first = items[0][1]
    end = max(loc.end or loc.start for _, loc in items)
    locator = first.model_copy(update={"end": end if end > first.start else None})
    return Chunk(text, locator, units(text), sha256(text.encode()).hexdigest())
