import pytest

from typo import apply, check, ignore_spans


def hits(text, rule=None):
    return [(text[m["offset"]:m["offset"] + m["length"]], m["replacements"][0] if m["replacements"] else None)
            for m in check(text) if rule is None or m["rule"] == rule]


# --- quotes -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ['Er sagte: „Hallo“.', 'Er sagte: "Hallo".', "Er sagte: “Hallo”."])
def test_given_non_swiss_double_quotes_when_checked_then_guillemets_are_suggested(text):
    assert [r for _, r in hits(text, "TYPO_ANFUEHRUNGSZEICHEN")] == ["«", "»"]


def test_given_single_quotes_when_checked_then_single_guillemets_are_suggested():
    assert [r for _, r in hits("Er nannte es ‚klein‘.", "TYPO_ANFUEHRUNGSZEICHEN")] == ["‹", "›"]


def test_given_swiss_quotes_when_checked_then_nothing_is_flagged():
    assert hits("Er sagte: «Das ist ‹klein›.»") == []


# --- ß --------------------------------------------------------------------------------------------
def test_given_eszett_when_checked_then_ss_is_suggested():
    assert hits("Die Straße ist groß.", "TYPO_SZ") == [("Straße", "Strasse"), ("groß", "gross")]


def test_given_ss_when_checked_then_nothing_is_flagged():
    assert hits("Die Strasse ist gross.", "TYPO_SZ") == []


# --- apostrophe --------------------------------------------------------------------------------
def test_given_straight_apostrophe_in_word_when_checked_then_typographic_apostrophe_is_suggested():
    assert hits("Wie geht's dir?", "TYPO_APOSTROPH") == [("'", "’")]


def test_given_typographic_apostrophe_or_quoted_word_when_checked_then_no_apostrophe_hit():
    assert hits("Wie geht’s dir?", "TYPO_APOSTROPH") == []


# --- dashes ----------------------------------------------------------------------------------------
def test_given_hyphen_as_dash_when_checked_then_en_dash_is_suggested():
    assert hits("Wir kommen - vielleicht - morgen.", "TYPO_GEDANKENSTRICH") == [(" - ", " – "), (" - ", " – ")]


def test_given_compound_hyphen_when_checked_then_no_dash_hit():
    assert hits("Das E-Mail-Programm und die Ein- und Ausgabe.", "TYPO_GEDANKENSTRICH") == []


def test_given_number_range_when_checked_then_en_dash_is_suggested():
    assert hits("Das dauert 10-12 Minuten.", "TYPO_BISSTRICH") == [("10-12", "10–12")]


def test_given_iso_date_or_phone_when_checked_then_no_range_hit():
    assert hits("Am 2026-12-16 unter 044-123-45-67 anrufen.", "TYPO_BISSTRICH") == []


# --- ellipsis ------------------------------------------------------------------------------------
def test_given_three_dots_when_checked_then_ellipsis_is_suggested():
    assert hits("Und dann...", "TYPO_AUSLASSUNGSPUNKTE") == [("...", "…")]


def test_given_ellipsis_or_two_dots_when_checked_then_no_hit():
    assert hits("Und dann … oder.. so.", "TYPO_AUSLASSUNGSPUNKTE") == []


# --- numbers -------------------------------------------------------------------------------------
def test_given_five_digit_number_when_checked_then_swiss_thousands_separator_is_suggested():
    assert hits("Es kamen 25000 Personen.", "TYPO_TAUSENDER") == [("25000", "25’000")]


def test_given_four_digit_number_or_year_or_long_id_when_checked_then_no_thousands_hit():
    assert hits("Im Jahr 2026 kamen 4500 Personen, Ticket 1234567890123.", "TYPO_TAUSENDER") == []


def test_given_decimal_or_formatted_number_when_checked_then_no_thousands_hit():
    assert hits("Es sind 25’000 oder 12345.50 Franken.", "TYPO_TAUSENDER") == []


@pytest.mark.parametrize("text,frag,fix", [("Das sind 5% mehr.", "5%", "5 %"), ("Wir liefen 10km.", "10km", "10 km")])
def test_given_number_glued_to_unit_when_checked_then_space_is_suggested(text, frag, fix):
    assert hits(text, "TYPO_EINHEIT") == [(frag, fix)]


def test_given_unit_with_space_or_word_when_checked_then_no_unit_hit():
    assert hits("Das sind 5 % mehr, 10 km weit, 3mal und 2x.", "TYPO_EINHEIT") == []


def test_given_amount_before_chf_when_checked_then_chf_first_is_suggested():
    assert hits("Das kostet 20 CHF.", "TYPO_CHF") == [("20 CHF", "CHF 20")]


def test_given_chf_before_amount_when_checked_then_no_hit():
    assert hits("Das kostet CHF 20.–.", "TYPO_CHF") == []


# --- ignored spans --------------------------------------------------------------------------------
def test_given_url_email_or_code_when_checked_then_typography_inside_is_ignored():
    text = 'Siehe https://example.org/a-b...c und max.muster@example.org und `x = "y"...`.'
    assert hits(text) == []
    assert len(ignore_spans(text)) == 3


# --- integration with LanguageTool hits -------------------------------------------------------------
def test_given_lt_quote_suggestion_when_applied_then_custom_swiss_rule_wins():
    text = 'Er sagte: "Hallo".'
    lt = [{"offset": 10, "length": 1, "kind": "typo", "rule": "FALSCHES_ANFUEHRUNGSZEICHEN",
           "replacements": ["“"], "message": "m", "category": "Typografie"}]
    out = apply(text, lt, "paste")
    assert [m["rule"] for m in out] == ["TYPO_ANFUEHRUNGSZEICHEN", "TYPO_ANFUEHRUNGSZEICHEN"]


def test_given_lt_speller_hit_on_eszett_when_applied_then_only_typo_hit_remains():
    text = "Die Straße."
    lt = [{"offset": 4, "length": 6, "kind": "spelling", "rule": "SWISS_GERMAN_SPELLER_RULE",
           "replacements": ["Strasse"], "message": "m", "category": "Tippfehler"}]
    assert [m["rule"] for m in apply(text, lt, "paste")] == ["TYPO_SZ"]


def test_given_real_spelling_error_inside_quotes_when_applied_then_it_is_kept():
    text = 'Er sagte: "Hallo Wlet".'
    lt = [{"offset": 17, "length": 4, "kind": "spelling", "rule": "SPELL", "replacements": ["Welt"],
           "message": "m", "category": "Tippfehler"}]
    assert "SPELL" in [m["rule"] for m in apply(text, lt, "paste")]


def test_given_pdf_layout_text_when_applied_then_double_space_hits_are_dropped():
    lt = [{"offset": 3, "length": 2, "kind": "typo", "rule": "WHITESPACE_RULE", "replacements": [" "],
           "message": "m", "category": "Typografie"}]
    assert apply("Ein  Text", lt, "pdf-text") == []
    assert len(apply("Ein  Text", lt, "paste")) == 1


def test_given_lt_suggestion_with_german_quotes_when_applied_then_it_is_removed():
    lt = [{"offset": 0, "length": 3, "kind": "grammar", "rule": "X", "replacements": ["„a“", "b"],
           "message": "m", "category": "c"}]
    assert apply("abc", lt, "paste")[0]["replacements"] == ["b"]
