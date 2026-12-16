"""Rechtschreibprüfung: upload -> extract (OCR if needed) -> LanguageTool -> highlighted report.
Privacy: nothing is stored or logged; files live only in a TemporaryDirectory during the request."""
import base64
import html
import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from changelog import parse as parse_changelog
from extract import ExtractError, extract
from llm import LLMConfig, LLMUnavailable, llm_check, merge
from lt import LANGS, check

LT_URL = os.environ.get("LT_URL", "http://languagetool:8010").rstrip("/") + "/v2/check"
MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 200_000
BUSY = threading.Semaphore(2)  # OCR is CPU heavy on a Pi
HERE = Path(__file__).parent
VERSION = (HERE / "VERSION").read_text().strip()
CHANGELOG = parse_changelog((HERE / "CHANGELOG.md").read_text(encoding="utf-8"))
CLIENT = httpx.Client()

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _warmup():
    """LanguageTool builds a German pipeline lazily (~15 s); do it before the first real user."""
    import time
    for _ in range(60):
        try:
            for lang in LANGS:
                lt_check("Das ist ein kurzer Satz zum Aufwärmen.", lang)
            return
        except Exception:
            time.sleep(5)


@app.on_event("startup")
def start_warmup():
    threading.Thread(target=_warmup, daemon=True).start()


LLM_CFG = LLMConfig.from_env()
POOL = ThreadPoolExecutor(max_workers=4)


def lt_check(text, lang):
    return check(text, lang, client=CLIENT, url=LT_URL)


def ai_check(text, lang):
    """Returns AI findings, None if not configured; raises LLMUnavailable on failure."""
    if LLM_CFG is None:
        return None
    return llm_check(text, lang, client=CLIENT, cfg=LLM_CFG)


def chrome() -> str:
    """Footer with version + 'Was ist neu' dialog data (not part of the downloadable report)."""
    notes = json.dumps([{k: e[k] for k in ("version", "date", "html")} for e in CHANGELOG], ensure_ascii=False)
    notes = notes.replace("</", "<\\/")  # keep the JSON from closing the script tag
    return f"""
<footer>Version {html.escape(VERSION)} · <a href="/changelog">Versionshistorie</a></footer>
<dialog id="whatsnew" aria-labelledby="whatsnew-title">
  <h2 id="whatsnew-title">Was ist neu</h2><div id="whatsnew-body"></div>
  <form method="dialog"><button type="submit" autofocus>Verstanden</button></form>
</dialog>
<script id="release-notes" type="application/json" data-version="{html.escape(VERSION)}">{notes}</script>"""


def page(body: str, status: int = 200) -> HTMLResponse:
    tpl = (HERE / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(tpl.replace("{{BODY}}", body).replace("{{CHROME}}", chrome()), status_code=status)


def form_html(lang="de-CH") -> str:
    opts = "".join(f'<option value="{k}"{" selected" if k == lang else ""}>{v}</option>' for k, v in LANGS.items())
    return f"""
<form method="post" action="/check" enctype="multipart/form-data" onsubmit="busy(this)">
  <label class="drop">Datei wählen (PDF, Word, Text, Foto)
    <input type="file" name="file" accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.heic,.heif,.webp,image/*">
  </label>
  <p class="or">oder Text einfügen:</p>
  <textarea name="text" rows="8" placeholder="Text hier einfügen …"></textarea>
  <div class="row">
    <label>Sprache <select name="lang">{opts}</select></label>
    <button type="submit">Prüfen</button>
  </div>
  <p class="hint">Dateien werden nur für die Prüfung verarbeitet und danach sofort gelöscht. Max. 20 MB / 30 Seiten.
  Handschrift wird nicht zuverlässig erkannt.</p>
</form>"""


def error(msg: str, status: int) -> HTMLResponse:
    return page(f'<div class="alert">{html.escape(msg)}</div>' + form_html(), status)


KIND_LABEL = {"spelling": "Rechtschreibung", "grammar": "Grammatik", "style": "Stil", "ai": "KI-Hinweis"}


def render_report(text: str, matches: list, ocr: bool, lang: str, ai_note: str = "") -> str:
    parts, pos, shown = [], 0, []
    for m in sorted(matches, key=lambda m: m["offset"]):
        if m["offset"] < pos or m["length"] <= 0:
            continue  # skip overlapping matches
        n = len(shown) + 1
        shown.append(m)
        parts.append(html.escape(text[pos:m["offset"]]))
        frag = text[m["offset"]:m["offset"] + m["length"]]
        tip = m["message"] + (" → " + ", ".join(m["replacements"]) if m["replacements"] else "")
        parts.append(f'<a href="#f{n}" id="t{n}" class="err {m["kind"]}" title="{html.escape(tip, quote=True)}">'
                     f'{html.escape(frag)}<sup>{n}</sup></a>')
        pos = m["offset"] + m["length"]
    parts.append(html.escape(text[pos:]))

    counts = {k: sum(1 for m in shown if m["kind"] == k) for k in ("spelling", "grammar", "style", "ai")}
    items = []
    for n, m in enumerate(shown, 1):
        frag = html.escape(text[m["offset"]:m["offset"] + m["length"]])
        sugg = ", ".join(f"<b>{html.escape(r)}</b>" for r in m["replacements"]) or "–"
        label = '<span class="tag">KI-Hinweis</span> ' if m["kind"] == "ai" else ""
        items.append(f'<li id="f{n}" class="{m["kind"]}">{label}<a href="#t{n}">„{frag}“</a> – {html.escape(m["message"])}'
                     f'<br><span class="sugg">Vorschlag: {sugg}</span></li>')
    note = ('<div class="note">Der Text wurde per Texterkennung (OCR) aus einem Bild gelesen. '
            'Einzelne Fehler können von der Erkennung stammen – bitte mit dem Original vergleichen.</div>') if ocr else ""
    return f"""
<div class="summary"><b>{len(shown)}</b> Hinweise ·
  <span class="pill spelling">{counts['spelling']} Rechtschreibung</span>
  <span class="pill grammar">{counts['grammar']} Grammatik/Zeichensetzung</span>
  <span class="pill style">{counts['style']} Stil/Sonstiges</span>
  <span class="pill ai">{counts['ai']} KI-Hinweise</span> · {html.escape(LANGS[lang])}</div>
{note}{ai_note}
<div class="text">{''.join(parts)}</div>
<h2>Liste der Hinweise</h2>
<ol class="issues">{''.join(items) or '<li>Keine Fehler gefunden. 🎉</li>'}</ol>"""


@app.get("/", response_class=HTMLResponse)
def index():
    return page(form_html())


@app.get("/version")
def version():
    return JSONResponse({"version": VERSION})


@app.get("/changelog", response_class=HTMLResponse)
def changelog():
    items = "".join(f'<section class="release"><h2>Version {html.escape(e["version"])}'
                    f' <small>{html.escape(e["date"])}</small></h2>{e["html"]}</section>' for e in CHANGELOG)
    return page(f'<h2>Versionshistorie</h2>{items}<p><a class="btn ghost" href="/">Zurück zur Prüfung</a></p>')


@app.get("/healthz")
def healthz():
    return JSONResponse({"status": "ok"})


@app.post("/check", response_class=HTMLResponse)
def check_route(file: UploadFile | None = File(None), text: str = Form(""), lang: str = Form("de-CH")):
    if lang not in LANGS:
        lang = "de-CH"
    ocr = False
    if file is not None and file.filename:
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return error("Die Datei ist zu gross (max. 20 MB).", 413)
        with BUSY, tempfile.TemporaryDirectory(prefix="sc-") as tmp:
            p = Path(tmp) / ("upload" + Path(file.filename).suffix.lower())
            p.write_bytes(data)
            del data
            try:
                res = extract(p, file.filename)
            except ExtractError as e:
                return error(str(e), 422)
        text, ocr = res.text, res.ocr
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return error("Bitte eine Datei hochladen oder Text einfügen. "
                     "(Falls eine Datei hochgeladen wurde: es konnte kein Text darin gefunden werden.)", 400)
    if len(text) > MAX_CHARS:
        return error("Der Text ist zu lang (max. 200 000 Zeichen).", 413)
    ai_future = POOL.submit(ai_check, text, lang)  # runs in parallel with LanguageTool
    try:
        matches = lt_check(text, lang)
    except (httpx.HTTPError, OSError):
        ai_future.cancel()
        return error("Die Rechtschreibprüfung ist gerade nicht erreichbar. Bitte in einer Minute nochmals versuchen.", 503)
    ai_note = ""
    try:
        ai = ai_future.result()
        if ai is not None:
            matches = merge(matches, ai)
    except Exception:  # LLMUnavailable, timeouts, anything: fall back to LanguageTool only
        ai_note = ('<div class="note">KI-Prüfung momentan nicht verfügbar – '
                   'angezeigt werden nur die Ergebnisse der Regelprüfung.</div>')

    report = render_report(text, matches, ocr, lang, ai_note)
    standalone = (HERE / "index.html").read_text(encoding="utf-8").replace("{{BODY}}", report).replace("{{CHROME}}", "")
    b64 = base64.b64encode(standalone.encode("utf-8")).decode()
    actions = (f'<p class="actions"><a class="btn" download="Rechtschreibbericht.html" '
               f'href="data:text/html;charset=utf-8;base64,{b64}">Bericht herunterladen</a> '
               f'<a class="btn ghost" href="/">Neue Prüfung</a></p>')
    return page(actions + report)
