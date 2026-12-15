import httpx
from fastapi.testclient import TestClient

import main


def fake_check(text, lang, **kw):
    i = text.find("gelesst")
    return [{"offset": i, "length": 7, "message": "Tippfehler", "replacements": ["gelesen"],
             "kind": "spelling", "category": "Tippfehler", "rule": "R"}] if i >= 0 else []


def test_given_root_when_requested_then_german_form_is_shown():
    r = TestClient(main.app).get("/")
    assert r.status_code == 200 and "Rechtschreibprüfung" in r.text


def test_given_health_endpoint_when_requested_then_ok():
    assert TestClient(main.app).get("/healthz").json()["status"] == "ok"


def test_given_pasted_text_when_checked_then_error_is_highlighted(monkeypatch, sentence):
    monkeypatch.setattr(main, "lt_check", fake_check)
    r = TestClient(main.app).post("/check", data={"text": sentence, "lang": "de-CH"})
    assert r.status_code == 200
    assert 'class="err spelling"' in r.text and "gelesen" in r.text
    assert "Bericht herunterladen" in r.text


def test_given_uploaded_docx_when_checked_then_its_text_is_checked(monkeypatch, docx_file):
    monkeypatch.setattr(main, "lt_check", fake_check)
    with open(docx_file, "rb") as f:
        r = TestClient(main.app).post("/check", data={"lang": "de-DE"}, files={"file": ("a.docx", f)})
    assert r.status_code == 200 and "gelesen" in r.text


def test_given_no_input_when_checked_then_friendly_error():
    r = TestClient(main.app).post("/check", data={"lang": "de-CH"})
    assert r.status_code == 400 and "Bitte" in r.text


def test_given_oversized_upload_when_checked_then_rejected(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 10)
    r = TestClient(main.app).post("/check", data={"lang": "de-CH"}, files={"file": ("a.txt", b"x" * 100)})
    assert r.status_code == 413 and "MB" in r.text


def test_given_languagetool_down_when_checked_then_friendly_error(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(main, "lt_check", boom)
    r = TestClient(main.app).post("/check", data={"text": "Hallo", "lang": "de-CH"})
    assert r.status_code == 503 and "nicht erreichbar" in r.text


def test_given_html_in_text_when_rendered_then_it_is_escaped(monkeypatch):
    monkeypatch.setattr(main, "lt_check", lambda *a, **k: [])
    r = TestClient(main.app).post("/check", data={"text": "<script>alert(1)</script>", "lang": "de-CH"})
    assert "<script>alert(1)</script>" not in r.text
