"""Rechtschreibprüfung: upload -> extract (OCR if needed) -> LanguageTool -> highlighted report.
Privacy: nothing is stored or logged; files live only in a TemporaryDirectory during the request."""
import base64
import csv
import html
import io
import json
import os
import tempfile
import threading
import time
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from changelog import parse as parse_changelog
from eta import estimate as eta_estimate, label as eta_label, rates as eta_rates
from extract import IMAGE_EXT, ExtractError, extract
from jobs import JobStore, TooManyJobs
from jobs import _NoJob as NoJob
from llm import LLMConfig, LLMUnavailable, llm_check, merge  # noqa: F401
from lt import LANGS, check
from store import TABLES, Store, finding_rows
from typo import apply as apply_typography

LT_URL = os.environ.get("LT_URL", "http://languagetool:8010").rstrip("/") + "/v2/check"
MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 200_000
BUSY = threading.Semaphore(2)  # OCR is CPU heavy on a Pi
HERE = Path(__file__).parent
VERSION = (HERE / "VERSION").read_text().strip()
CHANGELOG = parse_changelog((HERE / "CHANGELOG.md").read_text(encoding="utf-8"))
CLIENT = httpx.Client()

DETAIL_DAYS = int(os.environ.get("RETENTION_DETAIL_DAYS", "90"))   # findings context + opt-in texts
STATS_DAYS = int(os.environ.get("RETENTION_STATS_DAYS", "365"))    # per-check statistics
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
STORE = Store(os.environ.get("DB_PATH", "/data/spellcheck.db"))

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
JOBS = JobStore(per_user=2, total=6, ttl=600)
WARM = threading.Event()  # set once LanguageTool answered (cold start after a Pi restart takes ~30 s)


def _purge_loop():
    while True:
        try:
            STORE.purge(DETAIL_DAYS, STATS_DAYS)
        except Exception:
            pass
        time.sleep(24 * 3600)


@app.on_event("startup")
def start_purge():
    threading.Thread(target=_purge_loop, daemon=True).start()


def user_of(request: Request) -> str:
    # Set by Cloudflare Access; the only way in from outside is the Access-validated tunnel.
    return (request.headers.get("cf-access-authenticated-user-email") or "lokal").strip().lower()


def _warmup():
    """LanguageTool builds a German pipeline lazily (~15 s); do it before the first real user."""
    import time
    for _ in range(60):
        try:
            # LanguageTool caches one pipeline per (language, settings) combination; build them all now
            for typo_on in (True, False):
                for lang in LANGS:
                    lt_check("Das ist ein kurzer Satz zum Aufwärmen.", lang, typography=typo_on)
            WARM.set()
            return
        except Exception:
            time.sleep(5)


@app.on_event("startup")
def start_warmup():
    threading.Thread(target=_warmup, daemon=True).start()


LLM_CFG = LLMConfig.from_env()
POOL = ThreadPoolExecutor(max_workers=4)


def lt_check(text, lang, typography=True):
    return check(text, lang, client=CLIENT, url=LT_URL, typography=typography)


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
<form id="checkform" method="post" action="/check" enctype="multipart/form-data" onsubmit="busy(this)">
  <label class="drop">Datei wählen (PDF, Word, Text, Foto)
    <input type="file" name="file" accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.heic,.heif,.webp,image/*">
  </label>
  <p class="or">oder Text einfügen:</p>
  <textarea name="text" rows="8" placeholder="Text hier einfügen …"></textarea>
  <div class="row">
    <label>Sprache <select name="lang">{opts}</select></label>
    <button type="submit">Prüfen</button>
  </div>
  <label class="consent"><input type="hidden" name="typo_sent" value="1">
    <input type="checkbox" id="typo" name="typo" checked> Typografie prüfen (Schweizer Regeln)
    <span class="hint">«…», ss statt ß, Striche –, Apostroph ’, 10’000, CHF 20.–</span></label>
  <label class="consent"><input type="checkbox" name="consent"> Text für die Weiterentwicklung speichern
    (anonymisiert: bitte Namen entfernen). Wird nach {DETAIL_DAYS} Tagen gelöscht. Nur der Betreiber hat Zugriff.</label>
  <p class="hint">Hochgeladene Dateien werden sofort nach der Prüfung gelöscht. Für die Auswertung gespeichert werden:
  Ihre E-Mail-Adresse, Zeitpunkt, Dateityp, Länge, Dauer und die gefundenen Fehler mit kurzem Textausschnitt
  (bis 5 Wörter davor/danach, {DETAIL_DAYS} Tage; Statistik ohne Text {STATS_DAYS // 30} Monate).
  Den ganzen Text nur mit Häkchen oben. Zugriff hat nur der Betreiber. Max. 20 MB / 30 Seiten.
  Handschrift wird nicht zuverlässig erkannt.</p>
</form>
<section id="progress" class="progress" hidden aria-label="Fortschritt der Prüfung">
  <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"
       aria-labelledby="eta"><span id="bar-fill"></span></div>
  <p id="eta" class="eta" aria-live="polite">Wird hochgeladen …</p>
  <ol id="steps" class="steps"></ol>
</section>"""


def error(msg: str, status: int) -> HTMLResponse:
    return page(f'<div class="alert">{html.escape(msg)}</div>' + form_html(), status)


KIND_LABEL = {"spelling": "Rechtschreibung", "grammar": "Grammatik", "style": "Stil", "typo": "Typografie",
              "ai": "KI-Hinweis"}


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

    counts = {k: sum(1 for m in shown if m["kind"] == k) for k in ("spelling", "grammar", "style", "typo", "ai")}
    items = []
    for n, m in enumerate(shown, 1):
        frag = html.escape(text[m["offset"]:m["offset"] + m["length"]])
        sugg = ", ".join(f"<b>{html.escape(r)}</b>" for r in m["replacements"]) or "–"
        label = '<span class="tag">KI-Hinweis</span> ' if m["kind"] == "ai" else ""
        items.append(f'<li id="f{n}" class="{m["kind"]}">{label}<a href="#t{n}">«{frag}»</a> – {html.escape(m["message"])}'
                     f'<br><span class="sugg">Vorschlag: {sugg}</span></li>')
    note = ('<div class="note">Der Text wurde per Texterkennung (OCR) aus einem Bild gelesen. '
            'Einzelne Fehler können von der Erkennung stammen – bitte mit dem Original vergleichen.</div>') if ocr else ""
    return f"""
<div class="summary"><b>{len(shown)}</b> Hinweise ·
  <span class="pill spelling">{counts['spelling']} Rechtschreibung</span>
  <span class="pill grammar">{counts['grammar']} Grammatik/Zeichensetzung</span>
  <span class="pill style">{counts['style']} Stil/Sonstiges</span>
  <span class="pill typo">{counts['typo']} Typografie</span>
  <span class="pill ai">{counts['ai']} KI-Hinweise</span> · {html.escape(LANGS[lang])}</div>
{note}{ai_note}
<div class="text">{''.join(parts)}</div>
<h2>Liste der Hinweise</h2>
<ol class="issues">{''.join(items) or '<li>Keine Fehler gefunden. 🎉</li>'}</ol>"""


def record_check(user, text, matches, kind, pages, lang, t_extract, t_lt, t_llm, t_total, llm_ok, consent,
                 typography=True, est_total=None):
    rows = finding_rows(text, matches)
    by = lambda key, val: sum(1 for r in rows if r[key] == val)  # noqa: E731
    check = {"user": user, "version": VERSION, "lang": lang, "input_type": kind, "pages": pages,
             "chars": len(text), "words": len(text.split()), "t_extract": round(t_extract, 3),
             "t_lt": round(t_lt, 3), "t_llm": None if t_llm is None else round(t_llm, 3),
             "t_total": round(t_total, 3), "llm_ok": llm_ok,
             "n_lt": by("source", "lt"), "n_ki": by("source", "ki"), "n_both": by("source", "both"),
             "n_spelling": by("kind", "spelling"), "n_grammar": by("kind", "grammar"),
             "n_style": by("kind", "style"), "n_ai": by("kind", "ai"),
             "typography": int(typography), "n_typo": by("kind", "typo"),
             "est_total": None if est_total is None else round(est_total, 2)}
    try:
        STORE.record(check, rows, text=text if consent else None)
    except Exception:
        pass  # analytics must never break a check (and never log text)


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
    return JSONResponse({"status": "ok", "warm": WARM.is_set()})


class CheckError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


_LLM_HEALTH = {"t": 0.0, "ok": True}


def llm_reachable():
    """Quick liveliness probe (cached 60 s) so a sleeping Saraswati doesn't cost a 90 s timeout."""
    if LLM_CFG is None:
        return True  # ai_check decides (returns None when the AI pass is off)
    if time.monotonic() - _LLM_HEALTH["t"] > 60:
        try:
            _LLM_HEALTH["ok"] = CLIENT.get(LLM_CFG.url + "/health/liveliness", timeout=2).status_code == 200
        except httpx.HTTPError:
            _LLM_HEALTH["ok"] = False
        _LLM_HEALTH["t"] = time.monotonic()
    return _LLM_HEALTH["ok"]


_RATES = {"t": -1e9, "r": None}


def current_rates():
    if time.monotonic() - _RATES["t"] > 300:
        rows = STORE.query("SELECT input_type, pages, words, t_extract, t_lt, t_llm FROM checks ORDER BY id DESC LIMIT 500")
        _RATES["r"], _RATES["t"] = eta_rates(rows), time.monotonic()
    return _RATES["r"]


def remaining(job):
    return eta_estimate(job.kind, job.pages_total, job.words, current_rates(), pages_done=job.pages_done,
                        ocr_elapsed=job.ocr_elapsed, extract_done=job.extract_done, lt_done=job.lt_done,
                        ki=job.ki, render_done=job.render_done, warm=job.warm,
                        check_elapsed=0.0 if job.check_t0 is None else time.monotonic() - job.check_t0)


def run_check(job, user, data, filename, text, lang, consent, typo_on):
    """The whole pipeline. Updates `job` for progress; returns the result page body or raises CheckError."""
    t0 = time.monotonic()
    if lang not in LANGS:
        lang = "de-CH"
    job.warm = WARM.is_set()
    ocr, kind, pages = False, "paste", None
    if filename:
        ext = Path(filename).suffix.lower()
        job.kind = "pdf" if ext == ".pdf" else ("image" if ext in IMAGE_EXT else ext.lstrip(".") or "txt")
        if job.kind == "image":
            job.pages_total = 1
    else:
        job.words = len((text or "").split())
    if not llm_reachable():
        job.ki = "error"
    job.est_total = remaining(job)
    if filename:
        def on_page(done, total, page_ocr):
            job.pages_total, job.pages_done = total, done
            if page_ocr is not None and job.kind in ("pdf", "pdf-text", "pdf-ocr"):
                job.kind = "pdf-ocr" if page_ocr or job.kind == "pdf-ocr" else "pdf-text"
            job.ocr_elapsed = time.monotonic() - t0
            if done == 0 and total:
                job.est_total = remaining(job)
        with BUSY, tempfile.TemporaryDirectory(prefix="sc-") as tmp:
            p = Path(tmp) / ("upload" + Path(filename).suffix.lower())
            p.write_bytes(data)
            del data
            try:
                res = extract(p, filename, on_page)
            except ExtractError as e:
                raise CheckError(str(e), 422)
        text, ocr, kind, pages = res.text, res.ocr, res.kind, res.pages
        job.kind = kind
    t_extract = time.monotonic() - t0
    text = (text or "").replace("\r\n", "\n").strip()
    job.words, job.extract_done = len(text.split()), True
    if not text:
        raise CheckError("Bitte eine Datei hochladen oder Text einfügen. "
                         "(Falls eine Datei hochgeladen wurde: es konnte kein Text darin gefunden werden.)", 400)
    if len(text) > MAX_CHARS:
        raise CheckError("Der Text ist zu lang (max. 200 000 Zeichen).", 413)

    timings = {}

    def timed_ai():
        t = time.monotonic()
        try:
            if job.ki == "error":
                raise LLMUnavailable()
            return ai_check(text, lang)
        finally:
            timings["llm"] = time.monotonic() - t

    job.check_t0 = time.monotonic()
    ai_future = POOL.submit(timed_ai)  # runs in parallel with LanguageTool
    t_lt = time.monotonic()
    try:
        matches = lt_check(text, lang, typography=typo_on)
        if typo_on and lang == "de-CH":
            matches = apply_typography(text, matches, kind)
        elif not typo_on:
            matches = [m for m in matches if m["kind"] != "typo"]
        t_lt = time.monotonic() - t_lt
    except (httpx.HTTPError, OSError):
        ai_future.cancel()
        raise CheckError("Die Rechtschreibprüfung ist gerade nicht erreichbar. "
                         "Bitte in einer Minute nochmals versuchen.", 503)
    job.lt_done, job.warm = True, True
    ai_note, llm_ok = "", None
    try:
        ai = ai_future.result()
        if ai is not None:
            matches = merge(matches, ai)
            llm_ok, job.ki = 1, "done"
        else:
            job.ki = "skip"
    except Exception:  # LLMUnavailable, timeouts, anything: fall back to LanguageTool only
        llm_ok, job.ki = 0, "error"
        ai_note = ('<div class="note">KI-Prüfung momentan nicht verfügbar – '
                   'angezeigt werden nur die Ergebnisse der Regelprüfung.</div>')

    report = render_report(text, matches, ocr, lang, ai_note)
    record_check(user, text, matches, kind, pages, lang, t_extract, t_lt, timings.get("llm"),
                 time.monotonic() - t0, llm_ok, consent, typo_on, job.est_total)
    standalone = (HERE / "index.html").read_text(encoding="utf-8").replace("{{BODY}}", report).replace("{{CHROME}}", "")
    b64 = base64.b64encode(standalone.encode("utf-8")).decode()
    actions = (f'<p class="actions"><a class="btn" download="Rechtschreibbericht.html" '
               f'href="data:text/html;charset=utf-8;base64,{b64}">Bericht herunterladen</a> '
               f'<a class="btn ghost" href="/">Neue Prüfung</a></p>')
    job.render_done = True
    return actions + report


def _read_upload(file):
    if file is None or not file.filename:
        return None, None
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise CheckError("Die Datei ist zu gross (max. 20 MB).", 413)
    return data, file.filename


@app.post("/check", response_class=HTMLResponse)
def check_route(request: Request, file: UploadFile | None = File(None), text: str = Form(""),
                lang: str = Form("de-CH"), consent: str = Form(""), typo: str = Form(""),
                typo_sent: str = Form("")):
    """Synchronous check (no-JS fallback)."""
    typo_on = typo == "on" or not typo_sent  # checkbox only posts when ticked; API calls default to on
    try:
        data, filename = _read_upload(file)
        return page(run_check(NoJob(), user_of(request), data, filename, text, lang, consent == "on", typo_on))
    except CheckError as e:
        return error(str(e), e.status)


@app.post("/check/start")
def check_start(request: Request, file: UploadFile | None = File(None), text: str = Form(""),
                lang: str = Form("de-CH"), consent: str = Form(""), typo: str = Form(""),
                typo_sent: str = Form("")):
    typo_on = typo == "on" or not typo_sent
    user = user_of(request)
    try:
        data, filename = _read_upload(file)
    except CheckError as e:
        return JSONResponse({"error": str(e)}, status_code=e.status)
    try:
        job = JOBS.create(user)
    except TooManyJobs:
        return JSONResponse({"error": "Es laufen bereits zu viele Prüfungen. Bitte kurz warten."}, status_code=429)

    def work():
        try:
            job.finish(200, page(run_check(job, user, data, filename, text, lang, consent == "on", typo_on)).body)
        except CheckError as e:
            job.fail(str(e))
        except Exception:
            job.fail("Unerwarteter Fehler bei der Prüfung. Bitte nochmals versuchen.")

    threading.Thread(target=work, daemon=True).start()
    return JSONResponse({"id": job.id})


STEP_LABELS = [("upload", "Hochladen"), ("extract", "Text auslesen"),
               ("lt", "Rechtschreibung & Grammatik (LanguageTool)"), ("ki", "KI-Prüfung (Saraswati)"),
               ("render", "Ergebnis aufbereiten")]


def job_status(job):
    ocr = job.kind in ("pdf", "pdf-ocr", "image")
    extract_label = "Texterkennung (OCR)" if ocr else "Text auslesen"
    if job.pages_total and job.kind.startswith("pdf"):
        extract_label += f" – Seite {min(job.pages_done + (0 if job.extract_done else 1), job.pages_total)} von {job.pages_total}"
    ki_state = {"pending": None, "done": "done", "skip": "skip", "error": "skip"}[job.ki]
    ki_label = {"skip": "KI-Prüfung (ausgeschaltet)", "error": "KI-Prüfung (nicht verfügbar)"}.get(job.ki, STEP_LABELS[3][1])
    states = {"upload": "done", "extract": "done" if job.extract_done else "active",
              "lt": "done" if job.lt_done else ("active" if job.extract_done else "pending"),
              "ki": ki_state or ("active" if job.extract_done else "pending"),
              "render": "done" if job.render_done else (
                  "active" if job.lt_done and job.ki != "pending" else "pending")}
    labels = dict(STEP_LABELS, extract=extract_label, ki=ki_label)
    if not job.warm and not job.lt_done:
        labels["lt"] += " – startet gerade (bis 40 s)"
    done = job.finished
    elapsed = time.monotonic() - job.t0
    rest = 0 if done else remaining(job)
    active = next((k for k, _ in STEP_LABELS if states[k] == "active"), "render")
    return {"stage": "done" if done else active, "stage_label": "Fertig" if done else labels[active],
            "steps": [{"key": k, "label": labels[k], "state": states[k]} for k, _ in STEP_LABELS],
            "pages_done": job.pages_done, "pages_total": job.pages_total, "elapsed": round(elapsed, 1),
            "eta_seconds": round(rest, 1), "eta_label": "fertig" if done else eta_label(rest),
            "percent": 100 if done else min(99, int(100 * elapsed / max(elapsed + rest, 0.1))),
            "done": done, "error": job.error}


@app.get("/check/status/{job_id}")
def check_status(job_id: str, request: Request):
    job = JOBS.get(job_id, user_of(request))
    if job is None:
        return JSONResponse({"error": "Prüfung nicht gefunden oder abgelaufen."}, status_code=404)
    return JSONResponse(job_status(job))


@app.get("/check/result/{job_id}", response_class=HTMLResponse)
def check_result(job_id: str, request: Request):
    res = JOBS.take_result(job_id, user_of(request))
    if res is None:
        return error("Das Ergebnis ist nicht mehr verfügbar (bereits angezeigt oder nach 10 Minuten gelöscht). "
                     "Bitte nochmals prüfen.", 404)
    return HTMLResponse(res[1], status_code=res[0])


# ---------------------------------------------------------------- admin (operator only)

def _is_admin(request: Request) -> bool:
    return user_of(request) in ADMIN_EMAILS


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    return not origin or urlparse(origin).netloc == request.headers.get("host", "")


def _forbidden():
    return HTMLResponse("<h1>403</h1><p>Kein Zugriff.</p>", status_code=403)


def _table(head, rows):
    th = "".join(f"<th>{html.escape(str(h))}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{'' if v is None else html.escape(str(v))}</td>" for v in r) + "</tr>"
                  for r in rows)
    return f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{trs or "<tr><td>–</td></tr>"}</tbody></table></div>'


@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request):
    if not _is_admin(request):
        return _forbidden()
    q = STORE.query
    total = q("SELECT COUNT(*), COUNT(DISTINCT user), COALESCE(SUM(words),0) FROM checks")[0]
    per_day = q("SELECT substr(ts,1,10) d, user, COUNT(*) FROM checks GROUP BY d, user ORDER BY d DESC, 3 DESC LIMIT 60")
    types = q("SELECT input_type, COUNT(*), ROUND(AVG(words)), ROUND(AVG(pages),1) FROM checks GROUP BY 1 ORDER BY 2 DESC")
    timing = q("SELECT input_type, ROUND(AVG(t_extract),2), ROUND(AVG(t_lt),2), ROUND(AVG(t_llm),2), "
               "ROUND(AVG(t_total),2), ROUND(MAX(t_total),2) FROM checks GROUP BY 1 ORDER BY 1")
    src = q("SELECT COALESCE(SUM(n_lt),0), COALESCE(SUM(n_ki),0), COALESCE(SUM(n_both),0), "
            "SUM(llm_ok=1), SUM(llm_ok=0) FROM checks")[0]
    typo = q("SELECT COALESCE(SUM(typography=1),0), COALESCE(SUM(typography=0),0), COALESCE(SUM(n_typo),0) FROM checks")[0]
    top_words = q("SELECT flagged, source, COUNT(*) c, MAX(suggestion) FROM findings GROUP BY flagged, source "
                  "ORDER BY c DESC LIMIT 25")
    top_rules = q("SELECT rule, category, source, COUNT(*) c FROM findings GROUP BY rule, category, source "
                  "ORDER BY c DESC LIMIT 25")
    ki_only = q("SELECT f.ts, c.user, f.before, f.flagged, f.after, f.suggestion, f.category FROM findings f "
                "JOIN checks c ON c.id=f.check_id WHERE f.source='ki' ORDER BY f.id DESC LIMIT 100")
    texts = q("SELECT id, ts, user, text FROM texts ORDER BY id DESC LIMIT 100")
    accuracy = q("SELECT input_type, COUNT(*), ROUND(AVG(est_total),1), ROUND(AVG(t_total),1), "
                 "ROUND(AVG(ABS(est_total - t_total)),1), ROUND(AVG(t_total / NULLIF(est_total,0)),2) "
                 "FROM checks WHERE est_total IS NOT NULL GROUP BY 1 ORDER BY 2 DESC")
    users = [r[0] for r in q("SELECT DISTINCT user FROM checks ORDER BY 1")]

    def ctx(rows):
        return [(ts, u, f"…{b} [{fl}] {a}…", sug, cat) for ts, u, b, fl, a, sug, cat in rows]

    text_items = "".join(
        f'<details class="txt"><summary>#{i} · {html.escape(ts)} · {html.escape(u)} · {len(t.split())} Wörter</summary>'
        f'<pre>{html.escape(t)}</pre><form method="post" action="/admin/texts/{i}/delete" '
        f'onsubmit="return confirm(\'Text #{i} löschen?\')"><button class="danger">Löschen</button></form></details>'
        for i, ts, u, t in texts) or "<p>Keine gespeicherten Texte.</p>"
    exports = " · ".join(f'{t}: <a href="/admin/export/{t}.csv">CSV</a> <a href="/admin/export/{t}.json">JSON</a>'
                         for t in TABLES)
    opts = "".join(f'<option>{html.escape(u)}</option>' for u in users)
    body = f"""
<h2>Auswertung</h2>
<div class="summary"><b>{total[0]}</b> Prüfungen · <b>{total[1]}</b> Personen · <b>{total[2]}</b> Wörter geprüft ·
  Treffer: <span class="pill spelling">{src[0]} nur Regelprüfung</span> <span class="pill ai">{src[1]} nur KI</span>
  <span class="pill grammar">{src[2]} beide</span> · KI verfügbar {src[3] or 0}× / nicht verfügbar {src[4] or 0}× ·
  Typografie an {typo[0]}× / aus {typo[1]}× · <span class="pill typo">{typo[2]} Typografie-Hinweise</span></div>
<p class="hint">Daten liegen nur auf dem Pi. Fundstellen und gespeicherte Texte werden nach {DETAIL_DAYS} Tagen gelöscht,
Statistik nach {STATS_DAYS} Tagen. Export: {exports}</p>
<h3>Prüfungen pro Tag und Person</h3>{_table(["Tag", "Person", "Prüfungen"], per_day)}
<h3>Eingabearten</h3>{_table(["Art", "Anzahl", "Ø Wörter", "Ø Seiten"], types)}
<h3>Dauer (Sekunden, Durchschnitt)</h3>{_table(["Art", "Extraktion/OCR", "Regelprüfung", "KI", "Total", "Max. Total"], timing)}
<h3>Schätzgenauigkeit (Zeitschätzung vs. tatsächlich, Sekunden)</h3>{_table(["Art", "Anzahl", "Ø geschätzt", "Ø tatsächlich", "Ø Abweichung", "Faktor tatsächlich/geschätzt"], accuracy)}
<h3>Häufigste markierte Stellen</h3>{_table(["Stelle", "Quelle", "Anzahl", "Vorschlag"], top_words)}
<h3>Häufigste Regeln</h3>{_table(["Regel", "Kategorie", "Quelle", "Anzahl"], top_rules)}
<h3>Nur von der KI gefunden (neueste 100)</h3>{_table(["Zeit", "Person", "Kontext", "Vorschlag", "Kategorie"], ctx(ki_only))}
<h3>Gespeicherte Texte (mit Zustimmung)</h3>{text_items}
<h3>Daten einer Person löschen</h3>
<form method="post" action="/admin/delete-user" class="row"
      onsubmit="return confirm('Alle Daten dieser Person endgültig löschen?')">
  <select name="user">{opts}</select><button class="danger">Alle Daten löschen</button></form>
<p><a class="btn ghost" href="/">Zur Prüfung</a></p>"""
    return page(body)


@app.get("/admin/export/{name}")
def admin_export(name: str, request: Request):
    if not _is_admin(request):
        return _forbidden()
    table, _, fmt = name.partition(".")
    if table not in TABLES or fmt not in ("csv", "json"):
        return Response(status_code=404)
    cols, rows = STORE.export(table)
    stamp = time.strftime("%Y%m%d")
    disp = {"Content-Disposition": f'attachment; filename="spellcheck-{table}-{stamp}.{fmt}"'}
    if fmt == "json":
        data = json.dumps([dict(zip(cols, r)) for r in rows], ensure_ascii=False, indent=1)
        return Response(data, media_type="application/json", headers=disp)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8", headers=disp)


@app.post("/admin/delete-user")
def admin_delete_user(request: Request, user: str = Form(...)):
    if not _is_admin(request) or not _same_origin(request):
        return _forbidden()
    STORE.delete_user(user.strip().lower())
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/texts/{text_id}/delete")
def admin_delete_text(text_id: int, request: Request):
    if not _is_admin(request) or not _same_origin(request):
        return _forbidden()
    STORE.delete_text(text_id)
    return RedirectResponse("/admin", status_code=303)
