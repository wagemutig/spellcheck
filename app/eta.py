"""Time estimate for a running check, from analytics medians with built-in defaults."""
from statistics import median

DEFAULTS = {
    "ocr_page": 4.0,     # s per scanned PDF page
    "text_page": 0.15,   # s per PDF page with a text layer
    "image": 3.0,        # s per photo (OCR)
    "docx": 0.3, "txt": 0.05, "paste": 0.0,
    "lt_kw": 6.0,        # s per 1000 words, LanguageTool (speller suggestions are slow on the Pi)
    "ki_kw": 2.5,        # s per 1000 words, KI pass
    "render": 0.3, "base": 0.3,
    "warmup": 30.0,      # LanguageTool cold start after a restart
}
MIN_SAMPLES = 5
WORDS_PER_PAGE = 350


def rates(rows):
    """rows: (input_type, pages, words, t_extract, t_lt, t_llm) from recent checks."""
    acc = {k: [] for k in ("ocr_page", "text_page", "image", "docx", "lt_kw", "ki_kw")}
    for kind, pages, words, t_ex, t_lt, t_llm in rows:
        if kind == "pdf-ocr" and pages and t_ex is not None:
            acc["ocr_page"].append(t_ex / pages)
        elif kind == "pdf-text" and pages and t_ex is not None:
            acc["text_page"].append(t_ex / pages)
        elif kind in ("image", "docx") and t_ex is not None:
            acc[kind].append(t_ex)
        if words and words >= 50:
            if t_lt is not None:
                acc["lt_kw"].append(t_lt / (words / 1000))
            if t_llm is not None:
                acc["ki_kw"].append(t_llm / (words / 1000))
    out = dict(DEFAULTS)
    for k, v in acc.items():
        if len(v) >= MIN_SAMPLES:
            out[k] = median(v)
    return out


def _extract_rate(kind, r):
    if kind in ("pdf", "pdf-ocr"):
        return r["ocr_page"]
    if kind == "pdf-text":
        return r["text_page"]
    return r.get(kind, 0.0)


def estimate(kind, pages, words, r, *, pages_done=0, ocr_elapsed=0.0, extract_done=False, lt_done=False,
             ki="pending", render_done=False, warm=True, check_elapsed=0.0):
    """Remaining seconds. ki: pending | done | skip | error."""
    ext = 0.0
    if not extract_done:
        per = ocr_elapsed / pages_done if pages_done else _extract_rate(kind, r)
        ext = r["base"] + per * max((pages or 1) - pages_done, 0)
    w = words or (pages or 2) * WORDS_PER_PAGE
    lt = 0.0 if lt_done else r["lt_kw"] * w / 1000 + (0.0 if warm else r["warmup"])
    k = r["ki_kw"] * w / 1000 if ki == "pending" else 0.0
    checking = max(lt, k)
    if checking and check_elapsed:  # count down while LanguageTool / KI run, never claim they are done
        checking = max(checking - check_elapsed, 1.0)
    rest = ext + checking + (0.0 if render_done else r["render"])
    return max(rest, 0)


def label(sec):
    if sec < 5:
        return "gleich fertig"
    if sec < 60:
        return f"noch ca. {int(sec // 5 * 5)} s"
    return f"noch ca. {round(sec / 60)} min"
