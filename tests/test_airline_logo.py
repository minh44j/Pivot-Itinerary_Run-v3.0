"""
Airline logo in the CENTRE of each flight card (owner-approved 2026-12-01, "build C at three-quarter size").

Rules under test: the logo comes from assets/airlines/<IATA>.png, inlined (no network at render); an airline
without a file shows its bold code, never a wrong logo; RX and 9P are absent on purpose (the download source
returned the wrong airline for both); a flight number that is not recognisable leaves the card exactly as before.
"""
import pathlib
import struct

import pytest

import extractors as E
import generate_itinerary_v3 as G

LOGOS = pathlib.Path(G.__file__).parent / "assets" / "airlines"


def _data(flight_no, airline="Saudia"):
    p = {"name": "Test Passenger", "cabin_bag": "7kg", "checked_bag": "23kg", "seat": "23A"}
    return E._finalize({
        "portal": "Manual", "pnr": "TEST12", "booked_on": "01 Dec 2026", "status": "Confirmed",
        "passengers": [{**p, "ticket_no": "072-6546480000"}],
        "flights": [{"flight_no": flight_no, "airline": airline, "dep_iata": "RUH", "arr_iata": "JED",
                     "dep_city": "Riyadh", "arr_city": "Jeddah", "dep_airport": "", "arr_airport": "",
                     "terminal": "", "arr_terminal": "", "dep_time": "08:00", "dep_date": "07 Dec 2026",
                     "arr_time": "09:50", "arr_date": "07 Dec 2026", "cabin": "Economy", "duration": "1h 50m",
                     "pax": [dict(p)]}]})


def _html(flight_no, airline="Saudia"):
    return G.build_html(_data(flight_no, airline))


def test_logo_is_inlined_in_the_centre_of_the_card():
    h = _html("SV 1024")
    assert 'class="midw"' in h and 'class="clogo"' in h and 'src="data:image/png;base64,' in h
    # centre = inside the leg, between the two airport blocks, above the plane line
    assert h.index('class="end"') < h.index('class="clogo"') < h.index('class="mid"') < h.index('class="end r"')


def test_no_network_url_for_the_logo():
    assert "http://" not in _html("SV 1024").split("<body", 1)[1] and "https://" not in _html("SV 1024").split("<body", 1)[1]


@pytest.mark.parametrize("no", ["ZZ 123", "Q9 100"])
def test_airline_without_a_checked_logo_shows_its_code(no):
    h = _html(no, "Someone")
    assert 'class="clogo"' not in h
    assert f'<span class="ccode">{no.split()[0]}</span>' in h


def test_wrong_source_logos_are_not_shipped():
    # IG: the download source returns the defunct Meridiana. (RX, 9P and PF were wrong there too, and are
    # now supplied from the owner's own Riyadh Air file and from the logos printed on our Akbar tickets.)
    assert not (LOGOS / "IG.png").exists()


@pytest.mark.parametrize("no,code", [("RX 401", "RX"), ("9P 700", "9P"), ("PF 123", "PF"), ("TG 624", "TG"), ("UL 406", "UL"),
                                     ("PR 659", "PR"), ("SQ 495", "SQ"), ("5J 112", "5J")])
def test_riyadh_air_fly_jinnah_and_air_sial_have_their_own_logos(no, code):
    assert (LOGOS / f"{code}.png").is_file()
    h = _html(no, "Someone")
    assert 'class="clogo"' in h and f'alt="{code}"' in h and 'class="ccode"' not in h


@pytest.mark.parametrize("no", ["", "N/A", "Not specified", "774"])
def test_unrecognisable_flight_number_leaves_the_card_unchanged(no):
    h = _html(no)
    assert 'class="midw"' not in h and 'class="clogo"' not in h and 'class="ccode"' not in h
    assert '<div class="mid"><i></i><span>&#9992;</span><i></i></div>' in h


@pytest.mark.parametrize("no,code", [("SV 1024", "SV"), ("3L-018", "3L"), ("XY302", "XY"), ("g9 148", "G9"), ("6E 85", "6E")])
def test_carrier_code_reads_all_three_designator_shapes(no, code):
    assert G._carrier_code(no) == code


def test_every_logo_is_a_real_png_with_a_sane_shape():
    files = sorted(LOGOS.glob("*.png"))
    assert len(files) >= 60
    for f in files:
        b = f.read_bytes()
        assert b[:8] == b"\x89PNG\r\n\x1a\n", f.name
        w, h = struct.unpack(">II", b[16:24])
        assert w > 20 and h > 10 and w / h < 12, (f.name, w, h)     # trimmed: nothing is a 256x256 square canvas
        assert len(f.stem) == 2 and f.stem == f.stem.upper(), f.name


def test_air_arabia_abu_dhabi_uses_the_air_arabia_brand():
    assert (LOGOS / "3L.png").read_bytes() == (LOGOS / "G9.png").read_bytes()


def test_no_box_shadow_introduced():
    assert "box-shadow" not in _html("SV 1024").replace("no box-shadow", "")


def test_each_card_in_a_multi_carrier_trip_gets_its_own_logo():
    d = _data("SV 1024")
    d2 = _data("3L 018", "Air Arabia Abu Dhabi")
    d["segments"][0]["flights"] += d2["segments"][0]["flights"]
    h = G.build_html(d)
    assert h.count('class="clogo"') == 2


def test_logos_are_visually_the_same_size():
    """Each logo is sized from its own shape (area ~ constant), inside the 104px middle column of the card."""
    sizes = {f.stem: G._airline_logo_size(f.stem) for f in LOGOS.glob("*.png")}
    assert all(sizes.values())
    for code, (w, h) in sizes.items():
        assert w <= 112 and 10 <= h <= 44, (code, w, h)
        if code not in G._LOGO_SCALE:
            assert w <= 100 and 14 <= h <= 32, (code, w, h)
    areas = [w * h for c, (w, h) in sizes.items() if c not in G._LOGO_SCALE]
    assert min(areas) >= 1100 and max(areas) <= 2900, (min(areas), max(areas))
    # a wide wordmark and a round mark are NOT given the same height (that was the problem with one box)
    assert sizes["TK"][1] < sizes["9P"][1]


def test_riyadh_air_is_bigger_than_the_first_three_quarter_size():
    w, h = G._airline_logo_size("RX")
    assert h >= 26 and w >= 76            # the earlier single-box rule gave it 22px high / 64px wide


def test_no_logo_means_no_size():
    assert G._airline_logo_size("ZZ") is None


def test_owner_corrections_indigo_smaller_gulf_air_and_oman_air_bigger():
    """IndiGo looks bigger than the rest -> shrunk; Gulf Air and Oman Air look smaller -> enlarged (owner's wording)."""
    base = {c: G._LOGO_SCALE.pop(c) for c in ("6E", "GF", "WY")}
    try:
        plain = {c: G._airline_logo_size(c) for c in base}
    finally:
        G._LOGO_SCALE.update(base)
    now = {c: G._airline_logo_size(c) for c in base}
    area = lambda s: s[0] * s[1]
    assert area(now["6E"]) < area(plain["6E"]) * 0.75
    assert area(now["GF"]) > area(plain["GF"]) * 1.4
    assert area(now["WY"]) > area(plain["WY"]) * 1.05


def test_airlines_with_a_wrong_logo_at_the_source_are_absent():
    # NA shows North American Airlines and OV the defunct Estonian Air at the download source.
    for code in ("NA", "OV", "IG"):
        assert not (LOGOS / f"{code}.png").exists()


# --- Manila had no airport name (booking 7CTIDZ): the arrival card showed only "Terminal 3" ---------------------------
def test_manila_arrival_card_shows_the_airport_name_with_the_terminal():
    p = {"name": "Test Passenger", "cabin_bag": "7kg", "checked_bag": "30kg", "seat": ""}
    d = E._finalize({
        "portal": "Manual", "pnr": "TEST12", "booked_on": "01 Dec 2026", "status": "Confirmed",
        "passengers": [{**p, "ticket_no": "217-1234567890"}],
        "flights": [{"flight_no": "TG 624", "airline": "Thai Airways", "dep_iata": "BKK", "arr_iata": "MNL",
                     "dep_city": "Bangkok", "arr_city": "Manila", "dep_airport": "", "arr_airport": "",
                     "terminal": "", "arr_terminal": "3", "dep_time": "14:15", "dep_date": "10 Dec 2026",
                     "arr_time": "18:25", "arr_date": "10 Dec 2026", "cabin": "Economy", "duration": "3h 10m",
                     "pax": [dict(p)]}]})
    h = G.build_html(d)
    assert "Ninoy Aquino International Airport &middot; Terminal 3" in h
    assert '<div class="ap">Terminal 3</div>' not in h          # the bare-terminal line was the bug


def test_airport_name_table_is_clean():
    names = E.AIRPORT_NAMES
    assert len(names) >= 100
    for code, name in names.items():
        assert len(code) == 3 and code == code.upper(), code
        assert name.strip() == name and len(name) > 6, (code, name)
        assert "terminal" not in name.lower(), (code, name)        # terminals are never in the static table (§8 2026-07-27)


# --- the confirmation e-mail lists logo / airport-name gaps before anyone forwards the PDF ----------------------------
import email_templates as T


def _fl(no, dep, arr, dep_airport="", arr_airport=""):
    return {"flight_no": no, "dep_iata": dep, "arr_iata": arr, "dep_airport": dep_airport, "arr_airport": arr_airport}


def test_no_gaps_for_a_fully_covered_booking():
    d = {"segments": [{"flights": [_fl("SV 1024", "RUH", "JED"), _fl("TG 624", "BKK", "MNL")]}]}
    assert T.coverage_gaps(d) == []


def test_missing_logo_and_airport_name_are_reported():
    d = {"segments": [{"flights": [_fl("ZZ 100", "RUH", "QQQ")]}]}
    gaps = T.coverage_gaps(d)
    assert any("No airline logo yet for ZZ" in g for g in gaps)
    assert any("No airport name yet for QQQ" in g for g in gaps)


def test_an_airport_name_stated_by_the_source_is_not_a_gap():
    d = {"segments": [{"flights": [_fl("SV 1", "RUH", "QQQ", arr_airport="Some Stated Airport")]}]}
    assert not any("airport name" in g for g in T.coverage_gaps(d))


def test_gaps_appear_in_the_worth_a_look_points():
    d = {"segments": [{"flights": [_fl("ZZ 100", "RUH", "JED")]}], "passengers": [{"ticket_no": "1"}], "booked_on": "01 Dec 2026"}
    assert any("No airline logo yet for ZZ" in p for p in T.attention_points(d))


def test_indian_airports_named_and_kannur_counts_as_india():
    """2026-12-07 (H6SI3J): Mangaluru showed as a bare city; Kannur was missing from the India-arrival list."""
    import extractors as E
    assert E.AIRPORT_NAMES["IXE"] == "Mangaluru International Airport"
    assert "CNN" in E.INDIA_IATA
    fl = {"dep_iata": "RUH", "arr_iata": "CNN"}
    assert E.india_arrival({"segments": [{"flights": [fl]}]})


def test_every_indian_airport_has_a_name():
    import extractors as E
    assert not set(E.INDIA_IATA) - set(E.AIRPORT_NAMES)


def test_every_pakistani_airport_has_a_name():
    import extractors as E
    pk = {"KHI", "LHE", "ISB", "PEW", "MUX", "SKT", "LYP", "UET", "SKZ", "GWD", "RYK", "DEA", "TUK", "BHV", "GIL", "KDU",
          "CJL", "DSK", "PJG", "MJD", "WNS", "HDD"}
    assert not pk - set(E.AIRPORT_NAMES)


def test_every_bangladeshi_and_sri_lankan_airport_has_a_name():
    import extractors as E
    bd = {"DAC", "CGP", "ZYL", "CXB", "JSR", "RJH", "SPD", "BZL", "IRD"}
    lk = {"CMB", "HRI", "JAF", "RML", "TRR", "BTC", "KCT"}
    assert not (bd | lk) - set(E.AIRPORT_NAMES)


def test_core_market_airports_are_all_named():
    """2026-12-07: owner asked for Turkey, Saudi Arabia, GCC, Pakistan, India, Bangladesh and the Philippines to be complete."""
    import extractors as E
    core = ("IST SAW ESB ADB AYT DLM BJV COV KYA ASR TZX GZT DIY ERZ VAN SZF MLX HTY GZP OGU RZV GNY NAV "
            "RUH JED DMM MED AHB TIF TUU ELQ HAS GIZ YNB AJF EAM BHH ABT ULH RAE TUI URY WAE DWD RAH SHW EJH AQI HOF RSI NUM "
            "DXB DWC AUH SHJ RKT FJR AAN DOH BAH KWI MCT SLL DQM KHS OHS "
            "MNL CEB CRK DVO ILO KLO MPH PPS TAG BCD CGY ZAM GES TAC LAO DGT BXU USU TUG DRP SFS "
            "NMI DXN AYJ HSR CNN").split()
    assert not set(core) - set(E.AIRPORT_NAMES)
    assert {"NMI", "DXN", "AYJ", "HSR", "GOP"} <= set(E.INDIA_IATA)
