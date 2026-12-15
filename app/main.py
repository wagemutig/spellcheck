"""Rechtschreibprüfung: upload -> extract (OCR if needed) -> LanguageTool -> highlighted report.
Privacy: nothing is stored or logged; files live only in a TemporaryDirectory during the request."""
import base64
import html
import os
import tempfile
import threading
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from extract import ExtractError, extract
from lt import LANGS, check

LT_URL = os.environ.get("LT_URL", "http://languagetool:8010").rstrip("/") + "/v2/check"
MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 200_000
BUSY = threading.Semaphore(2)  # OCR is CPU heavy on a Pi
HERE = Path(__file__).parent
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


def lt_check(text, lang):
    return check(text, lang, client=CLIENT, url=LT_URL)


def page(body: str, status: int = 200) -> HTMLResponse:
    tpl = (HERE / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(tpl.replace("{{BODY}}", body), status_code=status)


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


def render_report(text: str, matches: list, ocr: bool, lang: str) -> str:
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

    counts = {k: sum(1 for m in shown if m["kind"] == k) for k in ("spelling", "grammar", "style")}
    items = []
    for n, m in enumerate(shown, 1):
        frag = html.escape(text[m["offset"]:m["offset"] + m["length"]])
        sugg = ", ".join(f"<b>{html.escape(r)}</b>" for r in m["replacements"]) or "–"
        items.append(f'<li id="f{n}" class="{m["kind"]}"><a href="#t{n}">„{frag}“</a> – {html.escape(m["message"])}'
                     f'<br><span class="sugg">Vorschlag: {sugg}</span></li>')
    note = ('<div class="note">Der Text wurde per Texterkennung (OCR) aus einem Bild gelesen. '
            'Einzelne Fehler können von der Erkennung stammen – bitte mit dem Original vergleichen.</div>') if ocr else ""
    return f"""
<div class="summary"><b>{len(shown)}</b> Hinweise ·
  <span class="pill spelling">{counts['spelling']} Rechtschreibung</span>
  <span class="pill grammar">{counts['grammar']} Grammatik/Zeichensetzung</span>
  <span class="pill style">{counts['style']} Stil/Sonstiges</span> · {html.escape(LANGS[lang])}</div>
{note}
<div class="text">{''.join(parts)}</div>
<h2>Liste der Hinweise</h2>
<ol class="issues">{''.join(items) or '<li>Keine Fehler gefunden. 🎉</li>'}</ol>"""


@app.get("/", response_class=HTMLResponse)
def index():
    return page(form_html())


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
    try:
        matches = lt_check(text, lang)
    except (httpx.HTTPError, OSError):
        return error("Die Rechtschreibprüfung ist gerade nicht erreichbar. Bitte in einer Minute nochmals versuchen.", 503)

    report = render_report(text, matches, ocr, lang)
    standalone = (HERE / "index.html").read_text(encoding="utf-8").replace("{{BODY}}", report)
    b64 = base64.b64encode(standalone.encode("utf-8")).decode()
    actions = (f'<p class="actions"><a class="btn" download="Rechtschreibbericht.html" '
               f'href="data:text/html;charset=utf-8;base64,{b64}">Bericht herunterladen</a> '
               f'<a class="btn ghost" href="/">Neue Prüfung</a></p>')
    return page(actions + report)
