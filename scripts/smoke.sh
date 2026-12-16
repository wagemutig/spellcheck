#!/usr/bin/env bash
# Integration smoke test against the running stack (default http://127.0.0.1:8000).
# Generates DOCX, text PDF, scanned PDF and a photo-like PNG inside the app image, posts each
# and checks that LanguageTool flags the known errors "gelesst" and "intresant".
set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
chmod 777 "$TMP"
docker run -i --rm --network none -v "$TMP:/out" --entrypoint python spellcheck-test - <<'PY'
import sys; sys.path.insert(0, "/app/tests")
from pathlib import Path
from conftest import SENTENCE, render_text_png
from docx import Document
from PIL import Image, ImageFilter
out = Path("/out")
d = Document(); d.add_paragraph(SENTENCE); d.save(out / "a.docx")
render_text_png(out / "clean.png")
# photo-like: slight rotation, blur, grey background, JPEG
img = Image.open(out / "clean.png").convert("L").rotate(2, expand=True, fillcolor=225).filter(ImageFilter.GaussianBlur(1))
img.point(lambda v: min(255, v + 25)).save(out / "photo.jpg", quality=70)
Image.open(out / "clean.png").convert("RGB").save(out / "scan.pdf", resolution=200)
pg = [Image.open(out / "clean.png").convert("RGB")] * 3
pg[0].save(out / "scan3.pdf", save_all=True, append_images=pg[1:], resolution=200)
conftest_mod = __import__("conftest"); conftest_mod.write_text_pdf(out / "text.pdf", "Ich habe das Buch gelesst und es war sehr intresant.")
PY
fail=0
check() { # name file expected...
  local name=$1 file=$2; shift 2
  local t0=$(date +%s.%N)
  local body; body=$(curl -sf -F "lang=de-CH" -F "file=@$file" "$BASE/check") || { echo "FAIL $name: HTTP error"; fail=1; return; }
  local dt=$(echo "$(date +%s.%N) - $t0" | bc)
  for w in "$@"; do
    grep -q "class=\"err [a-z]*\" title=\"[^\"]*\">$w<sup>" <<<"$body" || { echo "FAIL $name: '$w' not flagged"; fail=1; return; }
  done
  printf 'ok   %-10s %5.1fs\n' "$name" "$dt"
}
printf 'Das ist ein Textdokumment mit genug Zeichen fuer den Test.\n' > "$TMP/a.txt"
check txt   "$TMP/a.txt"   Textdokumment
check docx  "$TMP/a.docx"  gelesst intresant
check pdf   "$TMP/text.pdf" gelesst intresant
check scan  "$TMP/scan.pdf" gelesst intresant
check photo "$TMP/photo.jpg" gelesst intresant
check png   "$TMP/clean.png" gelesst intresant
# background job with progress: 3-page scanned PDF
H="Cf-Access-Authenticated-User-Email: smoke@example.org"
id=$(curl -sf -H "$H" -F lang=de-CH -F "file=@$TMP/scan3.pdf" "$BASE/check/start" | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])") || { echo "FAIL job start"; fail=1; }
if [ -n "${id:-}" ]; then
  seen_pages=0
  for _ in $(seq 1 240); do
    st=$(curl -sf -H "$H" "$BASE/check/status/$id") || break
    grep -q 'Seite [0-9] von 3' <<<"$st" && seen_pages=1
    grep -q '"done":true' <<<"$st" && break
    sleep 0.5
  done
  body=$(curl -sf -H "$H" "$BASE/check/result/$id") || true
  if grep -q 'gelesst<sup>' <<<"$body" && [ $seen_pages = 1 ]; then echo "ok   job (3-page scan, page progress seen)"; else echo "FAIL job"; fail=1; fi
fi
curl -sf "$BASE/healthz" >/dev/null && echo "ok   healthz" || { echo "FAIL healthz"; fail=1; }
exit $fail
