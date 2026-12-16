import pytest
from fastapi.testclient import TestClient

import main

ADMIN = {"Cf-Access-Authenticated-User-Email": "admin@example.org"}
OTHER = {"Cf-Access-Authenticated-User-Email": "teacher@example.org"}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for t in ("findings", "texts", "checks"):
        main.STORE.query(f"DELETE FROM {t}")
    monkeypatch.setattr(main, "lt_check", lambda text, lang, **k: [
        {"offset": 0, "length": 3, "message": "m", "replacements": ["Ich"],
         "kind": "spelling", "category": "Tippfehler", "rule": "R"}])
    monkeypatch.setattr(main, "ai_check", lambda text, lang, **k: [])


def post(text="Ihc gehe.", headers=OTHER, **data):
    return TestClient(main.app).post("/check", data={"text": text, "lang": "de-CH", **data}, headers=headers)


def test_given_form_when_shown_then_consent_checkbox_is_off_by_default():
    r = TestClient(main.app).get("/")
    assert 'name="consent"' in r.text and 'name="consent" checked' not in r.text
    assert "90 Tage" in r.text


def test_given_check_without_consent_when_done_then_stats_stored_but_no_text():
    assert post().status_code == 200
    assert main.STORE.query("SELECT user, input_type FROM checks") == [("teacher@example.org", "paste")]
    assert main.STORE.query("SELECT flagged FROM findings") == [("Ihc",)]
    assert main.STORE.query("SELECT COUNT(*) FROM texts") == [(0,)]


def test_given_check_with_consent_when_done_then_text_is_stored():
    post(consent="on")
    assert main.STORE.query("SELECT text FROM texts") == [("Ihc gehe.",)]


def test_given_no_access_header_when_checked_then_user_is_lokal():
    post(headers={})
    assert main.STORE.query("SELECT user FROM checks") == [("lokal",)]


def test_given_admin_header_when_admin_opened_then_dashboard_is_shown():
    post()
    r = TestClient(main.app).get("/admin", headers=ADMIN)
    assert r.status_code == 200 and "Auswertung" in r.text and "teacher@example.org" in r.text


def test_given_non_admin_or_no_header_when_admin_opened_then_forbidden():
    assert TestClient(main.app).get("/admin", headers=OTHER).status_code == 403
    assert TestClient(main.app).get("/admin").status_code == 403
    assert TestClient(main.app).get("/admin/export/checks.csv", headers=OTHER).status_code == 403


def test_given_admin_when_exporting_then_csv_and_json_are_returned():
    post()
    c = TestClient(main.app)
    r = c.get("/admin/export/checks.csv", headers=ADMIN)
    assert r.status_code == 200 and r.text.splitlines()[0].startswith("id,") and "teacher@example.org" in r.text
    j = c.get("/admin/export/findings.json", headers=ADMIN).json()
    assert j[0]["flagged"] == "Ihc"
    assert c.get("/admin/export/nope.csv", headers=ADMIN).status_code == 404


def test_given_admin_when_deleting_user_then_their_data_is_gone():
    post()
    r = TestClient(main.app).post("/admin/delete-user", data={"user": "teacher@example.org"}, headers=ADMIN,
                                  follow_redirects=False)
    assert r.status_code == 303 and main.STORE.query("SELECT COUNT(*) FROM checks") == [(0,)]


def test_given_cross_site_origin_when_admin_post_then_rejected():
    post()
    r = TestClient(main.app).post("/admin/delete-user", data={"user": "teacher@example.org"},
                                  headers={**ADMIN, "Origin": "https://evil.example"})
    assert r.status_code == 403 and main.STORE.query("SELECT COUNT(*) FROM checks") == [(1,)]


def test_given_admin_when_deleting_stored_text_then_it_is_removed():
    post(consent="on")
    tid = main.STORE.query("SELECT id FROM texts")[0][0]
    TestClient(main.app).post(f"/admin/texts/{tid}/delete", headers=ADMIN, follow_redirects=False)
    assert main.STORE.query("SELECT COUNT(*) FROM texts") == [(0,)]


def test_given_typography_toggle_off_when_checked_then_it_is_recorded_off():
    post(typo_sent="1")
    assert main.STORE.query("SELECT typography FROM checks") == [(0,)]


def test_given_no_toggle_field_when_checked_then_typography_defaults_on():
    post()
    assert main.STORE.query("SELECT typography FROM checks") == [(1,)]
