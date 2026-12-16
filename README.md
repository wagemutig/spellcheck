# Rechtschreibprüfung

```
 ╔══════════════════════════════════════════════════════════════════════╗
 ║   ┏━┓┏━╸┏━╸╻ ╻╺┳╸┏━┓┏━╸╻ ╻┏━┓┏━╸╻┏┓ ┏━┓┏━┓╻ ╻┏━╸╻ ╻┏┓╻┏━╸            ║
 ║   ┣┳┛┣╸ ┃  ┣━┫ ┃ ┗━┓┃  ┣━┫┣┳┛┣╸ ┃┣┻┓┣━┛┣┳┛┃ ┃┣╸ ┃ ┃┃┗┫┃╺┓            ║
 ║   ╹┗╸┗━╸┗━╸╹ ╹ ╹ ┗━┛┗━╸╹ ╹╹┗╸┗━╸╹┗━┛╹  ╹┗╸┗━┛╹  ┗━┛╹ ╹┗━┛            ║
 ║                                                                      ║
 ║   German spellcheck for student assignments  ·  Raspberry Pi 5       ║
 ║   LanguageTool + local language model  ·  no cloud AI                ║
 ╚══════════════════════════════════════════════════════════════════════╝
```

![version](https://img.shields.io/badge/version-1.5.0-2456d6) ![repo](https://img.shields.io/badge/repo-private-555) ![license](https://img.shields.io/badge/license-none-lightgrey) ![lang](https://img.shields.io/badge/Deutsch-de--CH%20%C2%B7%20de--DE%20%C2%B7%20de--AT-0e7c86)

Teachers upload a student assignment (**PDF, Word, text or a phone photo**) or paste text, and get
it back with every error highlighted, a numbered list of suggestions, and a downloadable report.
Two checkers run side by side: **LanguageTool** (fast, rule-based) and a **local language model** on
our own GPU box, which finds what rules miss, like *«am PHZH»* → *«an der PHZH»*. Uploaded files are deleted right away,
usage data stays on the Pi for a limited time (see [Privacy](#privacy)), and the AI runs on our own hardware.

![Result page with highlighted errors and KI-Hinweise](docs/screenshot.png)

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Privacy](#privacy)
- [Run](#run) · [Update](#update) · [Teardown](#teardown)
- [Versioning & release notes](#versioning--release-notes)
- [Testing & evaluation](#testing--evaluation)
- [Operations](#operations)
- [Roadmap](#roadmap)

## Features

| | |
|---|---|
| 📄 **Inputs** | PDF (text layer or scanned), DOCX (paragraphs + tables), TXT, JPG/PNG/HEIC photos, pasted text |
| 🔎 **OCR** | Tesseract `deu` for photos and scanned PDF pages (EXIF rotation fixed, upscaled). Printed text only, not handwriting |
| ⌨️ **Swiss typography** | «…»/‹…›, ss not ß, en dash –, apostrophe ’, …, 10’000, 5 %, CHF 20.–; LanguageTool typography rules too. Toggle «Typografie prüfen (Schweizer Regeln)», remembered per browser |
| ✍️ **Checks** | LanguageTool 6.x (`de-CH` default, no «ß») plus an AI second pass (Qwen3-Coder-30B on Saraswati) |
| 🖍️ **Result** | Highlighted text, hover tooltips, numbered issue list with suggestions, **Bericht herunterladen** (self-contained HTML) |
| ⏱️ **Progress** | Upload %, step list (OCR «Seite x von y», LanguageTool, KI, Ergebnis), overall bar and «noch ca. 20 s» estimate from analytics medians, refined live. Works without JavaScript too (plain POST) |
| 🆕 **Was ist neu** | Pop-up with release notes after each update, full history at `/changelog` |
| 🔐 **Access** | Cloudflare Access email code, allow-listed teachers only |
| 📊 **Analytics** | `/admin` for the operator: checks per day/user, timings, rules vs. KI hits, KI-only findings, opt-in texts, CSV/JSON export |
| 📏 **Limits** | 20 MB per file, 30 PDF pages, 200 000 characters |

**Colour legend**

```
  ﹏﹏﹏﹏  red, wavy       Rechtschreibung             (LanguageTool)
  ﹏﹏﹏﹏  orange, wavy    Grammatik / Zeichensetzung  (LanguageTool)
  ﹏﹏﹏﹏  purple, wavy    Stil / Sonstiges            (LanguageTool)
  ╌╌╌╌╌╌  pink, dashed    Typografie                  (Swiss rules + LanguageTool, switchable)
  ┄┄┄┄┄┄  teal, dotted    KI-Hinweis                  (language model, tagged [KI-Hinweis])
```

## How it works

```
 ┌───────────┐  email code  ┌────────────────────┐  outbound tunnel  ┌──────────────── raspi5 ────────────────┐
 │  Browser  │ ───────────▶ │ Cloudflare Access  │ ────────────────▶ │ cloudflared ──▶ app (FastAPI) :8000   │
 │ (teacher) │ ◀─────────── │ + Cloudflare edge  │ ◀──────────────── │                     │                  │
 └───────────┘  result page └────────────────────┘                   │   ① extract text    ▼                  │
                                                                     │     DOCX ── python-docx                │
                                                                     │     PDF  ── pdftotext │ scanned → OCR  │
                                                                     │     IMG  ── Tesseract deu              │
                                                                     │              │                         │
                                                                     │     ② check in parallel                │
                                                                     │     ┌────────┴─────────┐               │
                                                                     │     ▼                  ▼               │
                                                                     │  LanguageTool     LiteLLM client ─────┼──▶ Saraswati (tailnet)
                                                                     │  :8010, de-CH          │               │    qwen-coder on GPU
                                                                     │     └────────┬─────────┘               │
                                                                     │     ③ merge (LT position wins)         │
                                                                     │     ④ render highlighted HTML          │
                                                                     └────────────────────────────────────────┘
```

## Architecture

```mermaid
flowchart LR
    U(("👩‍🏫 Browser")) --> A
    subgraph CF["☁️ Cloudflare"]
        A["Access<br/>email code, allow-list"] --> T["Tunnel 'spellcheck'"]
    end
    subgraph PI["🍓 raspi5 · Docker"]
        C["cloudflared<br/>host network"] --> APP["app · FastAPI<br/>127.0.0.1:8000 · host network"]
        APP -->|"127.0.0.1:8010"| LT["LanguageTool<br/>bridge network"]
        APP --> OCR["Tesseract deu<br/>poppler · python-docx"]
    end
    subgraph SW["🖥️ Saraswati · GPU"]
        LL["LiteLLM :4443<br/>key alias 'spellcheck'"] --> V["vLLM<br/>qwen-coder"]
    end
    T -.->|"outbound QUIC"| C
    APP -->|"Tailscale HTTPS"| LL
```

**One check, including the fallback when Saraswati is off:**

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant A as app (raspi5)
    participant L as LanguageTool
    participant K as LiteLLM / qwen-coder
    B->>A: POST /check (file or text, de-CH)
    A->>A: extract text in a TemporaryDirectory
    par rule check
        A->>L: /v2/check (chunks ≤ 20k chars)
        L-->>A: matches
    and AI check
        A->>K: chat/completions (≈ 2500 words per chunk, temperature 0)
        alt Saraswati reachable
            K-->>A: JSON [{fehler, korrektur, erklaerung, art}]
        else timeout, error or rate limit
            K--xA: failure
            Note over A: show «KI-Prüfung momentan nicht verfügbar»
        end
    end
    A->>A: map findings to offsets, merge, render
    A-->>B: highlighted page + downloadable report
    Note over A: temp dir deleted, nothing logged
```

**Progress and time estimate:** the browser posts to `/check/start` (upload progress via XHR), then polls
`/check/status/{id}` every 500 ms and finally opens `/check/result/{id}` (served once). Jobs live in memory only,
belong to the Access user, expire after 10 minutes, max. 2 per user and 6 overall.

```
 estimate = base + remaining pages × s/page (observed so far, else median of past checks, else default)
          + max(LanguageTool, KI) per 1000 words  − time already spent checking
          + 30 s if LanguageTool is still warming up after a restart
 /admin «Schätzgenauigkeit»: estimate vs. actual per input type
```

**Which extractor runs:**

```mermaid
flowchart TD
    F["Upload"] --> E{"file type"}
    E -->|".docx"| D["python-docx<br/>paragraphs + tables"]
    E -->|".txt / .md"| X["decode UTF-8 / cp1252"]
    E -->|".jpg .png .heic .webp .tif"| I["EXIF rotate → grayscale → upscale<br/>Tesseract deu"]
    E -->|".pdf"| P{"≤ 30 pages?"}
    P -->|no| R["friendly German error"]
    P -->|yes| Q{"per page:<br/>text layer ≥ 30 chars?"}
    Q -->|yes| TL["use text layer (pdftotext)"]
    Q -->|no| SC["pdftoppm 300 dpi → Tesseract deu"]
    E -->|other| R
```

## Privacy

What is stored (SQLite in the Docker volume `spellcheck-data`, **on the Pi only**):

| Data | When | Kept |
|---|---|---|
| Per-check statistics: user email (from Cloudflare Access), time, version, language, input type, pages, length, durations, KI availability, hit counts | every check | 12 months (`RETENTION_STATS_DAYS`) |
| Findings: source (rules / KI / both), rule, flagged words, suggestion, up to 5 words of context on each side | every check | 90 days (`RETENTION_DETAIL_DAYS`) |
| Full extracted text (never the uploaded file) | only if the user ticks **«Text für die Weiterentwicklung speichern»** (off by default) | 90 days |

- Uploaded files live only in a per-request `TemporaryDirectory` and are deleted right after the check.
- Only the operator (emails in `ADMIN_EMAILS`) can open `/admin`, with stats, exports (CSV/JSON) and **delete all data for a user**. Everyone else gets 403.
- Purging runs at startup and once a day. The uvicorn access log is off, and no text appears in container logs.
- The «Was ist neu» pop-up stores only the last seen version in `localStorage`. No cookies, no tracking scripts.
- Access is limited to an email allow-list in Cloudflare Access. The user email header is trusted because the app is only reachable through the Access-validated tunnel (it listens on loopback).
- The AI pass runs on **our own hardware** (Saraswati) over Tailscale; LiteLLM there has only a Prometheus callback (no prompts).
- Caveat: Cloudflare terminates HTTPS at its edge, so the text passes through Cloudflare in transit.

```
 lifetime of one check
 ──────────────────────────────────────────────────────────────────────────────────▶ time
 │ upload │ temp file │ extract │ LT + AI │ render │ file ✗ deleted
 │◀──────────── seconds ───────────────────────────▶│
                     findings + context, opt-in text ─────────────▶ ✗ after 90 days
                     per-check statistics (no text)  ─────────────────────────────▶ ✗ after 12 months
```

## Run

```sh
docker compose up -d --build        # app on http://127.0.0.1:8000 (loopback only)
```

`.env` (chmod 600, never committed) holds `TUNNEL_TOKEN=…`, `LITELLM_API_KEY=…` and `ADMIN_EMAILS=…` (comma-separated).
Without `LITELLM_API_KEY` the AI pass is simply off.
The first check after a restart takes ~15–40 s while LanguageTool warms up; after that it's under 2 s.

## Update

```sh
git pull                              # on main
docker compose pull languagetool cloudflared
docker compose up -d --build
scripts/smoke.sh
```

## Teardown

```sh
docker compose down            # stop and remove containers
docker compose down --rmi all  # also remove images
```

## Versioning & release notes

- `app/VERSION` is the single source of truth (shown in the footer and at `GET /version`).
- `app/CHANGELOG.md` uses [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), in German. It feeds `/changelog` and the «Was ist neu» pop-up, which shows every version newer than the one the browser last saw.
- **Git Flow** on GitHub:

```
 main      ●─────────────────────●──────────────────▶  tags vX.Y.Z
            ╲                   ╱ PR release/x.y.z  ╲
 develop     ●──●─────●────●───●─────────────────────●──▶   (back-merge main)
                 ╲   ╱ ╲   ╱
 feature/*,       ●─●   ●─●      PRs into develop, CI must be green
 bugfix/*, docs/*
 hotfix/*   branch from main → PR into main → tag → back-merge into develop
```

Each release: bump `app/VERSION`, add a CHANGELOG entry, open `release/x.y.z` → PR into `main` (CI green) → tag `vx.y.z` → merge `main` back into `develop`.

## Testing & evaluation

```sh
scripts/test.sh     # 45 unit tests (pytest) inside the app image; LanguageTool and LLM mocked
scripts/smoke.sh    # end-to-end on the running stack: txt, docx, text pdf, scanned pdf, photo, png
docker compose run --rm -T -v ./app/tests:/app/tests:ro -v ./scripts:/scripts:ro \
  app python /scripts/eval.py      # LanguageTool vs. LLM on tricky sentences
```

GitHub Actions runs the unit tests on every push and pull request.

**Evaluation** on `app/tests/fixtures/tricky_de.txt` (15 sentences with errors that rule checkers tend to miss, plus 5 correct ones):

| Checker | errors caught | false positives | s / check |
|---|:---:|:---:|:---:|
| LanguageTool | 10 / 15 | 0 / 5 | 0.3–0.7 |
| qwen-coder (Saraswati) | 13 / 15 | 1 / 5 | ~0.3 |
| **combined** | **14 / 15** | 1 / 5 | in parallel |

Still missed: *«Der Lehrer gab den Schüler eine gute Note.»* (dative).

## Operations

| Service | Where | Memory |
|---|---|---|
| app (FastAPI) | host network, `127.0.0.1:8000` | ~50 MB (limit 1 GB) |
| LanguageTool | bridge network, published on `127.0.0.1:8010`, pipeline caching (pool 8, all language × typography combos pre-warmed) | ~1.9 GB (limit 2.5 GB) |
| cloudflared | host network, `app` → `127.0.0.1` via `extra_hosts` | ~20 MB (limit 256 MB) |
| AI model | Saraswati LiteLLM over Tailscale, key alias `spellcheck` (qwen-coder only, 20 req/min, 2 parallel) | on Saraswati |

- **Pi Docker quirk:** bridge networks on raspi5 have no outbound internet and can't reach Tailscale DNS, so images build with `network: host`, and the app and cloudflared run on the host network.
- **Add or remove a teacher:** edit the allow-list policy of the Access application in Cloudflare Zero Trust. Nothing changes on the Pi.
- **Rotate keys:** create a new tunnel token in Cloudflare or a new LiteLLM key (`/key/generate`, alias `spellcheck`), put it in `.env`, run `docker compose up -d`, then revoke the old one.
- **Saraswati off?** The app keeps working with LanguageTool only and says so on the result page.

## Roadmap

- [ ] Handwriting recognition (needs a vision model)
- [ ] Better dative/accusative detection (*«den Schüler»* → *«dem Schüler»*)
- [ ] Accept/reject suggestions and export the corrected text as DOCX
- [ ] Batch upload for a whole class
- [ ] Per-teacher dictionary (names, course titles)
