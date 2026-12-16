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


def test_given_llm_finding_when_checked_then_ki_hinweis_is_shown(monkeypatch):
    monkeypatch.setattr(main, "lt_check", lambda *a, **k: [])
    monkeypatch.setattr(main, "ai_check", lambda text, lang: [
        {"offset": text.find("am PHZH"), "length": 7, "message": "Artikel", "replacements": ["an der PHZH"],
         "kind": "ai", "category": "KI-Hinweis", "rule": "LLM"}])
    r = TestClient(main.app).post("/check", data={"text": "Ich studiere am PHZH.", "lang": "de-CH"})
    assert 'class="err ai"' in r.text and "KI-Hinweis" in r.text and "an der PHZH" in r.text


def test_given_llm_down_when_checked_then_lt_results_and_notice_are_shown(monkeypatch):
    from llm import LLMUnavailable

    def down(*a, **k):
        raise LLMUnavailable()
    monkeypatch.setattr(main, "lt_check", fake_check)
    monkeypatch.setattr(main, "ai_check", down)
    r = TestClient(main.app).post("/check", data={"text": "Ich habe gelesst.", "lang": "de-CH"})
    assert r.status_code == 200 and "gelesen" in r.text
    assert "KI-Prüfung momentan nicht verfügbar" in r.text


def test_given_typography_on_when_checked_then_swiss_quote_hint_is_shown(monkeypatch):
    monkeypatch.setattr(main, "lt_check", lambda *a, **k: [])
    r = TestClient(main.app).post("/check", data={"text": 'Er sagte: "Hallo".', "lang": "de-CH", "typo": "on", "typo_sent": "1"})
    assert 'class="err typo"' in r.text and "Typografie" in r.text


def test_given_typography_off_when_checked_then_no_typography_hints(monkeypatch):
    seen = {}

    def lt(text, lang, **k):
        seen.update(k)
        return [{"offset": 0, "length": 2, "kind": "typo", "rule": "WHITESPACE_RULE", "replacements": [" "],
                 "message": "m", "category": "Typografie"}]
    monkeypatch.setattr(main, "lt_check", lt)
    r = TestClient(main.app).post("/check", data={"text": 'Er sagte: "Hallo".', "lang": "de-CH", "typo_sent": "1"})
    assert seen["typography"] is False and 'class="err typo"' not in r.text


def test_given_form_when_shown_then_typography_toggle_is_on_by_default():
    r = TestClient(main.app).get("/")
    assert 'name="typo" checked' in r.text and "Typografie prüfen (Schweizer Regeln)" in r.text


def test_given_issue_list_when_rendered_then_swiss_quotes_are_used(monkeypatch, sentence):
    monkeypatch.setattr(main, "lt_check", fake_check)
    r = TestClient(main.app).post("/check", data={"text": sentence, "lang": "de-CH"})
    assert "«gelesst»" in r.text and "„gelesst“" not in r.text
