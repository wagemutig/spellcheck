"""Second pass by a language model (LiteLLM, OpenAI-compatible) for errors rule checkers miss."""
import json
import os
import re
from dataclasses import dataclass

import httpx

from lt import chunk_text

CHUNK_CHARS = 15000  # ~2500 words
TIMEOUT = 90

REGION = {"de-CH": "Schweiz (Schweizer Rechtschreibung: immer «ss», nie «ß»)",
          "de-DE": "Deutschland", "de-AT": "Österreich"}

SYSTEM = """Du bist ein sorgfältiger Lektor für Deutsch ({region}). Du prüfst Arbeiten von Studierenden.
Finde nur echte Fehler, besonders solche, die ein Regelprüfprogramm übersieht:
- falsche Präpositionen oder Artikel (z. B. «am PHZH» statt «an der PHZH»), falsche Fälle (z. B. «wegen dem» statt «wegen des»)
- das/dass, seid/seit, wider/wieder, als/wie, Gross-/Kleinschreibung (auch nominalisierte Verben),
  Getrennt-/Zusammenschreibung, fehlende Kommas (z. B. vor «dass»), Konjunktiv, Rechtschreibung, falsche Wortwahl.
Regeln:
- "korrektur" ersetzt genau die Zeichenfolge "fehler" (gleicher Ausschnitt, korrigiert), z. B.
  {{"fehler": "am PHZH", "korrektur": "an der PHZH"}}, {{"fehler": "Trotz dem Regen", "korrektur": "Trotz des Regens"}},
  {{"fehler": "den Schüler eine", "korrektur": "dem Schüler eine"}}, {{"fehler": "zusammen fassen", "korrektur": "zusammenfassen"}},
  {{"fehler": "Das schreiben", "korrektur": "Das Schreiben"}}.
- Konjunktiv I in indirekter Rede (z. B. «sie habe», «er komme») ist korrekt. Zeitangaben wie «morgen», «heute» klein.
- Typografie (Anführungszeichen, Apostrophe, Striche, Leerzeichen, Zahlenformat) NICHT beurteilen –
  das prüft ein anderes Werkzeug. Schlage nie «„“» oder «ß» vor, wenn die Region die Schweiz ist.
- Keine Stilverbesserungen, keine Umformulierungen, korrekten Text nicht ändern. Im Zweifel nichts melden.
- "fehler" muss eine exakte, zusammenhängende Zeichenfolge aus dem Text sein (so kurz wie möglich, aber eindeutig).
- Antworte NUR mit einem JSON-Array, ohne Erklärtext:
[{{"fehler": "...", "korrektur": "...", "erklaerung": "kurze Begründung auf Deutsch", "art": "grammatik|rechtschreibung|ausdruck"}}]
- Gibt es keine Fehler, antworte mit [].
"""


class LLMUnavailable(Exception):
    pass


@dataclass
class LLMConfig:
    url: str
    key: str
    model: str

    @classmethod
    def from_env(cls):
        key = os.environ.get("LITELLM_API_KEY", "").strip()
        if not key:
            return None
        return cls(url=os.environ.get("LITELLM_URL", "https://saraswati.tail1b28a.ts.net:4443").rstrip("/"),
                   key=key, model=os.environ.get("LITELLM_MODEL", "qwen-coder"))


def parse_findings(content: str) -> list:
    content = re.sub(r"```(?:json)?", "", content or "")
    for candidate in (content.strip(), *re.findall(r"\[.*\]", content, re.S)):
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [])
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
    return []


def locate(chunk: str, offset: int, findings: list) -> list:
    out, used = [], set()
    for f in findings:
        wrong, fix = str(f.get("fehler") or ""), str(f.get("korrektur") or "")
        if not wrong.strip() or wrong.strip() == fix.strip():
            continue
        start = 0
        while (i := chunk.find(wrong, start)) >= 0 and i in used:
            start = i + 1
        if i < 0:
            continue
        used.add(i)
        art = str(f.get("art") or "").strip()
        out.append({"offset": offset + i, "length": len(wrong),
                    "message": str(f.get("erklaerung") or "Möglicher Fehler"),
                    "replacements": [fix] if fix else [], "kind": "ai",
                    "category": f"KI-Hinweis ({art})" if art else "KI-Hinweis", "rule": "LLM"})
    return out


def merge(lt_matches: list, ai_matches: list) -> list:
    """LanguageTool positions win; an overlapping AI hit only contributes its suggestion."""
    out = [dict(m, replacements=list(m["replacements"])) for m in lt_matches]
    for a in ai_matches:
        hit = next((m for m in out if m["kind"] != "ai" and a["offset"] < m["offset"] + m["length"]
                    and m["offset"] < a["offset"] + a["length"]), None)
        if hit:
            hit["also_ai"] = True
            for r in a["replacements"]:
                if r not in hit["replacements"]:
                    hit["replacements"].append(r)
        else:
            out.append(a)
    return sorted(out, key=lambda m: m["offset"])


def llm_check(text: str, lang: str, *, client: httpx.Client, cfg: LLMConfig) -> list:
    out = []
    for off, chunk in chunk_text(text, CHUNK_CHARS):
        if not chunk.strip():
            continue
        body = {"model": cfg.model, "temperature": 0, "max_tokens": 4000,
                "messages": [{"role": "system", "content": SYSTEM.format(region=REGION.get(lang, REGION["de-CH"]))},
                             {"role": "user", "content": "Text:\n<<<\n" + chunk + "\n>>>"}]}
        try:
            r = client.post(cfg.url + "/v1/chat/completions", json=body, timeout=TIMEOUT,
                            headers={"Authorization": f"Bearer {cfg.key}"})
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise LLMUnavailable() from e
        out.extend(locate(chunk, off, parse_findings(content)))
    if lang == "de-CH":  # never let the model reintroduce German quotes or ß
        out = [m for m in out if not any(re.search(r"[„“‚‘]|ß", r) for r in m["replacements"])]
    return out
