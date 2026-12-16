# Rechtschreibprüfung (raspi5)

German spellcheck for student assignments: upload a PDF, DOCX, TXT or a photo (JPG/PNG/HEIC) or paste text,
get the text back with errors highlighted plus a downloadable HTML report.

- **app**: FastAPI, extracts text (python-docx, `pdftotext`, Tesseract OCR `deu` for photos/scans), calls LanguageTool.
- **languagetool**: `erikvl87/languagetool`, internal only (no published port), pipeline caching on.
- **cloudflared**: tunnel `spellcheck` → `https://spellcheck.colinschmid.net`, protected by Cloudflare Access
  (email code; only allowed addresses). Ingress is configured remotely in Cloudflare.

Printed/typed text only — handwriting is not recognised reliably.
Privacy: uploads live only in a temp dir during the request; no storage, no access log, no text in logs.

## Run

```sh
docker compose up -d --build        # app also on http://127.0.0.1:8095 for local tests
```

`.env` (chmod 600, not in git) holds `TUNNEL_TOKEN=…`.
First check after a (re)start takes ~15–40 s while LanguageTool warms up; after that < 2 s.

Note: Docker bridge networks on this Pi have no outbound internet (and can't reach Tailscale DNS),
so images build with `network: host` and `cloudflared` runs with `network_mode: host`; it reaches the app as `app:8000` via `extra_hosts` → `127.0.0.1:8000`.

## Versionen

Version in `app/VERSION`, Änderungen in `app/CHANGELOG.md` (Keep a Changelog). Die Seite zeigt nach einem Update einmalig ein «Was ist neu»-Fenster (localStorage, keine Cookies) und unter `/changelog` die Versionshistorie. Bei jedem Release: VERSION erhöhen, CHANGELOG-Eintrag ergänzen, taggen.

## Test

```sh
scripts/test.sh     # unit tests (pytest, inside the app image)
scripts/smoke.sh    # end-to-end against the running stack: txt, docx, text pdf, scanned pdf, photo, png
docker compose run --rm -T -v ./app/tests:/app/tests:ro -v ./scripts:/scripts:ro app python /scripts/eval.py  # LT vs. LLM on tricky sentences
```

## Update

```sh
git pull   # or edit; Git Flow: feature/* → develop → main, tag vX.Y.Z
docker compose pull languagetool cloudflared
docker compose up -d --build
```

## Teardown

```sh
docker compose down            # stop and remove containers
docker compose down --rmi all  # also remove images
```
