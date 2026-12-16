import json

import httpx
import pytest

from llm import LLMConfig, LLMUnavailable, llm_check, locate, merge, parse_findings

CFG = LLMConfig(url="http://llm", key="k", model="m")


def reply(findings):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(findings, ensure_ascii=False)}}]})


def test_given_plain_json_when_parsed_then_findings_are_returned():
    out = parse_findings('[{"fehler": "am PHZH", "korrektur": "an der PHZH", "erklaerung": "Artikel", "art": "grammatik"}]')
    assert out[0]["fehler"] == "am PHZH"


def test_given_json_in_code_fence_with_chatter_when_parsed_then_list_is_extracted():
    out = parse_findings('Hier:\n```json\n[{"fehler": "a", "korrektur": "b"}]\n```\nFertig.')
    assert out == [{"fehler": "a", "korrektur": "b"}]


def test_given_object_wrapper_when_parsed_then_inner_list_is_used():
    assert parse_findings('{"fehler": [{"fehler": "a", "korrektur": "b"}]}')[0]["korrektur"] == "b"


def test_given_garbage_when_parsed_then_empty_list():
    assert parse_findings("Keine Fehler gefunden.") == []


def test_given_finding_when_located_then_offset_is_global_and_kind_is_ai():
    chunk = "Ich studiere am PHZH."
    m = locate(chunk, 100, [{"fehler": "am PHZH", "korrektur": "an der PHZH", "erklaerung": "Artikel", "art": "grammatik"}])
    assert m == [{"offset": 100 + 13, "length": 7, "message": "Artikel", "replacements": ["an der PHZH"],
                  "kind": "ai", "category": "KI-Hinweis (grammatik)", "rule": "LLM"}]


def test_given_unknown_substring_or_noop_correction_when_located_then_it_is_skipped():
    chunk = "Alles korrekt hier."
    assert locate(chunk, 0, [{"fehler": "erfunden", "korrektur": "x"},
                             {"fehler": "korrekt", "korrektur": "korrekt"},
                             {"fehler": "", "korrektur": "x"}]) == []


def test_given_repeated_error_when_located_then_each_occurrence_is_used_once():
    chunk = "das Haus das ich sah, das Haus"
    m = locate(chunk, 0, [{"fehler": "das Haus", "korrektur": "A"}, {"fehler": "das Haus", "korrektur": "B"}])
    assert [x["offset"] for x in m] == [0, 22]


def test_given_ai_hit_overlapping_lt_hit_when_merged_then_lt_position_wins_and_suggestion_is_added():
    lt = [{"offset": 10, "length": 5, "replacements": ["x"], "kind": "spelling", "message": "LT"}]
    ai = [{"offset": 12, "length": 6, "replacements": ["y"], "kind": "ai", "message": "KI"},
          {"offset": 30, "length": 3, "replacements": ["z"], "kind": "ai", "message": "KI2"}]
    out = merge(lt, ai)
    assert len(out) == 2
    assert out[0]["replacements"] == ["x", "y"] and out[0]["kind"] == "spelling" and out[0]["also_ai"] is True
    assert out[1]["offset"] == 30


def test_given_text_when_checked_then_model_gets_german_prompt_temperature_zero_and_findings_map():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        seen["auth"] = request.headers["authorization"]
        return reply([{"fehler": "am PHZH", "korrektur": "an der PHZH", "erklaerung": "Artikel", "art": "grammatik"}])

    text = "Ich studiere am PHZH."
    out = llm_check(text, "de-CH", client=httpx.Client(transport=httpx.MockTransport(handler)), cfg=CFG)
    assert seen["temperature"] == 0 and seen["model"] == "m" and seen["auth"] == "Bearer k"
    assert "Schweiz" in seen["messages"][0]["content"]
    assert text in seen["messages"][1]["content"]
    assert text[out[0]["offset"]:out[0]["offset"] + out[0]["length"]] == "am PHZH"


def test_given_server_error_when_checked_then_llm_unavailable():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(LLMUnavailable):
        llm_check("Hallo", "de-CH", client=c, cfg=CFG)


def test_given_connection_error_when_checked_then_llm_unavailable():
    def boom(r):
        raise httpx.ConnectError("down")
    with pytest.raises(LLMUnavailable):
        llm_check("Hallo", "de-CH", client=httpx.Client(transport=httpx.MockTransport(boom)), cfg=CFG)


def test_given_missing_key_when_config_loaded_then_llm_disabled(monkeypatch):
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    assert LLMConfig.from_env() is None


def test_given_de_ch_when_llm_suggests_german_quotes_or_eszett_then_finding_is_dropped():
    def handler(request):
        return reply([{"fehler": "gross", "korrektur": "groß"}, {"fehler": "Hallo", "korrektur": "„Hallo“"},
                      {"fehler": "das du", "korrektur": "dass du"}])
    out = llm_check("Hallo, gross, das du.", "de-CH", client=httpx.Client(transport=httpx.MockTransport(handler)), cfg=CFG)
    assert [o["replacements"] for o in out] == [["dass du"]]


def test_given_prompt_when_built_then_llm_is_told_to_ignore_typography():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return reply([])
    llm_check("Text", "de-CH", client=httpx.Client(transport=httpx.MockTransport(handler)), cfg=CFG)
    assert "Typografie" in seen["messages"][0]["content"]
