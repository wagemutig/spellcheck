"""Text extraction from uploaded files. All work happens in the caller's temp dir."""
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

MAX_PAGES = 30
MIN_PAGE_CHARS = 30
OCR_TIMEOUT = 120
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff"}


class ExtractError(Exception):
    """Error with a user-facing German message."""


@dataclass
class ExtractResult:
    text: str
    ocr: bool
    kind: str = ""      # docx | pdf-text | pdf-ocr | image | txt
    pages: int | None = None


def _run(cmd, timeout=OCR_TIMEOUT):
    try:
        return subprocess.run(cmd, capture_output=True, check=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        raise ExtractError("Die Verarbeitung hat zu lange gedauert. Bitte eine kleinere Datei versuchen.")
    except subprocess.CalledProcessError:
        raise ExtractError("Die Datei konnte nicht gelesen werden. Ist sie beschädigt?")


def _ocr(image_path: Path) -> str:
    return _run(["tesseract", str(image_path), "-", "-l", "deu", "--psm", "3"]).decode("utf-8", "replace")


def extract_docx(path: Path) -> str:
    from docx import Document
    try:
        doc = Document(str(path))
    except Exception:
        raise ExtractError("Das Word-Dokument konnte nicht gelesen werden. Bitte als .docx speichern.")
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            seen = []
            for cell in row.cells:
                if cell.text not in seen:  # merged cells repeat
                    seen.append(cell.text)
            parts.extend(seen)
    return "\n".join(parts).strip()


def _pdf_pages(path: Path) -> int:
    out = _run(["pdfinfo", str(path)], timeout=30).decode("utf-8", "replace")
    for line in out.splitlines():
        if line.startswith("Pages:"):
            return int(line.split()[1])
    raise ExtractError("Das PDF konnte nicht gelesen werden.")


def extract_pdf(path: Path, on_page=None) -> ExtractResult:
    pages = _pdf_pages(path)
    if pages > MAX_PAGES:
        raise ExtractError(f"Das PDF hat {pages} Seiten – erlaubt sind höchstens {MAX_PAGES} Seiten.")
    texts, used_ocr = [], False
    if on_page:
        on_page(0, pages, None)
    for n in range(1, pages + 1):
        page_ocr = False
        txt = _run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", str(n), "-l", str(n), str(path), "-"],
                   timeout=30).decode("utf-8", "replace")
        if len(txt.strip()) < MIN_PAGE_CHARS:
            prefix = path.parent / f"page{n}"
            _run(["pdftoppm", "-r", "300", "-gray", "-png", "-f", str(n), "-l", str(n), "-singlefile",
                  str(path), str(prefix)])
            txt = _ocr(prefix.with_suffix(".png"))
            used_ocr = page_ocr = True
        texts.append(txt.strip())
        if on_page:
            on_page(n, pages, page_ocr)
    return ExtractResult("\n\n".join(t for t in texts if t), used_ocr, "pdf-ocr" if used_ocr else "pdf-text", pages)


def extract_image(path: Path) -> str:
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img).convert("L")
    except Exception:
        raise ExtractError("Das Bild konnte nicht geöffnet werden.")
    # upscale small photos a bit; tesseract likes ~300 dpi text height
    if max(img.size) < 1500:
        f = 1500 / max(img.size)
        img = img.resize((int(img.width * f), int(img.height * f)), Image.LANCZOS)
    out = path.parent / "ocr_input.png"
    img.save(out)
    return _ocr(out)


def extract_txt(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def extract(path: Path, filename: str, on_page=None) -> ExtractResult:
    ext = Path(filename).suffix.lower()
    if ext == ".docx":
        return ExtractResult(extract_docx(path), False, "docx")
    if ext == ".pdf":
        return extract_pdf(path, on_page)
    if ext in IMAGE_EXT:
        return ExtractResult(extract_image(path).strip(), True, "image", 1)
    if ext in {".txt", ".md"}:
        return ExtractResult(extract_txt(path), False, "txt")
    raise ExtractError("Dieser Dateityp wird nicht unterstützt. Erlaubt: PDF, DOCX, TXT, JPG, PNG, HEIC.")
