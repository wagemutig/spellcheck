from fastapi.testclient import TestClient

import main
from changelog import newer_than, parse, render_md

MD = """# Änderungsprotokoll

Alle Änderungen.

## [1.2.0] – 2026-12-16
### Neu
- **Was ist neu**-Fenster
- Versionshistorie

## [1.1.0] – 2026-12-16
### Neu
- KI-Hinweise

## [1.0.0] – 2026-12-15
- Erste Version
"""


def test_given_changelog_when_parsed_then_versions_are_newest_first_with_dates():
    e = parse(MD)
    assert [x["version"] for x in e] == ["1.2.0", "1.1.0", "1.0.0"]
    assert e[0]["date"] == "2026-12-16"
    assert "Versionshistorie" in e[0]["html"] and "<strong>Was ist neu</strong>" in e[0]["html"]


def test_given_seen_version_when_filtering_then_only_newer_versions_are_returned():
    e = parse(MD)
    assert [x["version"] for x in newer_than(e, "1.0.0")] == ["1.2.0", "1.1.0"]
    assert newer_than(e, "1.2.0") == []


def test_given_first_visit_when_filtering_then_only_current_version_is_returned():
    assert [x["version"] for x in newer_than(parse(MD), None)] == ["1.2.0"]


def test_given_version_10_when_compared_then_numeric_not_lexical():
    e = parse("## [1.10.0] – x\n- a\n## [1.9.0] – x\n- b\n")
    assert [x["version"] for x in newer_than(e, "1.9.0")] == ["1.10.0"]


def test_given_markdown_with_html_when_rendered_then_it_is_escaped():
    assert "<script>" not in render_md("- <script>x</script>")


def test_given_app_when_version_requested_then_it_matches_version_file():
    r = TestClient(main.app).get("/version").json()
    assert r["version"] == main.VERSION and r["version"].count(".") == 2


def test_given_changelog_route_when_requested_then_history_page_is_shown():
    r = TestClient(main.app).get("/changelog")
    assert r.status_code == 200 and "Versionshistorie" in r.text and main.VERSION in r.text


def test_given_start_page_when_loaded_then_footer_and_splash_data_are_present():
    r = TestClient(main.app).get("/")
    assert f"Version {main.VERSION}" in r.text and 'href="/changelog"' in r.text
    assert 'id="whatsnew"' in r.text and 'id="release-notes"' in r.text
