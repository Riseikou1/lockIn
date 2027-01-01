from pathlib import Path

from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
import pytest

from ai_buddy.knowledge.extract import image, read


@pytest.mark.parametrize("extension", ["txt", "md", "docx", "pptx", "pdf", "png", "jpg", "jpeg", "webp"])
def test_formats_and_source_locations(tmp_path, extension):
    path = tmp_path / f"source.{extension}"
    if extension in {"txt", "md"}:
        path.write_text("# Week 1\nBilingual 한국어 source.", encoding="utf-8")
        locator = "section"
    elif extension == "docx":
        doc = Document()
        doc.add_heading("Lecture", 1)
        doc.add_paragraph("Bilingual 한국어 source.")
        doc.add_table(1, 1).cell(0, 0).text = "Table contents"
        doc.save(path)
        locator = "section"
    elif extension == "pptx":
        doc = Presentation()
        slide = doc.slides.add_slide(doc.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(2)).text = "Bilingual 한국어 source."
        doc.save(path)
        locator = "slide"
    elif extension == "pdf":
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        doc = PdfWriter()
        page = doc.add_blank_page(300, 400)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 5 25 Td (Bilingual source.) Tj ET")
        page[NameObject("/Contents")] = doc._add_object(stream)
        doc.write(path)
        locator = "page"
        image(path, "pdf", 1, tmp_path / "render.jpg")
    else:
        Image.new("RGB", (30, 20), "purple").save(path)
        path_out = tmp_path / "render.jpg"
        image(path, extension, 1, path_out)
        assert path_out.stat().st_size > 0
        result = read(path, extension, 1)
        assert result["units"][0]["blocks"] == []
        assert result["units"][0]["warnings"] == ["visual_content_omitted"]
        return
    result = read(path, extension, 1)
    blocks = result["units"][0]["blocks"]
    assert any("Bilingual" in block["text"] for block in blocks)
    assert all(block["locator"]["kind"] == locator and block["locator"]["start"] == 1 for block in blocks)


def test_pdf_batching_page_cap_and_empty_scan(tmp_path):
    source = Path(tmp_path) / "pages.pdf"
    pdf = PdfWriter()
    for _ in range(7):
        pdf.add_blank_page(320, 430)
    pdf.write(source)
    first, second = read(source, "pdf", 1), read(source, "pdf", 5)
    assert [unit["ordinal"] for unit in first["units"]] == [1, 2, 3, 4]
    assert [unit["ordinal"] for unit in second["units"]] == [5, 6, 7]
    assert first["units"][0]["warnings"] == ["pdf_text_only", "visual_content_omitted"]
    for _ in range(54):
        pdf.add_blank_page(320, 430)
    pdf.write(source)
    assert read(source, "pdf", 1) == {"error": "page_limit"}
