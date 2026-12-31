import re
import stat
from binascii import crc32
from struct import unpack_from
import unicodedata
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import BinaryIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .errors import AppError

OFFICE = "application/vnd.openxmlformats-officedocument"
TYPES = {
    "pdf": "application/pdf",
    "pptx": f"{OFFICE}.presentationml.presentation",
    "docx": f"{OFFICE}.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}
OFFICE_PARTS = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml"}
ACTIVE_SUFFIXES = {".exe", ".dll", ".com", ".bat", ".cmd", ".msi", ".ps1", ".vbs", ".js", ".jar", ".scr", ".sh"}


@dataclass(frozen=True)
class ValidatedFile:
    name: str
    extension: str
    media_type: str
    size: int
    digest: str


def filename(value: str, expected_extension: str | None = None) -> tuple[str, str]:
    name = unicodedata.normalize("NFC", value).strip()
    if (not name or name.startswith(".") or len(name) > 180 or len(name.encode("utf-8")) > 255
            or any(c in '<>:/\\|?*"' or unicodedata.category(c).startswith("C") for c in name)):
        raise AppError(422, "invalid_filename", "Use a filename without paths, control characters, or reserved punctuation.")
    stem, dot, extension = name.rpartition(".")
    extension = extension.lower()
    if not stem or not dot or extension not in TYPES:
        raise AppError(415, "unsupported_type", "Choose a PDF, Office document, text file, or supported image.")
    if expected_extension is not None and extension != expected_extension:
        raise AppError(422, "extension_changed", f"Keep the .{expected_extension} extension when renaming.")
    return name, extension


def validate_pdf(stream: BinaryIO, size: int) -> None:
    if not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)(?:\r\n|\r|\n)", stream.read(12)):
        raise ValueError
    stream.seek(max(0, size - 4096))
    trailer = re.search(rb"startxref\s+(\d{1,12})\s+%%EOF[\x00\t\n\f\r ]*\Z", stream.read())
    if trailer is None or not 8 < int(trailer[1]) < size:
        raise ValueError
    stream.seek(int(trailer[1]))
    if not re.match(rb"(?:xref\s|\d+\s+\d+\s+obj\b)", stream.read(64)):
        raise ValueError


def validate_office(stream: BinaryIO, extension: str) -> None:
    if stream.read(4) != b"PK\x03\x04":
        raise ValueError
    stream.seek(0)
    with ZipFile(stream) as archive:
        entries = archive.infolist()
        if not 3 <= len(entries) <= 4096 or sum(entry.file_size for entry in entries) > 250 * 1024**2:
            raise ValueError
        names = set()
        for entry in entries:
            path = PurePosixPath(entry.filename)
            key = entry.filename.casefold()
            if (key in names or path.is_absolute() or ".." in path.parts or "\\" in entry.filename
                    or ":" in entry.filename or entry.flag_bits & 1 or stat.S_ISLNK(entry.external_attr >> 16)
                    or path.suffix.lower() in ACTIVE_SUFFIXES or "vbaproject" in key
                    or {"activex", "embeddings"}.intersection(part.casefold() for part in path.parts)):
                raise ValueError
            names.add(key)
        part = OFFICE_PARTS[extension]
        for required in ("[Content_Types].xml", "_rels/.rels", part):
            if archive.getinfo(required).file_size < 1:
                raise ValueError
        manifest = archive.getinfo("[Content_Types].xml")
        if manifest.file_size > 1024**2:
            raise ValueError
        root = ElementTree.fromstring(archive.read(manifest))
        ns = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        expected = f"{TYPES[extension]}.main+xml"
        if root.tag != f"{ns}Types" or not any(
            entry.tag == f"{ns}Override" and entry.get("PartName") == f"/{part}"
            and entry.get("ContentType") == expected for entry in root
        ):
            raise ValueError


def valid_dimensions(width: int, height: int) -> bool:
    return width > 0 and height > 0 and width * height <= 25_000_000


def validate_png(data: bytes) -> None:
    if len(data) < 45 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError
    if unpack_from(">I4s", data, 8) != (13, b"IHDR") or not valid_dimensions(*unpack_from(">II", data, 16)):
        raise ValueError
    offset = 8
    saw_pixels = False
    view = memoryview(data)
    while offset + 12 <= len(data):
        length, tag = unpack_from(">I4s", data, offset)
        end = offset + length + 8
        if end + 4 > len(data) or crc32(view[offset + 4:end]) != unpack_from(">I", data, end)[0]:
            raise ValueError
        if tag == b"IDAT" and length:
            saw_pixels = True
        if tag == b"IEND" and length == 0 and end + 4 == len(data) and saw_pixels:
            return
        offset = end + 4
    raise ValueError


def validate_jpeg(data: bytes) -> None:
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError
    offset = 2
    saw_frame = saw_scan = False
    in_scan = False
    frame_markers = {0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf}
    while offset + 1 < len(data):
        if in_scan:
            offset = data.find(b"\xff", offset)
            if offset < 0:
                break
        if data[offset] != 0xff:
            break
        while offset + 1 < len(data) and data[offset + 1] == 0xff:
            offset += 1
        if offset + 1 >= len(data):
            break
        marker = data[offset + 1]
        offset += 2
        if in_scan and (marker == 0 or 0xd0 <= marker <= 0xd7):
            continue
        in_scan = False
        if marker == 0xd9 and offset == len(data) and saw_frame and saw_scan:
            return
        if offset + 2 > len(data):
            break
        length = unpack_from(">H", data, offset)[0]
        if length < 2 or offset + length > len(data):
            break
        if marker in frame_markers:
            if length < 8 or not valid_dimensions(*unpack_from(">HH", data, offset + 3)):
                break
            saw_frame = True
        if marker == 0xda and saw_frame and length >= 6:
            saw_scan = in_scan = True
        offset += length
    raise ValueError


def validate_webp(data: bytes) -> None:
    if (len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP"
            or unpack_from("<I", data, 4)[0] != len(data) - 8):
        raise ValueError
    offset = 12
    saw_image = animated = False
    while offset + 8 <= len(data):
        tag, length = unpack_from("<4sI", data, offset)
        start = offset + 8
        offset = start + length + (length % 2)
        if offset > len(data):
            raise ValueError
        if tag == b"VP8X" and length == 10 and start == 20:
            width = 1 + int.from_bytes(data[start + 4:start + 7], "little")
            height = 1 + int.from_bytes(data[start + 7:start + 10], "little")
            if not valid_dimensions(width, height):
                raise ValueError
            animated = bool(data[start] & 2)
        elif tag == b"VP8 " and length >= 10 and data[start + 3:start + 6] == b"\x9d\x01\x2a":
            width, height = unpack_from("<HH", data, start + 6)
            saw_image = valid_dimensions(width & 0x3fff, height & 0x3fff)
        elif tag == b"VP8L" and length >= 5 and data[start] == 0x2f:
            bits = unpack_from("<I", data, start + 1)[0]
            saw_image = valid_dimensions(1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff))
        elif tag == b"ANMF" and animated and length >= 24:
            saw_image = data[start + 16:start + 20] in {b"VP8 ", b"VP8L", b"ALPH"}
    if not saw_image or offset != len(data):
        raise ValueError


def validate_text(stream: BinaryIO) -> None:
    data = stream.read()
    if re.search(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", data):
        raise ValueError
    text = data.decode("utf-8-sig").lstrip()
    if not text or text.startswith("#!"):
        raise ValueError


def validate_file(stream: BinaryIO, display_name: str, size: int) -> ValidatedFile:
    name, extension = filename(display_name)
    try:
        stream.seek(0)
        if extension == "pdf":
            validate_pdf(stream, size)
        elif extension in OFFICE_PARTS:
            validate_office(stream, extension)
        elif extension == "png":
            validate_png(stream.read())
        elif extension in {"jpg", "jpeg"}:
            validate_jpeg(stream.read())
        elif extension == "webp":
            validate_webp(stream.read())
        else:
            validate_text(stream)
    except (ValueError, OSError, SyntaxError, KeyError, RuntimeError, NotImplementedError,
            BadZipFile, ParseError, DefusedXmlException):
        raise AppError(415, "invalid_content", "The file does not match its extension or uses unsupported content.") from None
    stream.seek(0)
    digest = sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    stream.seek(0)
    return ValidatedFile(name, extension, TYPES[extension], size, digest.hexdigest())
