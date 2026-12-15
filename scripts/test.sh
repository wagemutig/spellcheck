#!/usr/bin/env bash
# Unit tests run inside the app image (needs tesseract + poppler).
set -euo pipefail
cd "$(dirname "$0")/../app"
docker build -q --network host --target test -t spellcheck-test . >/dev/null
docker run --rm --network none spellcheck-test
