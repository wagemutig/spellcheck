from datetime import datetime, timedelta, timezone

from store import Store, context, finding_rows

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)


def mk(tmp_path):
    return Store(str(tmp_path / "a.db"))


def check_row(**kw):
    row = dict(user="a@example.org", version="1.3.0", lang="de-CH", input_type="paste", pages=None,
               chars=20, words=4, t_extract=0.0, t_lt=0.1, t_llm=0.2, t_total=0.3, llm_ok=1,
               n_lt=1, n_ki=1, n_both=0, n_spelling=1, n_grammar=0, n_style=0, n_ai=1)
    row.update(kw)
    return row


def test_given_text_when_context_taken_then_max_five_words_each_side():
    t = "eins zwei drei vier fünf sechs FEHLER sieben acht neun zehn elf zwölf"
    i = t.find("FEHLER")
    assert context(t, i, i + 6) == ("zwei drei vier fünf sechs", "sieben acht neun zehn elf")


def test_given_matches_when_rows_built_then_source_and_overlap_are_marked():
    text = "Ich studiere am PHZH und Tset."
    m = [{"offset": 13, "length": 7, "kind": "ai", "rule": "LLM", "category": "KI-Hinweis",
          "replacements": ["an der PHZH"], "message": "x"},
         {"offset": 25, "length": 4, "kind": "spelling", "rule": "R", "category": "Tippfehler",
          "replacements": ["Test", "KI"], "message": "y", "also_ai": True}]
    rows = finding_rows(text, m)
    assert rows[0]["source"] == "ki" and rows[0]["flagged"] == "am PHZH" and rows[0]["suggestion"] == "an der PHZH"
    assert rows[1]["source"] == "both" and rows[1]["before"].endswith("PHZH und")


def test_given_check_when_recorded_then_check_and_findings_are_stored(tmp_path):
    s = mk(tmp_path)
    cid = s.record(check_row(), [{"source": "lt", "rule": "R", "category": "c", "kind": "spelling",
                                 "flagged": "Tset", "before": "ein", "after": "", "suggestion": "Test"}], now=NOW)
    assert s.query("SELECT user, input_type FROM checks WHERE id=?", (cid,)) == [("a@example.org", "paste")]
    assert s.query("SELECT flagged FROM findings WHERE check_id=?", (cid,)) == [("Tset",)]
    assert s.query("SELECT COUNT(*) FROM texts") == [(0,)]


def test_given_consent_when_recorded_then_full_text_is_stored(tmp_path):
    s = mk(tmp_path)
    cid = s.record(check_row(), [], text="Ganzer Text.", now=NOW)
    assert s.query("SELECT text FROM texts WHERE check_id=?", (cid,)) == [("Ganzer Text.",)]


def test_given_old_rows_when_purged_then_details_after_90_and_stats_after_365_days_go(tmp_path):
    s = mk(tmp_path)
    old = s.record(check_row(), [{"source": "lt", "rule": "", "category": "", "kind": "", "flagged": "x",
                                  "before": "", "after": "", "suggestion": ""}], text="t", now=NOW - timedelta(days=100))
    ancient = s.record(check_row(), [], now=NOW - timedelta(days=400))
    fresh = s.record(check_row(), [], text="neu", now=NOW)
    s.purge(detail_days=90, stats_days=365, now=NOW)
    assert {r[0] for r in s.query("SELECT id FROM checks")} == {old, fresh}
    assert s.query("SELECT COUNT(*) FROM findings") == [(0,)]
    assert s.query("SELECT text FROM texts") == [("neu",)]
    assert ancient not in {r[0] for r in s.query("SELECT id FROM checks")}


def test_given_user_when_deleted_then_all_their_rows_go(tmp_path):
    s = mk(tmp_path)
    s.record(check_row(user="x@example.org"), [{"source": "lt", "rule": "", "category": "", "kind": "",
                                               "flagged": "x", "before": "", "after": "", "suggestion": ""}],
             text="t", now=NOW)
    s.record(check_row(user="y@example.org"), [], now=NOW)
    assert s.delete_user("x@example.org") == 1
    assert s.query("SELECT DISTINCT user FROM checks") == [("y@example.org",)]
    assert s.query("SELECT COUNT(*) FROM findings") == [(0,)] and s.query("SELECT COUNT(*) FROM texts") == [(0,)]


def test_given_table_when_exported_then_header_and_rows_come_back(tmp_path):
    s = mk(tmp_path)
    s.record(check_row(), [], now=NOW)
    cols, rows = s.export("checks")
    assert "user" in cols and len(rows) == 1


def test_given_unknown_table_when_exported_then_value_error(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        mk(tmp_path).export("sqlite_master")
