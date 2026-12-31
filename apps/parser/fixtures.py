"""Generate tiny original documents for the parser test suite."""
import sys
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation

STATEMENT = "Basalt cools quickly after lava reaches the surface."
KOREAN = "한국어 수업 자료입니다."


def native_pdf(path: Path):
    stream = f"BT /F1 18 Tf 60 715 Td ({STATEMENT}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    content = b"%PDF-1.4\n"
    positions = []
    for number, obj in enumerate(objects, 1):
        positions.append(len(content))
        content += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(content)
    content += b"xref\n0 6\n0000000000 65535 f \n"
    content += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in positions)
    content += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(content)


def generate(directory: Path, font_path: str):
    directory.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (1450, 760), "white")
    font = ImageFont.truetype(font_path, 49)
    draw = ImageDraw.Draw(image)
    draw.text((66, 100), STATEMENT, font=font, fill="black")
    draw.text((66, 215), KOREAN, font=font, fill="black")
    for extension in ("png", "jpeg", "webp"):
        image.save(directory / f"scan.{extension}")
    image.save(directory / "scanned.pdf", resolution=175)
    native_pdf(directory / "native.pdf")
    document = Document()
    document.add_heading("Igneous rocks", 0)
    document.add_paragraph(STATEMENT)
    document.add_paragraph(KOREAN)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Rock"
    table.cell(0, 1).text = "Cooling rate"
    table.cell(1, 0).text = "Basalt"
    table.cell(1, 1).text = "Fast"
    equation = parse_xml('<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x=2</m:t></m:r></m:oMath>')
    document.add_paragraph()._p.append(equation)
    document.add_picture(str(directory / "scan.png"))
    document.save(directory / "notes.docx")
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Igneous rocks"
    slide.placeholders[1].text = f"{STATEMENT}\n{KOREAN}"
    second = presentation.slides.add_slide(presentation.slide_layouts[1])
    second.shapes.title.text = "Second slide"
    second.placeholders[1].text = "Granite cools slowly underground."
    presentation.save(directory / "lecture.pptx")
    (directory / "notes.txt").write_text(f"{STATEMENT}\n\n{KOREAN}", encoding="utf-8")
    (directory / "notes.md").write_text(f"# Igneous rocks\n\n{STATEMENT}\n\n{KOREAN}", encoding="utf-8")
    (directory / "broken.pdf").write_bytes(b"%PDF-1.4 Corrupt fixture")
    Image.new("RGB", (400, 400), "white").save(directory / "blank.png")


if __name__ == "__main__":
    generate(Path(sys.argv[1]), sys.argv[2])
