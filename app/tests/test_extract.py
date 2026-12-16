import pytest

from extract import ExtractError, extract


def test_given_docx_with_paragraphs_and_table_when_extracted_then_all_text_is_returned(docx_file, sentence):
    res = extract(docx_file, "aufsatz.docx")
    assert "Erster Absatz." in res.text
    assert sentence in res.text
    assert "Zelle eins" in res.text and "Zelle zwei" in res.text
    assert res.ocr is False and res.kind == "docx"


def test_given_text_pdf_when_extracted_then_text_layer_is_used_without_ocr(text_pdf):
    res = extract(text_pdf, "doc.pdf")
    assert "Textdokument" in res.text
    assert res.ocr is False and res.kind == "pdf-text" and res.pages == 1


def test_given_scanned_pdf_when_extracted_then_page_is_ocred(scanned_pdf):
    res = extract(scanned_pdf, "scan.pdf")
    assert res.ocr is True and res.kind == "pdf-ocr"
    assert "Buch" in res.text


def test_given_photo_when_extracted_then_german_text_is_recognised(png_file):
    res = extract(png_file, "foto.PNG")
    assert res.ocr is True
    assert "Buch" in res.text and "gelesst" in res.text


def test_given_txt_file_when_extracted_then_content_is_decoded(tmp_path):
    p = tmp_path / "t.txt"
    p.write_bytes("Grüsse aus Zürich".encode("utf-8"))
    assert extract(p, "t.txt").text == "Grüsse aus Zürich"


def test_given_latin1_txt_when_extracted_then_umlauts_survive(tmp_path):
    p = tmp_path / "t.txt"
    p.write_bytes("Grüsse".encode("latin-1"))
    assert extract(p, "t.txt").text == "Grüsse"


def test_given_unsupported_type_when_extracted_then_german_error_is_raised(tmp_path):
    p = tmp_path / "x.zip"
    p.write_bytes(b"PK")
    with pytest.raises(ExtractError, match="Dateityp"):
        extract(p, "x.zip")


def test_given_pdf_with_too_many_pages_when_extracted_then_error_is_raised(text_pdf, monkeypatch):
    import extract as ex
    monkeypatch.setattr(ex, "MAX_PAGES", 0)
    with pytest.raises(ExtractError, match="Seiten"):
        extract(text_pdf, "doc.pdf")


def test_given_broken_docx_when_extracted_then_german_error_is_raised(tmp_path):
    p = tmp_path / "b.docx"
    p.write_bytes(b"not a zip")
    with pytest.raises(ExtractError):
        extract(p, "b.docx")
