"""CPU-only Docling subprocess. The worker supplies only a local source and limits."""
import argparse
import ctypes
import errno
import json
import logging
import os
import re
import resource
import shutil
import subprocess
import sys
import warnings
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from zipfile import ZipFile

MAX_PIXELS = 20_000_000
MAX_PICTURES = 16
MAX_BLOCKS = 2400
MAX_TEXT = 400_000
MAX_ARCHIVE = 250 * 1024**2
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
BLOCK_KINDS = {
    "title": "heading", "section_header": "heading", "list_item": "list",
    "table": "table", "formula": "formula", "picture": "picture", "code": "code",
}


class ParseError(Exception):
    pass


def deny_network() -> None:
    """Install an inherited Linux filter before importing document libraries."""
    try:
        library = ctypes.CDLL("libseccomp.so.2")
        library.seccomp_init.argtypes = [ctypes.c_uint32]
        library.seccomp_init.restype = ctypes.c_void_p
        library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        library.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
        library.seccomp_load.argtypes = [ctypes.c_void_p]
        library.seccomp_release.argtypes = [ctypes.c_void_p]
        library.seccomp_release.restype = None
    except (OSError, AttributeError) as exc:
        raise ParseError("parser_isolation_unavailable") from exc
    ctx = library.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise ParseError("parser_isolation_unavailable")
    try:
        for name in (b"socket", b"connect", b"bind", b"io_uring_setup"):
            syscall = library.seccomp_syscall_resolve_name(name)
            if syscall < 0 or library.seccomp_rule_add(ctx, 0x00050000 | errno.EPERM, syscall, 0):
                raise ParseError("parser_isolation_unavailable")
        if library.seccomp_load(ctx):
            raise ParseError("parser_isolation_unavailable")
    finally:
        library.seccomp_release(ctx)


def restrict(tesseract: str | None, memory_mib: int, seconds: int) -> None:
    deny_network()
    for key, limit in {
        resource.RLIMIT_AS: memory_mib * 1024**2,
        resource.RLIMIT_FSIZE: 64 * 1024**2,
        resource.RLIMIT_CPU: seconds,
        resource.RLIMIT_NOFILE: 128,
        resource.RLIMIT_CORE: 0,
    }.items():
        resource.setrlimit(key, (limit, limit))

    def audit(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
            raise PermissionError("Network is disabled for document parsing")
        if event == "subprocess.Popen" and (not tesseract or args[0] != tesseract):
            raise PermissionError("Document parser can only launch the configured OCR binary")
        if event in {"os.system", "os.posix_spawn", "os.exec"}:
            raise PermissionError("External execution is disabled for document parsing")

    sys.addaudithook(audit)


def clean(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()


def ocr_image(image, tesseract: str, languages: list[str], temp: Path, timeout: int, psm: str) -> str:
    if image.width * image.height > MAX_PIXELS:
        raise ParseError("image_limit")
    from PIL import ImageOps
    page = ImageOps.exif_transpose(image).convert("RGB")
    if page.width < 24 or page.height < 24:
        return ""
    page.thumbnail((2600, 2600))
    raster = temp / "ocr.png"
    try:
        page.save(raster, format="PNG")
        result = subprocess.run(
            [tesseract, str(raster), "stdout", "-l", "+".join(languages), "--psm", psm],
            check=True, capture_output=True, timeout=timeout,
        )
        return clean(result.stdout.decode("utf-8", errors="replace"))
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise ParseError("ocr_failed") from exc
    finally:
        raster.unlink(missing_ok=True)


def check_archive(source: Path, max_pages: int) -> tuple[int, int, bool, int]:
    from defusedxml import ElementTree
    office = "word" if source.suffix == ".docx" else "ppt"
    with ZipFile(source) as archive:
        entries = archive.infolist()
        if len(entries) > 4096 or sum(info.file_size for info in entries) > MAX_ARCHIVE:
            raise ParseError("archive_limit")
        names = [info.filename for info in entries]
        slides = [name for name in names if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name)]
        if len(slides) > max_pages:
            raise ParseError("page_limit")
        formulas = 0
        for name in slides if office == "ppt" else ["word/document.xml"]:
            if archive.getinfo(name).file_size > 24 * 1024**2:
                raise ParseError("archive_limit")
            root = ElementTree.fromstring(archive.read(name))
            formulas += len(list(root.iter("{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath")))
        pictures = sum(name.startswith(f"{office}/media/") and not name.endswith("/") for name in names)
        charts = any(name.startswith(f"{office}/charts/") and name.endswith(".xml") for name in names)
        slide_count = 0
        if office == "ppt":
            manifest = archive.getinfo("ppt/presentation.xml")
            if manifest.file_size > 4 * 1024**2:
                raise ParseError("archive_limit")
            presentation = ElementTree.fromstring(archive.read(manifest))
            slide_count = len(presentation.findall("./p:sldIdLst/p:sldId",
                                                   {"p": "http://schemas.openxmlformats.org/presentationml/2006/main"}))
        return formulas, pictures, charts, slide_count


def check_pdf(source: Path, maximum: int) -> int:
    import pypdfium2
    with pypdfium2.PdfDocument(source) as pdf:
        if not 1 <= len(pdf) <= maximum:
            raise ParseError("page_limit")
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                width, height = page.get_size()
                if not (0 < width <= 3000 and 0 < height <= 3000 and width * height <= 4_000_000):
                    raise ParseError("page_limit")
            finally:
                page.close()
        return len(pdf)


def block(kind: str, text: str, location: str, index: int, section: str | None = None) -> dict:
    return {"kind": kind, "text": text, "locator": {"kind": location, "start": index, "section": section}}


def parse(source: Path, args, tesseract: str | None) -> dict:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    languages = args.languages.split("+")
    config = {"engine": "docling", "version": version("docling-slim"), "ocr_engine": "tesseract-cli",
              "ocr_languages": languages, "profile": "cpu-layout-2"}
    if tesseract:
        installed = subprocess.run([tesseract, "--list-langs"], timeout=5, capture_output=True, text=True)
        if installed.returncode or not set(languages).issubset(installed.stdout.splitlines()):
            tesseract = None
    if source.suffix in IMAGE_EXTENSIONS:
        if not tesseract:
            raise ParseError("ocr_unavailable")
        with Image.open(source, formats=[{".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}[source.suffix]]) as image:
            text = ocr_image(image, tesseract, languages, source.parent, 30, "3")
        if not text:
            raise ParseError("no_extractable_text")
        return {"blocks": [block("picture", text, "image", 1)], "warnings": [],
                "config": {**config, "engine": "tesseract-cli"}}

    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import ConversionStatus, InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    is_pdf = source.suffix == ".pdf"
    findings = []
    if is_pdf:
        config.update({"layout": "docling-layout-heron", "table_structure": "tableformer-v2.3.0"})
        expected_pages = check_pdf(source, args.max_pages)
        config["page_count"] = expected_pages
        expected_formulas = expected_pictures = 0
        if not args.models or not args.models.is_dir():
            raise ParseError("models_unavailable")
        if not tesseract:
            findings.append("ocr_unavailable")
        options = PdfPipelineOptions(
            artifacts_path=args.models, accelerator_options=AcceleratorOptions(
                device=AcceleratorDevice.CPU, num_threads=args.threads,
            ),
            do_ocr=bool(tesseract), do_table_structure=True, generate_picture_images=True,
            enable_remote_services=False, allow_external_plugins=False, document_timeout=args.seconds - 8,
            layout_batch_size=1, ocr_batch_size=1, table_batch_size=1,
        )
        if tesseract:
            options.ocr_options = TesseractCliOcrOptions(lang=languages, tesseract_cmd=tesseract,
                                                        replace_broken_text_layer=True)
        converter = DocumentConverter(allowed_formats=[InputFormat.PDF],
                                      format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    else:
        expected_pages = 0
        expected_formulas, expected_pictures, charts, slide_count = check_archive(source, args.max_pages)
        if slide_count:
            config["page_count"] = slide_count
        if charts:
            findings.append("embedded_charts_not_interpreted")
        converter = DocumentConverter(allowed_formats=[InputFormat.DOCX, InputFormat.PPTX])
    try:
        result = converter.convert(source, max_num_pages=args.max_pages, raises_on_error=False)
    except (FileNotFoundError, PermissionError, OSError) as exc:
        raise ParseError("models_unavailable" if is_pdf else "parse_failed") from exc
    if result.status not in {ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS}:
        raise ParseError("parse_failed")
    if result.status == ConversionStatus.PARTIAL_SUCCESS or result.errors:
        findings.append("parser_partial")

    blocks = []
    seen_pages = set()
    section = None
    pictures = formulas = text_size = 0
    picture_ocr: dict[bytes, str] = {}
    document = result.document
    for item, _ in document.iterate_items():
        kind = BLOCK_KINDS.get(item.label.value, "paragraph")
        candidates = getattr(item, "prov", [])
        pages = sorted({p.page_no for p in candidates if p.page_no >= 1})
        location = "slide" if source.suffix == ".pptx" else "page"
        if source.suffix == ".docx" or not pages:
            location = "paragraph"
        if kind == "table":
            text = clean(item.export_to_markdown(doc=document))
            if not text:
                findings.append("table_text_missing")
        elif kind == "picture":
            pictures += 1
            text = ""
            findings.append("picture_interpretation_unavailable")
            if location == "paragraph":
                location = "image"
            if tesseract and pictures <= MAX_PICTURES:
                try:
                    if item.image and item.image.uri.scheme == "data":
                        digest = sha256(str(item.image.uri).encode()).digest()
                        if digest not in picture_ocr:
                            with item.image.pil_image as image:
                                picture_ocr[digest] = ocr_image(image, tesseract, languages, source.parent, 12, "11")
                        text = picture_ocr[digest]
                except (ParseError, OSError, ValueError):
                    findings.append("picture_ocr_failed")
            if not text:
                # Preserve a reference in the preview. This marker is excluded
                # from searchable evidence by the worker.
                text = f"[Picture {pictures}]"
                findings.append("picture_text_missing")
        else:
            text = clean(getattr(item, "text", ""))
        if kind == "formula":
            if text:
                formulas += 1
            else:
                findings.append("formula_text_missing")
        if not text:
            continue
        if kind == "heading":
            section = text.splitlines()[0][:240]
        index = pages[0] if location in {"page", "slide"} else pictures if location == "image" else len(blocks) + 1
        entry = block(kind, text, location, index, section)
        if kind == "picture":
            entry["locator"]["image_ref"] = pictures
        if len(pages) > 1 and location in {"page", "slide"}:
            entry["locator"]["end"] = pages[-1]
        if (is_pdf or source.suffix == ".pptx") and location == "paragraph":
            findings.append("page_or_slide_location_missing")
        if kind != "picture" or not text.startswith("[Picture "):
            seen_pages.update(pages)
        blocks.append(entry)
        text_size += len(text)
        if len(blocks) > MAX_BLOCKS or text_size > MAX_TEXT:
            raise ParseError("document_limit")
    if expected_pages and len(seen_pages) < expected_pages:
        findings.append("page_text_missing")
    if expected_formulas > formulas:
        findings.append("formula_text_missing")
    if expected_pictures > pictures:
        findings.append("picture_reference_missing")
    return {"blocks": blocks, "warnings": sorted(set(findings)), "config": config}


def main() -> None:
    cli = argparse.ArgumentParser()
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--models", type=Path)
    cli.add_argument("--languages", default="eng+kor")
    cli.add_argument("--threads", type=int, default=1)
    cli.add_argument("--seconds", type=int, default=110)
    cli.add_argument("--max-pages", type=int, default=60)
    cli.add_argument("--memory-mib", type=int, default=4096)
    args = cli.parse_args()
    logging.disable(logging.CRITICAL)
    tesseract = shutil.which("tesseract")
    try:
        restrict(tesseract, args.memory_mib, args.seconds)
        result = parse(args.source, args, tesseract)
        if not result["blocks"]:
            raise ParseError("no_extractable_text")
        if sum(len(item["text"]) for item in result["blocks"]) > MAX_TEXT:
            raise ParseError("document_limit")
    except ParseError as exc:
        result = {"error": str(exc)}
    except (MemoryError, OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError):
        result = {"error": "parse_failed"}
    args.output.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
