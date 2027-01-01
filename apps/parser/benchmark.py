"""Reproduce the CPU lecture benchmark with generated documents."""
import argparse
from io import BytesIO
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches

LECTURES = [
    ("Heat transfer", "Conduction transfers thermal energy through molecular interactions.", "Q = k A dT / L"),
    ("Wave interference", "Constructive interference occurs when the phase difference is a whole cycle.", "v = f lambda"),
    ("Instrument response", "Calibration adjusts the reading to a known reference value.", "signal = gain x input"),
    ("Electrical power", "A resistor converts electrical energy into thermal energy.", "P = I^2 R"),
    ("Sampling", "A sampling interval is the time between successive measurements.", "f = 1 / T"),
    ("Titration", "At equivalence, the acid and base satisfy the stoichiometric ratio.", "C1 V1 = C2 V2"),
    ("Error propagation", "Independent uncertainties combine through their squared contributions.", "s^2 = a^2 + b^2"),
    ("Diffusion", "A concentration gradient drives transport across the membrane.", "J = -D dc / dx"),
    ("Population ecology", "Carrying capacity limits the long-run population of a habitat.", "dN/dt = r N"),
    ("Reaction kinetics", "A catalyst provides a pathway with a lower activation energy.", "v = k [A]"),
]
PARAGRAPHS = [
    "State all assumptions and give units before comparing the two measurements.",
    "Use the reading recorded after the system reaches a steady state.",
    "Repeat the measurement across three trials and compare the fitted slopes.",
    "When presenting the result, show the original values and the uncertainty interval.",
]


def pdf(path: Path):
    count = len(LECTURES)
    pages = " ".join(f"{4 + 2 * index} 0 R" for index in range(count))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {count} /Kids [{pages}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for index, (title, body, equation) in enumerate(LECTURES, 1):
        contents = 3 + 2 * index
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {contents} 0 R >>").encode())
        lines = [f"BT /F1 22 Tf 55 735 Td (Lecture {index}: {title}) Tj ET"]
        for y, line in zip((685, 650, 608, 567, 529, 482), [body, *PARAGRAPHS, equation], strict=True):
            lines.append(f"BT /F1 12 Tf 55 {y} Td ({line}) Tj ET")
        for y in (425, 399, 374, 349, 323):
            lines.append(f"0.8 w 55 {y} m 420 {y} l S")
        for x in (55, 170, 285, 420):
            lines.append(f"0.8 w {x} 425 m {x} 323 l S")
        readings = [("Trial", "Input", "Reading"), ("1", "15", "14.9"), ("2", "20", "20.2"), ("3", "25", "24.8")]
        for y, values in zip((408, 383, 358, 333), readings, strict=True):
            for x, value in zip((70, 185, 300), values, strict=True):
                lines.append(f"BT /F1 11 Tf {x} {y} Td ({value}) Tj ET")
        stream = "\n".join(lines).encode()
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, entry in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{number} 0 obj\n".encode() + entry + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    document.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    document.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(document)


def slides(path: Path):
    presentation = Presentation()
    figure = Image.new("RGB", (720, 130), "white")
    ImageDraw.Draw(figure).text((18, 44), "Laboratory measurements and uncertainty",
                                fill="black", font=ImageFont.load_default(size=30))
    data = BytesIO()
    figure.save(data, format="PNG")
    for subject, body, equation in LECTURES:
        introduction = presentation.slides.add_slide(presentation.slide_layouts[1])
        introduction.shapes.title.text = subject
        introduction.placeholders[1].text = f"{body}\n{equation}\n측정값과 오차 범위를 기록합니다."
        exercise = presentation.slides.add_slide(presentation.slide_layouts[5])
        exercise.shapes.title.text = f"{subject} lab data"
        exercise.shapes.add_picture(BytesIO(data.getvalue()), Inches(2), Inches(5.2), width=Inches(6))
        table = exercise.shapes.add_table(4, 2, Inches(2), Inches(2), Inches(6), Inches(3)).table
        for index, (trial, value) in enumerate((("Trial", "Reading"), ("A", "14.9"), ("B", "20.2"), ("C", "24.8"))):
            table.cell(index, 0).text, table.cell(index, 1).text = trial, value
    presentation.save(path)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("models", type=Path)
    cli.add_argument("--parser", type=Path, default=Path(__file__).with_name("parse.py"))
    args = cli.parse_args()
    with TemporaryDirectory(prefix="lockin-benchmark-") as directory:
        temp = Path(directory)
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LD_LIBRARY_PATH", "TESSDATA_PREFIX") if key in os.environ}
        env.update({key: "1" for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "OMP_NUM_THREADS",
                                          "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "OMP_THREAD_LIMIT")})
        for extension, generate, expected, locator in (
            ("pdf", pdf, len(LECTURES), "page"), ("pptx", slides, 2 * len(LECTURES), "slide"),
        ):
            source, output = temp / f"lectures.{extension}", temp / f"{extension}.json"
            generate(source)
            start = perf_counter()
            subprocess.run([sys.executable, "-I", str(args.parser.resolve()), str(source), str(output),
                            "--models", str(args.models.resolve())], env=env, check=True, timeout=120, cwd=temp)
            elapsed = round(perf_counter() - start, 3)
            parsed = json.loads(output.read_text())
            blocks = parsed["blocks"]
            covered = {row["locator"]["start"] for row in blocks if row["locator"]["kind"] == locator}
            assert covered == set(range(1, expected + 1)), covered
            assert any("Heat transfer" in row["text"] for row in blocks)
            assert any("Reaction kinetics" in row["text"] for row in blocks)
            print(json.dumps({"format": extension, "pages_or_slides": expected, "elapsed_s": elapsed,
                              "blocks": len(blocks), "tables": sum(row["kind"] == "table" for row in blocks),
                              "warnings": parsed["warnings"]}), flush=True)


if __name__ == "__main__":
    main()
