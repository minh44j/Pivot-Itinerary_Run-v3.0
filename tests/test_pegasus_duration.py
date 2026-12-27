"""Pegasus: a flight's duration must never be the layover, and a codeshare names its real operator (2026-12-27)."""
import pathlib

import pytest

import extractors as E

FIX = pathlib.Path(__file__).parent / "fixtures" / "pegasus_whole_hour_connection.html"


def _legs():
    d = E.extract_pegasus(FIX.read_text(encoding="utf-8"), {"date": "01 Jan 2026"})
    assert E.qc_check(d) is None
    return d, [f for s in d["segments"] for f in s["flights"]]


def test_whole_hour_flight_is_not_given_the_connection_time():
    d, legs = _legs()
    assert [f["duration"] for f in legs] == ["4H 00M", "1H 40M", "1H 40M", "3H 30M"]
    assert [lay["duration"] for s in d["segments"] for lay in s["layovers"]] == ["6H 20M", "4H 00M"]


def test_codeshare_leg_names_the_operating_carrier():
    _, legs = _legs()
    assert [f["airline"] for f in legs] == ["Pegasus", "Pegasus", "Pegasus", "Flynas"]
    assert legs[-1]["flight_no"] == "PC7000"


@pytest.mark.parametrize("chunk, want", [
    ("PC100 4h\nTST", "4H 00M"),
    ("PC100 4h 15m\nConnection Time: 1h 55m", "4H 15M"),
    ("PC100 4h\nConnection Time: 2h", "4H 00M"),
    ("PC100\n2 H 30 M\n", "2H 30M"),
    ("PC100\nConnection Time: 2h 10m", ""),                              # unstated stays blank, never the layover
    ("PC100\narrive at least 3 hours before\n(40x30x15 cm, 3 kg)", ""),   # tips text is not a duration
])
def test_duration_shapes(chunk, want):
    assert E._pegasus_duration(chunk) == want
