"""Swiss typography rules (de-CH) that LanguageTool misses or gets wrong for Switzerland.
Every hit has kind "typo", a German message and exactly one replacement for the flagged span."""
import re

IGNORE = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|`[^`\n]*`")
NON_SWISS = re.compile(r"[„“”‚‘]|ß")


def ignore_spans(text):
    return [m.span() for m in IGNORE.finditer(text)]


def _hit(start, end, fix, rule, msg):
    return {"offset": start, "length": end - start, "message": msg, "replacements": [fix],
            "kind": "typo", "category": "Typografie", "rule": rule}


def _quotes(text, skip):
    out, dbl_open, sgl_open = [], False, False
    for i, ch in enumerate(text):
        if ch not in "„“”\"‚‘" or skip(i, i + 1):
            continue
        if ch == "„" or (ch in "“\"" and not dbl_open):
            fix, dbl_open = "«", True
        elif ch in "“”\"":
            fix, dbl_open = "»", False
        elif ch == "‚" or (ch == "‘" and not sgl_open):
            fix, sgl_open = "‹", True
        else:
            fix, sgl_open = "›", False
        out.append(_hit(i, i + 1, fix, "TYPO_ANFUEHRUNGSZEICHEN",
                        "In der Schweiz: Anführungszeichen «…», innen ‹…›."))
    return out


def _thousands(m):
    n = m.group(0)
    groups = []
    while len(n) > 3:
        groups.insert(0, n[-3:])
        n = n[:-3]
    return "’".join([n] + groups)


RULES = [
    (re.compile(r"\b\w*ß\w*\b"), lambda m: m.group(0).replace("ß", "ss"), "TYPO_SZ",
     "In der Schweiz wird «ss» statt «ß» geschrieben."),
    (re.compile(r"(?<=\w)'(?=\w)"), lambda m: "’", "TYPO_APOSTROPH",
     "Typografischer Apostroph ’ statt gerades Zeichen '."),
    (re.compile(r"(?<=[\w»›)’]) - (?=[\w«‹(])"), lambda m: " – ", "TYPO_GEDANKENSTRICH",
     "Als Gedankenstrich den Halbgeviertstrich – verwenden, nicht den Bindestrich."),
    (re.compile(r"(?<![\w.\-–/])\d{1,4}-\d{1,4}(?![\w\-–/]|[.,]\d)"), lambda m: m.group(0).replace("-", "–"),
     "TYPO_BISSTRICH", "Für «bis» zwischen Zahlen den Halbgeviertstrich – verwenden."),
    (re.compile(r"(?<!\.)\.\.\.(?!\.)"), lambda m: "…", "TYPO_AUSLASSUNGSPUNKTE",
     "Auslassungspunkte als ein Zeichen: …"),
    (re.compile(r"(?<![\d’'.,\w])\d{5,9}(?![\d’'\w]|[.,]\d)"), _thousands, "TYPO_TAUSENDER",
     "Grosse Zahlen in der Schweiz mit Apostroph gliedern: 10’000."),
    (re.compile(r"(?<![\w.,’])(\d+(?:[.,]\d+)?)(%|‰|°C|kWh|km|cm|mm|kg|mg|ml|dl|GB|MB|min|m|g|l|h|s)(?!\w)"),
     lambda m: f"{m.group(1)} {m.group(2)}", "TYPO_EINHEIT", "Zwischen Zahl und Einheit ein Leerzeichen setzen."),
    (re.compile(r"(?<![\w’.])(\d[\d’']*(?:\.(?:\d{2}|–|-{1,2}))?) ?CHF\b"), lambda m: f"CHF {m.group(1)}",
     "TYPO_CHF", "In der Schweiz steht die Währung vor dem Betrag: CHF 20.–"),
]


def check(text):
    spans = ignore_spans(text)

    def skip(a, b):
        return any(a < e and s < b for s, e in spans)

    out = _quotes(text, skip)
    for rx, fix, rule, msg in RULES:
        for m in rx.finditer(text):
            if not skip(*m.span()):
                out.append(_hit(m.start(), m.end(), fix(m), rule, msg))
    return sorted(out, key=lambda h: h["offset"])


def _overlap(a, b):
    return a["offset"] < b["offset"] + b["length"] and b["offset"] < a["offset"] + a["length"]


def apply(text, lt_matches, input_kind):
    """Combine LanguageTool hits with the Swiss rules (de-CH, typography on). Swiss rules win on overlap."""
    custom = check(text)
    spans = ignore_spans(text)
    layout = input_kind.startswith("pdf") or input_kind == "image"
    out = []
    for m in lt_matches:
        if layout and m["rule"] == "WHITESPACE_RULE":
            continue  # pdftotext -layout and OCR produce spacing artifacts
        if m["kind"] == "typo" and any(m["offset"] < e and s < m["offset"] + m["length"] for s, e in spans):
            continue
        clash = [c for c in custom if _overlap(m, c)]
        if clash and (m["kind"] == "typo" or any(c["rule"] == "TYPO_SZ" for c in clash)):
            continue
        reps = [r for r in m["replacements"] if not NON_SWISS.search(r)]
        if m["replacements"] and not reps and m["kind"] == "typo":
            continue
        out.append(dict(m, replacements=reps))
    return sorted(out + custom, key=lambda h: h["offset"])
