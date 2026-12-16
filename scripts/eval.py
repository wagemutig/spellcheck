"""Evaluate LanguageTool vs. LLM pass on tricky sentences.
Run inside the app image on the host network:
  docker compose run --rm -v ./app/tests:/app/tests:ro -v ./scripts:/scripts:ro app python /scripts/eval.py [model ...]
"""
import os
import sys
import time

import httpx

sys.path.insert(0, "/app")
from llm import LLMConfig, LLMUnavailable, llm_check  # noqa: E402
from lt import check  # noqa: E402
from typo import apply as apply_typography  # noqa: E402

rows = []
for line in open("/app/tests/fixtures/tricky_de.txt", encoding="utf-8"):
    if line.startswith("#") or not line.strip():
        continue
    sent, _, wrong = line.rstrip("\n").partition("\t")
    rows.append((sent, wrong))

client = httpx.Client()
lt_url = os.environ.get("LT_URL", "http://127.0.0.1:8010") + "/v2/check"


def hits(matches, sent, wrong):
    if not wrong:
        return bool(matches)  # any hit on a correct sentence = false positive
    a = sent.find(wrong); b = a + len(wrong)
    return any(m["offset"] < b and a < m["offset"] + m["length"] for m in matches)


def run(name, fn):
    caught, fp, secs, errors = set(), 0, [], 0
    for i, (sent, wrong) in enumerate(rows):
        t = time.time()
        try:
            m = fn(sent)
        except LLMUnavailable:
            errors += 1; m = []
        secs.append(time.time() - t)
        if name != "LT":
            time.sleep(3.2)  # spellcheck key is limited to 20 requests/minute
        if hits(m, sent, wrong):
            if wrong: caught.add(i)
            else: fp += 1
    return caught, fp, sum(secs) / len(secs), errors


n_err = sum(1 for _, w in rows if w); n_ok = len(rows) - n_err
lt_caught, lt_fp, lt_s, _ = run("LT", lambda s: check(s, "de-CH", client=client, url=lt_url))
print(f"{n_err} sentences with errors, {n_ok} correct sentences")
print(f"LanguageTool: caught {len(lt_caught)}/{n_err}, false positives {lt_fp}/{n_ok}, {lt_s:.2f}s/check")
base = LLMConfig.from_env()
for model in (sys.argv[1:] or ([base.model] if base else [])):
    cfg = LLMConfig(url=base.url, key=base.key, model=model)
    c, fp, s, errs = run(model, lambda t: llm_check(t, "de-CH", client=client, cfg=cfg))
    print(f"LLM {model}: caught {len(c)}/{n_err}, false positives {fp}/{n_ok}, {s:.2f}s/check, errors {errs}")
    print(f"  combined LT+{model}: caught {len(lt_caught | c)}/{n_err}")
    missed = [rows[i][0] for i in range(len(rows)) if rows[i][1] and i not in (lt_caught | c)]
    if missed: print("  still missed:", *missed, sep="\n    ")


# --- typography (toggle on vs off) -------------------------------------------------------------
trows = []
for line in open("/app/tests/fixtures/typo_de.txt", encoding="utf-8"):
    if line.startswith("#") or not line.strip():
        continue
    sent, _, wrong = line.rstrip("\n").partition("\t")
    trows.append((sent, wrong))
for on in (True, False):
    caught = fp = 0
    for sent, wrong in trows:
        m = check(sent, "de-CH", client=client, url=lt_url, typography=on)
        m = apply_typography(sent, m, "paste") if on else [x for x in m if x["kind"] != "typo"]
        m = [x for x in m if x["kind"] == "typo"]
        if wrong:
            a = sent.find(wrong); b = a + len(wrong)
            caught += any(x["offset"] < b and a < x["offset"] + x["length"] for x in m)
        elif m:
            fp += 1
            print("  typography false positive:", sent, [(sent[x["offset"]:x["offset"] + x["length"]], x["rule"]) for x in m])
    n_e = sum(1 for _, w in trows if w)
    print(f"Typography {'ON ' if on else 'OFF'}: caught {caught}/{n_e}, false positives {fp}/{len(trows) - n_e}")
