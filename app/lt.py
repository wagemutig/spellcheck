"""LanguageTool client with chunking and global offsets."""
import httpx

LANGS = {"de-CH": "Deutsch (Schweiz)", "de-DE": "Deutsch (Deutschland)", "de-AT": "Deutsch (Österreich)"}
CHUNK = 20000


def chunk_text(text: str, limit: int = CHUNK):
    """Split text into (offset, chunk) pieces <= limit, preferring paragraph, line, then space breaks."""
    chunks, start = [], 0
    while len(text) - start > limit:
        window = text[start:start + limit]
        cut = -1
        for sep in ("\n\n", "\n", ". ", " "):
            i = window.rfind(sep)
            if i > 0:
                cut = i + len(sep)
                break
        if cut <= 0:
            cut = limit
        chunks.append((start, text[start:start + cut]))
        start += cut
    if start < len(text) or not chunks:
        chunks.append((start, text[start:]))
    return chunks


TYPO_RULES = {"EINHEIT_LEERZEICHEN", "DE_SENTENCE_WHITESPACE"}


def _kind(match):
    rule = match.get("rule", {})
    if rule.get("category", {}).get("id") == "TYPOGRAPHY" or rule.get("id") in TYPO_RULES:
        return "typo"
    if rule.get("issueType") == "misspelling" or rule.get("category", {}).get("id") == "TYPOS":
        return "spelling"
    if rule.get("issueType") in ("grammar",) or rule.get("category", {}).get("id") in ("GRAMMAR", "CASING",
                                                                                     "PUNCTUATION", "COMPOUNDING"):
        return "grammar"
    return "style"


def check(text: str, lang: str, *, client: httpx.Client, url: str, limit: int = CHUNK, typography: bool = True):
    if lang not in LANGS:
        raise ValueError(lang)
    out = []
    for off, chunk in chunk_text(text, limit):
        if not chunk.strip():
            continue
        data = {"text": chunk, "language": lang}
        if not typography:
            data.update(disabledCategories="TYPOGRAPHY", disabledRules=",".join(sorted(TYPO_RULES)))
        r = client.post(url, data=data, timeout=60)
        r.raise_for_status()
        for m in r.json().get("matches", []):
            out.append({
                "offset": off + m["offset"],
                "length": m["length"],
                "message": m.get("message", ""),
                "replacements": [x["value"] for x in m.get("replacements", [])[:5]],
                "kind": _kind(m),
                "category": m.get("rule", {}).get("category", {}).get("name", ""),
                "rule": m.get("rule", {}).get("id", ""),
            })
    return out
