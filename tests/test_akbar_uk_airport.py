"""
Real Akbar/Riyadh Air round trip RUH-LHR-RUH (AS261958860) was flagged "A segment is missing flight number /
airport / time" and, once that was fixed, would still have shipped three wrong facts. The fixture is synthetic
(zero PII) and reproduces the layout:

  1. For a UK airport Akbar prints the AIRPORT NAME and COUNTRY where other cities have a city name
     ("ONWARD Riyadh LONDON HEATHROW AIRPORT , GB", table cell "GB [LHR]"), so the airport code was never found.
     On the return leg the table also lists RUH before LHR, so reading codes in text order would swap them.
  2. The airline locator is 13 characters ("RX9999A1B2C3D"); a {5,7} cap kept only "RX9999A" - a wrong reference.
  3. The From column's airport name bled into "Operated by:", giving the carrier "Riyadh Heathrow Air".
"""
import pathlib

import extractors as E

FIX = pathlib.Path(__file__).parent / "fixtures" / "akbar_uk_airport_13char_ref.txt"


def _d():
    return E.extract_akbar(FIX.read_text(encoding="utf-8"), {"date": "01 Dec 2026"})


def _flights(d):
    return [f for s in d["segments"] for f in s["flights"]]


def test_passes_qc():
    assert E.qc_check(_d()) is None


def test_airports_in_the_right_direction():
    out, back = _flights(_d())
    assert (out["dep_iata"], out["arr_iata"]) == ("RUH", "LHR")
    assert (back["dep_iata"], back["arr_iata"]) == ("LHR", "RUH")


def test_city_is_a_city_not_a_country_code():
    out, back = _flights(_d())
    assert out["arr_city"] == "London" and back["dep_city"] == "London"


def test_full_locator_is_kept_verbatim():
    d = _d()
    assert d["pnr"] == "RX9999A1B2C3D"
    assert all(f["pnr"] == "RX9999A1B2C3D" for f in _flights(d))


def test_carrier_is_not_polluted_by_the_airport_name():
    assert [f["airline"] for f in _flights(_d())] == ["Riyadh Air", "Riyadh Air"]


def test_times_and_flight_numbers():
    out, back = _flights(_d())
    assert (out["flight_no"], out["dep_time"], out["arr_time"]) == ("RX 401", "03:15", "07:30")
    assert (back["flight_no"], back["dep_time"], back["arr_time"]) == ("RX 402", "09:30", "19:00")


def test_six_character_locator_unchanged():
    t = FIX.read_text(encoding="utf-8").replace("RX9999A1B2C3D", "AB12CD")
    assert E.extract_akbar(t, {"date": "01 Dec 2026"})["pnr"] == "AB12CD"
