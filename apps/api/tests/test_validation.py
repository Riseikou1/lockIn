import base64
from binascii import crc32
from io import BytesIO
from struct import pack
from zipfile import ZipFile
from zlib import compress

import pytest

from ai_buddy.errors import AppError
from ai_buddy.validation import TYPES, filename, validate_file


def office(name, extra=None):
    part = "word/document.xml" if name == "docx" else "ppt/presentation.xml"
    manifest = (f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                f'<Override PartName="/{part}" ContentType="{TYPES[name]}.main+xml"/></Types>')
    output = BytesIO()
    with ZipFile(output, "w") as package:
        package.writestr("[Content_Types].xml", manifest)
        package.writestr("_rels/.rels", "<Relationships/>")
        package.writestr(part, "<Document/>")
        if extra:
            package.writestr(extra, "embedded")
    return output.getvalue()


def png():
    def chunk(tag, data):
        return pack(">I", len(data)) + tag + data + pack(">I", crc32(tag + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b""))


PDF_BODY = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
PDF = PDF_BODY + (f"xref\n0 2\n0000000000 65535 f \n0000000009 00000 n \ntrailer\n<< /Size 2 /Root 1 0 R >>\nstartxref\n{len(PDF_BODY)}\n%%EOF\n").encode()
JPEG = base64.b64decode('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAF//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABBQJ//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAwEBPwF//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAgEBPwF//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAGPwJ//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPyF//9oADAMBAAIAAwAAABD/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/EB//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/EB//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/EB//2Q==')
WEBP = base64.b64decode('UklGRiQAAABXRUJQVlA4IBgAAAAwAQCdASoBAAEAAgA0JaQAA3AA/vuUAAA=')


@pytest.mark.parametrize(("extension", "data"), [("txt", b"Study notes\n"), ("md", b"# Week 1"), ("pdf", PDF),
    ("docx", office("docx")), ("pptx", office("pptx")), ("png", png()), ("jpg", JPEG), ("jpeg", JPEG), ("webp", WEBP)])
def test_supported_files(extension, data):
    result = validate_file(BytesIO(data), f"Lecture.{extension}", len(data))
    assert result.media_type == TYPES[extension]
    assert len(result.digest) == 64


@pytest.mark.parametrize("name", ["../lecture.pdf", "week\\lecture.pdf", "/notes.txt", "lecture\x00.pdf", "flip\u202e.pdf", ".hidden.pdf"])
def test_filename_paths_and_controls(name):
    with pytest.raises(AppError, match="without paths"):
        filename(name)


@pytest.mark.parametrize(("name", "data"), [("bad.exe", b"MZ"), ("bad.pdf", b"%PDF-1.4\nFake"), ("bad.png", png()[:-2]),
    ("bad.jpg", JPEG[:-4]), ("bad.webp", WEBP[:-4]), ("bad.md", b"\x7fELF"), ("bad.txt", b"#!/bin/bash\necho hi"),
    ("bad.docx", office("docx", "../escape")), ("bad.pptx", office("pptx", "ppt/activeX/a.xml")),
    ("bad.docx", office("pptx"))])
def test_bad_content(name, data):
    with pytest.raises(AppError) as error:
        validate_file(BytesIO(data), name, len(data))
    assert error.value.status == 415


def test_rename_normalizes_and_preserves_extension():
    assert filename("  Re\u0301sume\u0301.PDF  ", "pdf") == ("Résumé.PDF", "pdf")
    with pytest.raises(AppError) as error:
        filename("Résumé.png", "pdf")
    assert error.value.code == "extension_changed"
