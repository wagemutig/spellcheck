import time

import pytest
from fastapi.testclient import TestClient

import main
from jobs import JobStore, TooManyJobs

U = {"Cf-Access-Authenticated-User-Email": "teacher@example.org"}
O = {"Cf-Access-Authenticated-User-Email": "other@example.org"}


def test_given_user_with_two_running_jobs_when_creating_third_then_too_many():
    s = JobStore(per_user=2, total=5)
    s.create("a"); s.create("a")
    with pytest.raises(TooManyJobs):
        s.create("a")
    s.create("b")


def test_given_job_of_other_user_when_fetched_then_none():
    s = JobStore()
    j = s.create("a")
    assert s.get(j.id, "a") is j and s.get(j.id, "b") is None


def test_given_old_job_when_expired_then_it_is_gone():
    s = JobStore(ttl=600)
    j = s.create("a")
    j.created -= 601
    s.expire()
    assert s.get(j.id, "a") is None


def test_given_finished_job_when_result_taken_then_it_is_returned_once():
    s = JobStore()
    j = s.create("a")
    j.finish(200, "<p>ok</p>")
    assert s.take_result(j.id, "a") == (200, "<p>ok</p>")
    assert s.take_result(j.id, "a") is None


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(main, "lt_check", lambda text, lang, **k: [
        {"offset": 0, "length": 3, "message": "m", "replacements": ["Ich"], "kind": "spelling",
         "category": "Tippfehler", "rule": "R"}])
    monkeypatch.setattr(main, "ai_check", lambda text, lang, **k: None)


def wait_done(c, jid, headers):
    for _ in range(100):
        st = c.get(f"/check/status/{jid}", headers=headers).json()
        if st["done"]:
            return st
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_given_started_check_when_polled_then_stages_progress_and_result_is_served_once(fake):
    c = TestClient(main.app)
    r = c.post("/check/start", data={"text": "Ihc gehe.", "lang": "de-CH"}, headers=U)
    assert r.status_code == 200
    jid = r.json()["id"]
    st = wait_done(c, jid, U)
    assert st["error"] is None and st["percent"] == 100 and [s["state"] for s in st["steps"]][-1] == "done"
    page = c.get(f"/check/result/{jid}", headers=U)
    assert page.status_code == 200 and 'class="err spelling"' in page.text
    assert c.get(f"/check/result/{jid}", headers=U).status_code == 404


def test_given_other_user_when_polling_job_then_404(fake):
    c = TestClient(main.app)
    jid = c.post("/check/start", data={"text": "Ihc gehe.", "lang": "de-CH"}, headers=U).json()["id"]
    assert c.get(f"/check/status/{jid}", headers=O).status_code == 404
    assert c.get(f"/check/result/{jid}", headers=O).status_code == 404
    wait_done(c, jid, U)


def test_given_empty_input_when_started_then_job_reports_german_error(fake):
    c = TestClient(main.app)
    jid = c.post("/check/start", data={"lang": "de-CH"}, headers=U).json()["id"]
    st = wait_done(c, jid, U)
    assert "Bitte" in st["error"]


def test_given_status_when_running_then_eta_fields_are_present(fake):
    c = TestClient(main.app)
    jid = c.post("/check/start", data={"text": "Ihc gehe.", "lang": "de-CH"}, headers=U).json()["id"]
    st = c.get(f"/check/status/{jid}", headers=U).json()
    assert {"stage", "stage_label", "steps", "eta_seconds", "eta_label", "percent", "elapsed"} <= set(st)
    wait_done(c, jid, U)


def test_given_finished_check_when_recorded_then_estimate_is_stored(fake):
    main.STORE.query("DELETE FROM checks")
    c = TestClient(main.app)
    jid = c.post("/check/start", data={"text": "Ihc gehe.", "lang": "de-CH"}, headers=U).json()["id"]
    wait_done(c, jid, U)
    (est,) = main.STORE.query("SELECT est_total FROM checks")[0]
    assert est is not None and est >= 0
