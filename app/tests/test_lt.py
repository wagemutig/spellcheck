import httpx
import pytest

from lt import chunk_text, check


def test_given_short_text_when_chunked_then_single_chunk_at_offset_zero():
    assert chunk_text("Hallo Welt", 100) == [(0, "Hallo Welt")]


def test_given_long_text_when_chunked_then_chunks_respect_limit_and_rebuild_original():
    text = "\n".join(f"Absatz Nummer {i} mit etwas Text." for i in range(500))
    chunks = chunk_text(text, 1000)
    assert all(len(c) <= 1000 for _, c in chunks)
    assert "".join(c for _, c in chunks) == text
    for off, c in chunks:
        assert text[off:off + len(c)] == c


def test_given_text_without_newlines_when_chunked_then_it_splits_on_spaces():
    text = "wort " * 1000
    chunks = chunk_text(text, 300)
    assert all(len(c) <= 300 for _, c in chunks)
    assert "".join(c for _, c in chunks) == text


def test_given_multiple_chunks_when_checked_then_offsets_are_global():
    calls = []

    def handler(request):
        form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
        calls.append(form)
        return httpx.Response(200, json={"matches": [{
            "message": "Möglicher Tippfehler", "offset": 0, "length": 4,
            "replacements": [{"value": "Test"}], "rule": {"id": "R", "issueType": "misspelling",
                                                          "category": {"id": "TYPOS", "name": "Tippfehler"}},
        }]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    text = "Tset eins.\nTset zwei."
    matches = check(text, "de-CH", client=client, url="http://lt", limit=12)
    assert len(calls) == 2
    assert [m["offset"] for m in matches] == [0, 11]
    assert matches[0]["kind"] == "spelling"
    assert matches[0]["replacements"] == ["Test"]
    assert all(c["language"] == "de-CH" for c in calls)


def test_given_grammar_rule_when_checked_then_kind_is_grammar():
    def handler(request):
        return httpx.Response(200, json={"matches": [{
            "message": "Grammatik", "offset": 0, "length": 3, "replacements": [],
            "rule": {"id": "G", "issueType": "grammar", "category": {"id": "GRAMMAR", "name": "Grammatik"}},
        }]})
    m = check("Der Hund", "de-DE", client=httpx.Client(transport=httpx.MockTransport(handler)), url="http://lt")
    assert m[0]["kind"] == "grammar"


def test_given_unsupported_language_when_checked_then_value_error():
    with pytest.raises(ValueError):
        check("x", "en-US", client=httpx.Client(), url="http://lt")


def test_given_typography_off_when_checked_then_lt_typography_is_disabled():
    seen = []

    def handler(request):
        seen.append(request.content.decode())
        return httpx.Response(200, json={"matches": []})
    check("Text", "de-CH", client=httpx.Client(transport=httpx.MockTransport(handler)), url="http://lt", typography=False)
    assert "disabledCategories=TYPOGRAPHY" in seen[0]


def test_given_typography_category_when_checked_then_kind_is_typo():
    def handler(request):
        return httpx.Response(200, json={"matches": [{"message": "m", "offset": 0, "length": 1, "replacements": [],
            "rule": {"id": "WHITESPACE_RULE", "issueType": "whitespace", "category": {"id": "TYPOGRAPHY", "name": "T"}}}]})
    m = check("a  b", "de-CH", client=httpx.Client(transport=httpx.MockTransport(handler)), url="http://lt")
    assert m[0]["kind"] == "typo"
