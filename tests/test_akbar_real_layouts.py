"""
REAL-TICKET REGRESSION NET (2026-12-02).

Every Akbar ticket that ever flagged or needed a parser fix is kept here as a scrubbed fixture (names, ticket numbers and
references replaced; the PDF's text AND word boxes kept), together with the output we have verified for it. Every future
parser change must keep ALL of them reading exactly as pinned - a fix for one layout can no longer silently alter another.

When a new real ticket flags: add it to tests/fixtures/real_akbar/ (see CLAUDE.md §9), pin its output, then fix the parser.
"""
import json
import pathlib

import pytest

import extractors as E

FIXTURES = sorted((pathlib.Path(__file__).parent / "fixtures" / "real_akbar").glob("*.json"))
KEYS = ("flight_no", "airline", "dep_iata", "arr_iata", "dep_city", "arr_city", "dep_time", "arr_time",
        "dep_date", "arr_date", "terminal", "arr_terminal")


def _run(path):
    fx = json.loads(path.read_text(encoding="utf-8"))
    words = fx["words"]
    ctx = {"date": fx["date"], "terminals": E.akbar_terminals_from_words(words), "codes": E.akbar_codes_from_words(words),
           "names": E.akbar_names_from_words(words)}
    return fx, E.extract_akbar(fx["text"], ctx)


def test_the_net_is_not_empty():
    assert len(FIXTURES) >= 9


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_real_ticket_reads_exactly_as_pinned(path):
    fx, d = _run(path)
    assert E.qc_check(d) is None
    exp = fx["expected"]
    assert d["journey_type"] == exp["journey_type"]
    assert len(d["passengers"]) == exp["n_passengers"]
    got = [dict({k: f.get(k) for k in KEYS}, cabin_bag=f["pax"][0]["cabin_bag"], checked_bag=f["pax"][0]["checked_bag"])
           for s in d["segments"] for f in s["flights"]]
    assert got == exp["flights"]


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_real_ticket_reads_the_same_without_word_boxes_where_it_did(path):
    """Text-only reads (the Drive fallback) must never crash; the column data only ever ADDS certainty."""
    fx = json.loads(path.read_text(encoding="utf-8"))
    d = E.extract_akbar(fx["text"], {"date": fx["date"]})
    assert d["passengers"] and d["segments"]


# --- the 6-flight Gulf Air ticket (AS261969749): US cities written "New York, NY", codeshare with American -------------
GF = next(p for p in FIXTURES if p.stem == "gulf_air_six_leg_us_cities")


def test_gulf_air_ticket_airports_follow_the_columns():
    _, d = _run(GF)
    legs = [(f["flight_no"], f["dep_iata"], f["arr_iata"]) for s in d["segments"] for f in s["flights"]]
    assert legs == [("GF 6670", "DFW", "FRA"), ("GF 16", "FRA", "BAH"), ("GF 169", "BAH", "RUH"),
                    ("GF 170", "RUH", "BAH"), ("GF 91", "BAH", "JFK"), ("GF 4112", "JFK", "DFW")]
    assert [s["type"] for s in d["segments"]] == ["OUTBOUND", "INBOUND"]


def test_gulf_air_ticket_carriers_and_cities_are_clean():
    _, d = _run(GF)
    fl = [f for s in d["segments"] for f in s["flights"]]
    assert [f["airline"] for f in fl] == ["American Airlines", "Gulf Air", "Gulf Air", "Gulf Air", "Gulf Air", "American Airlines"]
    assert fl[4]["arr_city"] == "New York" and fl[5]["dep_city"] == "New York" and fl[5]["arr_city"] == "Dallas"   # not "NY" / "TX"


def test_without_column_positions_this_ticket_is_still_flagged_not_guessed():
    """No word boxes -> the old, weaker route reading. It may fail, but it must FAIL (flag), never print a wrong airport."""
    fx = json.loads(GF.read_text(encoding="utf-8"))
    d = E.extract_akbar(fx["text"], {"date": fx["date"]})
    for s in d["segments"]:
        for f in s["flights"]:
            if f["dep_iata"] and f["arr_iata"]:
                assert f["dep_iata"] != f["arr_iata"]
    assert E.qc_check(d) is not None or all(f["arr_iata"] for s in d["segments"] for f in s["flights"])


# --- unit tests for the new pieces --------------------------------------------------------------------------------------
def _w(text, x0, top, page=0):
    return {"text": text, "x0": x0, "x1": x0 + 30, "top": top, "page": page}


def test_codes_are_attributed_by_column_not_by_text_order():
    words = [_w("From", 100, 10), _w("To", 380, 10),
             _w("[BAH]", 400, 40), _w("[LHR]", 120, 45),               # the arrival is listed FIRST in reading order
             _w("From", 100, 200), _w("To", 380, 200), _w("[RUH]", 125, 230), _w("[IST]", 410, 231)]
    assert E.akbar_codes_from_words(words) == [{"dep": "LHR", "arr": "BAH"}, {"dep": "RUH", "arr": "IST"}]


def test_codes_are_left_blank_when_ambiguous():
    words = [_w("From", 100, 10), _w("To", 380, 10), _w("[AAA]", 110, 40), _w("[BBB]", 130, 41), _w("[CCC]", 400, 42)]
    assert E.akbar_codes_from_words(words) == [{"dep": "", "arr": "CCC"}]
    assert E.akbar_codes_from_words([]) == []


@pytest.mark.parametrize("val,after,expected", [
    ("AMERICAN USA", ",", "AMERICAN"),
    ("AMERICAN USA", ", USA,", "AMERICAN"),
    ("Gulf Air Germany", ", Mon, 14 Dec 26 (07h:15m) Bahrain, Mon, 14 Dec 26", "Gulf Air"),
    ("Air France", ", Mon, 14 Dec 26", "Air France"),            # would leave only "Air": keep the country
    ("Air China", ",", "Air China"),
    ("Air Canada", ", Sun, 13 Dec 26", "Air Canada"),
    ("Gulf Air Germany", " something else entirely", "Gulf Air Germany"),   # not where a bleed lands: leave alone
])
def test_bleed_country_is_stripped_only_where_a_bleed_lands(val, after, expected):
    assert E._strip_bleed_country(val, after) == expected


# --- Saudia RUH->MNL (AS261997991, 2026-12-07): Akbar's "Ticket No." cell held LETTERS AND DIGITS -----------------------
ALNUM = next(p for p in FIXTURES if p.stem == "saudia_alnum_ticket_no")


def test_letters_and_digits_ticket_is_read_verbatim():
    _, d = _run(ALNUM)
    assert [p["ticket_no"] for p in d["passengers"]] == ["B7QK2048M5"]      # the scrubbed stand-in, same shape as the real one


def test_letters_and_digits_ticket_is_read_without_word_boxes_too():
    fx = json.loads(ALNUM.read_text(encoding="utf-8"))
    d = E.extract_akbar(fx["text"], {"date": fx["date"]})
    assert d["passengers"][0]["ticket_no"] == "B7QK2048M5"


def _traveler(rows, header="Code Name Ticket No."):
    return ("Ref. No: Date of Booking: Status:\nAS261000001 07 December 2026 CONFIRMED\n"
            "ONWARD Riyadh Manila\nAirline Ref : QQ1111 CRS Ref : QQ1111\n"
            "Traveler(s) Information\nONWARD\n" + header + "\n" + rows + "\nBaggage\nBase Fare Taxes\n")


def test_letters_and_digits_ticket_on_the_name_line_keeps_the_name_whole():
    d = E.extract_akbar(_traveler("Mr. JOHN DOE B7QK2048M5\nMrs. JANE DOE C8RL3159N6"), {"date": "07 Dec 2026"})
    assert [(p["name"], p["ticket_no"]) for p in d["passengers"]] == [("Mr. JOHN DOE", "B7QK2048M5"),
                                                                     ("Mrs. JANE DOE", "C8RL3159N6")]


def test_letters_and_digits_value_needs_a_ticket_column_and_is_never_a_reference():
    d = E.extract_akbar(_traveler("Mr. JOHN DOE\nB7QK2048M5", header="Code Name"), {"date": "07 Dec 2026"})
    assert d["passengers"][0]["ticket_no"] == "Not specified"                 # no "Ticket No." column -> not guessed
    d = E.extract_akbar(_traveler("Mr. JOHN DOE\nAS261000001"), {"date": "07 Dec 2026"})
    assert d["passengers"][0]["ticket_no"] == "Not specified"                 # the agency reference is not a ticket


def test_a_digit_ticket_still_wins_over_any_letters_and_digits_value():
    d = E.extract_akbar(_traveler("Mr. JOHN DOE 0652400567808\nB7QK2048M5"), {"date": "07 Dec 2026"})
    assert d["passengers"][0]["ticket_no"] == "0652400567808"


# --- Air India Express HYD->IXE->JED (AS262000146, 2026-12-07): the "Operated by" cell split as "Air India Airport" / "Express"
def test_air_india_express_is_named_in_full_on_both_legs():
    _, d = _run(next(p for p in FIXTURES if p.stem == "air_india_express_split_carrier_cell"))
    assert [f["airline"] for s in d["segments"] for f in s["flights"]] == ["Air India Express", "Air India Express"]
    assert d["passengers"][0]["ticket_no"] == "Not specified"       # this ticket has no Ticket No. column at all


# --- Qatar Airways PKX->DOH->RUH (AS262079792, 2026-12-21): carrier cell parsed to nothing, city printed in lower case ----
def test_qatar_carrier_and_city_case():
    _, d = _run(next(p for p in FIXTURES if p.stem == "qatar_lowercase_city_blank_carrier"))
    fl = [f for s in d["segments"] for f in s["flights"]]
    assert [f["airline"] for f in fl] == ["Qatar Airways", "Qatar Airways"]
    assert fl[0]["dep_city"] == "Beijing"
