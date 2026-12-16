import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import os
import tempfile

# analytics DB for tests (main.py opens it at import time)
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(prefix="sc-test-"), "t.db"))
os.environ.setdefault("ADMIN_EMAILS", "admin@example.org")

import shutil
import subprocess

import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont

SENTENCE = "Ich habe das Buch gelesst und es war sehr intresant."


def _font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def render_text_png(path, text=SENTENCE, size=(2000, 400)):
    img = Image.new("RGB", size, "white")
    ImageDraw.Draw(img).text((60, 150), text, fill="black", font=_font(48))
    img.save(path)
    return path


@pytest.fixture
def sentence():
    return SENTENCE


@pytest.fixture
def docx_file(tmp_path):
    d = Document()
    d.add_paragraph("Erster Absatz.")
    d.add_paragraph(SENTENCE)
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Zelle eins"
    t.cell(0, 1).text = "Zelle zwei"
    p = tmp_path / "a.docx"
    d.save(p)
    return p


@pytest.fixture
def png_file(tmp_path):
    return render_text_png(tmp_path / "photo.png")


@pytest.fixture
def scanned_pdf(tmp_path, png_file):
    p = tmp_path / "scan.pdf"
    Image.open(png_file).convert("RGB").save(p, resolution=200)
    return p


@pytest.fixture
def text_pdf(tmp_path):
    return write_text_pdf(tmp_path / "text.pdf")


def write_text_pdf(p, line="Das ist ein Textdokument mit genug Zeichen."):
    """Minimal PDF with a real text layer (hand-written PDF syntax, ASCII only)."""
    content = b"BT /F1 14 Tf 50 750 Td (" + line.encode("ascii") + b") Tj ET"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    Path(p).write_bytes(out)
    return p
