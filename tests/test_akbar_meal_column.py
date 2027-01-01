"""2027-01-01: a bought meal is printed in a column beside the name; names are then read by column position."""
import copy
import json
import pathlib

import pytest

import extractors as E

NET = pathlib.Path(__file__).parent / "fixtures" / "real_akbar"
MEAL = {"flydubai_meal_column_two_pax": ["Mr. ALPHA BRAVO TESTONE", "Mr. CHARLIE DELTA TESTTWO"],
        "indigo_meal_column_connection": ["Mr. MD TESTONE"]}


def _load(stem):
    return json.loads((NET / f"{stem}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("stem", MEAL)
def test_every_traveller_is_read_and_the_meal_is_not_part_of_the_name(stem):
    fx = _load(stem)
    d = E.extract_akbar(fx["text"], {"date": fx["date"], "names": E.akbar_names_from_words(fx["words"])})
    assert [p["name"] for p in d["passengers"]] == MEAL[stem]
    assert [p["name"] for p in d["segments"][0]["flights"][0]["pax"]] == MEAL[stem]


@pytest.mark.parametrize("stem", MEAL)
def test_without_word_boxes_the_ticket_still_flags(stem):
    fx = _load(stem)
    assert E.qc_check(E.extract_akbar(fx["text"], {"date": fx["date"]})) == "Passenger name missing"


@pytest.mark.parametrize("path", [p for p in sorted(NET.glob("*.json")) if p.stem not in MEAL], ids=lambda p: p.stem)
def test_tickets_that_already_worked_keep_the_same_names(path):
    """Most have no add-on column (-> []); fly_jinnah_3 has one whose names the text pattern could already read."""
    fx = json.loads(path.read_text(encoding="utf-8"))
    by_text = [p["name"] for p in E.extract_akbar(fx["text"], {"date": fx["date"]})["passengers"]]
    assert E.akbar_names_from_words(fx["words"]) in ([], by_text)


def test_a_wrapped_name_is_not_guessed():
    words = copy.deepcopy(_load("flydubai_meal_column_two_pax")["words"])
    row = next(w for w in words if w["text"] == "TESTONE")
    row["top"] += 5          # the surname alone on the next line of the Name column
    assert E.akbar_names_from_words(words) == []


def test_a_table_running_off_the_page_is_not_trusted():
    words = _load("flydubai_meal_column_two_pax")["words"]
    end = next(i for i, w in enumerate(words) if w["text"] == "TESTONE")
    assert E.akbar_names_from_words(words[:end + 1]) == []
