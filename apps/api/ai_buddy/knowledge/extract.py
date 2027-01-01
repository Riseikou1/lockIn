"""Run bounded extraction inside the API request's child process."""
from contextlib import closing
import json
import re
import resource
import sys
import warnings
from pathlib import Path

MAX_UNITS = 60
UNIT_BYTES = 5_200
BATCH = 4
IMAGE_TYPES = {"png", "jpg", "jpeg", "webp"}


def truncate(value: str, limit: int):
    value = value.replace("\0", "").strip()
    data = value.encode("utf-8", errors="replace")
    return data[:limit].decode("utf-8", "ignore"), len(data) > limit


def block(text, kind, ordinal, *, section=None, style="paragraph"):
    return {"kind": style, "text": text, "locator": {"kind": kind, "start": ordinal, "section": section}}


def groups(items):
    units, current, size = [], [], 0
    for kind, raw, section in items:
        text, truncated = truncate(raw, UNIT_BYTES)
        if not text:
            continue
        count = len(text.encode()) + 2
        if current and size + count > UNIT_BYTES:
            units.append(current)
            current, size = [], 0
        ordinal = len(units) + 1
        if ordinal > MAX_UNITS:
            return units, True
        current.append((block(text, "section", ordinal, section=section, style=kind), truncated))
        size += count
    if current:
        units.append(current)
    return units or [[]], False


def text_items(path: Path, markdown: bool):
    section = None
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            heading = re.match(r"^#{1,6}\s+(.+)", line) if markdown else None
            if heading:
                section = heading[1].strip()[:240]
            yield ("heading" if heading else "paragraph"), (section if heading else line), section


def docx_items(document):
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    section = None
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            heading = item.style and item.style.name and item.style.name.startswith("Heading")
            if heading:
                section = item.text.strip()[:240]
            yield ("heading" if heading else "paragraph"), item.text, section
        elif isinstance(item, Table):
            for row in item.rows:
                yield "table", " | ".join(cell.text for cell in row.cells), section


def rows_from_slides(shapes):
    for shape in shapes:
        if shape.shape_type == 6:
            yield from rows_from_slides(shape.shapes)
        if shape.has_text_frame:
            yield shape.text, "paragraph"
        if shape.has_table:
            for row in shape.table.rows:
                yield " | ".join(cell.text for cell in row.cells), "table"


def read(path: Path, extension: str, start: int) -> dict:
    from PIL import Image

    doc_warnings = []
    if extension == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted:
            return {"error": "encrypted_pdf"}
        count = len(reader.pages)
        doc_warnings.append("pdf_text_only")

        def get(number):
            page = reader.pages[number - 1]
            text, trimmed = truncate(page.extract_text(), UNIT_BYTES)
            issues = ["unit_truncated"] if trimmed else []
            if not text:
                issues.append("visual_content_omitted")
            return [block(text, "page", number)] if text else [], issues

    elif extension == "pptx":
        from pptx import Presentation

        presentation = Presentation(path)
        count = len(presentation.slides)
        doc_warnings.append("office_visuals_omitted")

        def get(number):
            blocks, size = [], 0
            for raw, kind in rows_from_slides(presentation.slides[number - 1].shapes):
                text, trimmed = truncate(raw, UNIT_BYTES - size)
                if text:
                    blocks.append(block(text, "slide", number, style=kind))
                    size += len(text.encode()) + 2
                if trimmed or size >= UNIT_BYTES:
                    return blocks, ["unit_truncated"]
            return blocks, [] if blocks else ["visual_content_omitted"]

    elif extension in IMAGE_TYPES:
        Image.MAX_IMAGE_PIXELS = 20_000_000
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as original:
                original.verify()
        count = 1

        def get(_):
            return [], ["visual_content_omitted"]

    else:
        if extension == "docx":
            from docx import Document

            document = Document(path)
            items = docx_items(document)
            doc_warnings.extend(("office_visuals_omitted", "docx_layout_omitted"))
        else:
            items = text_items(path, extension == "md")
        units, limited = groups(items)
        count = len(units)
        if limited:
            doc_warnings.append("document_limit")

        def get(number):
            unit = units[number - 1]
            return [value for value, _ in unit], ["unit_truncated"] if any(trimmed for _, trimmed in unit) else []

    if count > MAX_UNITS:
        return {"error": "page_limit"}
    if count == 0:
        return {"error": "empty_document"}
    result = []
    for ordinal in range(start, min(count + 1, start + BATCH)):
        try:
            blocks, issues = get(ordinal)
        except Exception:
            blocks, issues = [], ["unit_unreadable"]
        result.append({"ordinal": ordinal, "blocks": blocks, "warnings": list(dict.fromkeys(doc_warnings + issues))})
    return {"total": count, "units": result}


def image(path: Path, extension: str, ordinal: int, output: Path):
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 20_000_000
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        if extension == "pdf":
            import pypdfium2 as pdfium

            with pdfium.PdfDocument(path) as document:
                if not 1 <= ordinal <= min(len(document), MAX_UNITS):
                    raise ValueError
                with closing(document[ordinal - 1]) as page:
                    width, height = page.get_size()
                    with closing(page.render(scale=min(2, 1400 / max(width, height)))) as bitmap:
                        visual = bitmap.to_pil().copy()
        elif extension in IMAGE_TYPES:
            with Image.open(path) as original:
                visual = ImageOps.exif_transpose(original)
        else:
            raise ValueError
        visual.thumbnail((1400, 1400))
        rgb = Image.new("RGB", visual.size, "white")
        layer = visual.convert("RGBA")
        rgb.paste(layer, mask=layer.getchannel("A"))
        rgb.save(output, format="JPEG", quality=79)


def main():
    resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    resource.setrlimit(resource.RLIMIT_FSIZE, (700_000, 700_000))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    mode, source, extension, ordinal, output = sys.argv[1:]
    path = Path(output)
    if mode == "image":
        image(Path(source), extension, int(ordinal), path)
    else:
        try:
            data = read(Path(source), extension, int(ordinal))
        except Exception:
            data = {"error": "extraction_failed"}
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
