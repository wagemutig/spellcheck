from eta import DEFAULTS, estimate, label, rates


def test_given_too_few_samples_when_rates_computed_then_defaults_are_used():
    r = rates([("pdf-ocr", 2, 600, 8.0, 1.0, 2.0)] * 4)
    assert r["ocr_page"] == DEFAULTS["ocr_page"]


def test_given_enough_samples_when_rates_computed_then_medians_are_used():
    rows = [("pdf-ocr", 2, 1000, 6.0, 2.0, 4.0)] * 5
    r = rates(rows)
    assert r["ocr_page"] == 3.0 and r["lt_kw"] == 2.0 and r["ki_kw"] == 4.0


def test_given_scanned_pdf_when_estimated_then_ocr_pages_plus_slowest_checker():
    r = dict(DEFAULTS, ocr_page=3.0, lt_kw=1.0, ki_kw=4.0, render=0.0, base=0.0)
    sec = estimate("pdf", pages=4, words=1000, r=r, ki="pending")
    assert sec == 4 * 3.0 + max(1.0, 4.0)


def test_given_ocr_progress_when_estimated_then_observed_page_time_refines_estimate():
    r = dict(DEFAULTS, ocr_page=3.0, lt_kw=1.0, ki_kw=1.0, render=0.0, base=0.0)
    sec = estimate("pdf", pages=4, words=1000, r=r, pages_done=2, ocr_elapsed=10.0, ki="pending")
    assert sec == 2 * 5.0 + 1.0


def test_given_ki_skipped_when_estimated_then_only_languagetool_counts():
    r = dict(DEFAULTS, lt_kw=1.0, ki_kw=10.0, render=0.0, base=0.0)
    assert estimate("paste", pages=None, words=2000, r=r, extract_done=True, ki="skip") == 2.0


def test_given_all_done_when_estimated_then_never_negative():
    r = dict(DEFAULTS)
    assert estimate("paste", None, 10, r, extract_done=True, lt_done=True, ki="done", render_done=True) == 0


def test_given_cold_languagetool_when_estimated_then_warmup_is_added():
    r = dict(DEFAULTS, render=0.0, base=0.0)
    warm = estimate("paste", None, 100, r, extract_done=True, ki="skip")
    cold = estimate("paste", None, 100, r, extract_done=True, ki="skip", warm=False)
    assert cold - warm == DEFAULTS["warmup"]


def test_given_seconds_when_labelled_then_rounded_sensibly_in_german():
    assert label(2) == "gleich fertig"
    assert label(12) == "noch ca. 10 s"
    assert label(47) == "noch ca. 45 s"
    assert label(130) == "noch ca. 2 min"


def test_given_checkers_running_when_time_passes_then_estimate_counts_down_but_not_to_zero():
    r = dict(DEFAULTS, lt_kw=10.0, render=0.0, base=0.0)
    assert estimate("paste", None, 1000, r, extract_done=True, ki="skip", check_elapsed=4.0) == 6.0
    assert estimate("paste", None, 1000, r, extract_done=True, ki="skip", check_elapsed=30.0) == 1.0
