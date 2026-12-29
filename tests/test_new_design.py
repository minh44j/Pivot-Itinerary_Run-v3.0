"""
Offline guards for the 2026-10-30 redesign (light page, Inter only, boarding-pass cards).

Pure stdlib: build_html() imports Playwright only inside build_pdf().
"""
import extractors as E
import generate_itinerary_v3 as G


def _booking(**over):
    pax = {"name": "Mr. Test Passenger", "cabin_bag": "7kg", "checked_bag": "20kg", "seat": "14A"}
    base = dict(portal="Manual", pnr="TEST01", status="Confirmed", booked_on="01 Jan 2026",
                passengers=[{**pax, "ticket_no": "1234567890123"}],
                flights=[{"flight_no": "XX 100", "airline": "Test Air", "dep_iata": "DOH", "arr_iata": "JED",
                          "dep_city": "Doha", "arr_city": "Jeddah", "dep_airport": "", "arr_airport": "",
                          "terminal": "", "arr_terminal": "1", "dep_time": "12:50", "dep_date": "27 Oct 2026",
                          "arr_time": "15:35", "arr_date": "27 Oct 2026", "cabin": "Economy",
                          "duration": "2H 45M", "pax": [dict(pax)]}])
    base.update(over)
    return E._finalize(base)


def test_no_serif_anywhere():
    """Cormorant Garamond is retired: the page is Inter only."""
    html = G.build_html(_booking())
    assert "Cormorant" not in html


def test_font_is_inlined_so_rendering_needs_no_network():
    html = G.build_html(_booking())
    assert "@font-face" in html and "data:font/woff2;base64," in html
    assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html


def test_latin_ext_is_embedded_for_turkish_names():
    """Passenger names carry ş ğ ı İ ö ü; those live in the latin-ext subset."""
    assert "inter-var-latin-ext.woff2" in {p.name for p in G._FONT_DIR.iterdir()}
    css = G._font_face_css()
    assert css.count("@font-face") == 2
    assert "U+0100" in css                      # latin-ext range present


def test_no_dark_header_or_footer_band():
    html = G.build_html(_booking())
    for gone in ('class="header"', 'class="footer"', "hdr-rail", "footer-abs"):
        assert gone not in html


def test_footer_carries_reference_and_website_but_not_cr_or_vat():
    """Owner's call, 2026-10-30: the footer shows the reference and website only."""
    f = G._footer_template("TEST01")
    assert "TEST01" in f and G.COMPANY_WEBSITE.upper() in f
    assert 'class="pageNumber"' in f and 'class="totalPages"' in f
    assert "CR " not in f and "VAT" not in f
    assert G.COMPANY_CR not in f and G.COMPANY_VAT not in f
    assert G.COMPANY_CR not in G.build_html(_booking()) and G.COMPANY_VAT not in G.build_html(_booking())


def test_seat_is_a_column_on_the_flight_card():
    html = G.build_html(_booking())
    assert "<th>Seat</th>" in html and '<td class="seat">14A</td>' in html


def test_every_document_state_has_a_text_colour_for_a_light_page():
    for k, v in G._DOC_STATE.items():
        assert v.get("ink", "").startswith("#"), k


def test_revised_state_label_and_colour_reach_the_masthead():
    html = G.build_html(_booking(doc_status="rescheduled"))
    assert "Revised Itinerary" in html and "#b45309" in html


def test_gold_text_is_the_accessible_ink_not_the_ornament_gold():
    """#c9a84c is 2.29:1 on white — fine as a line or fill, not as text."""
    css = G._CSS
    assert "--gold-ink:#85660f" in css
    for sel in (".carrier .a b{color:var(--gold-ink)", ".chip{", ".tc .it h3 em{"):
        assert sel in css


# --- 2026-12-07 (booking 9KQXYR): a checked-bag weight is never shown as cabin; "Terminal N/A" is never printed --------
def test_cabin_column_drops_checked_bag_weights():

    assert G._norm_cabin("Adult 7KG PC | 1PC IS UP TO 23KG") == "7kg"
    assert G._norm_cabin("7kg + 3kg") == "7kg + 3kg"
    assert G._norm_cabin("Adult 1Pc : 1 BAG UP TO 12 KG") == "12kg"     # real Saudia Business cabin allowance kept
    assert G._norm_cabin("2X23 KG") == "N/A" and G._norm_cabin("23kg") == "N/A"
    assert G._norm_cabin("1 Piece") == "1Pcs" and G._norm_cabin("") == "N/A"
    assert G._norm_bag("Adult 7KG PC | 1PC IS UP TO 23KG") == "7kg + 23kg"  # checked column unchanged


def test_terminal_stated_as_na_is_not_printed():

    assert G._real_terminal("N/A") == "" and G._real_terminal(" na ") == "" and G._real_terminal("-") == ""
    assert G._real_terminal("2") == "2" and G._real_terminal("North") == "North"


# --- 2026-12-27: static Inter instances keep the PDF ~150 KB instead of ~360 KB (Chromium cannot embed a variable font) ---
def test_every_static_font_pair_has_both_subsets():
    for w, o in G.STATIC_FONT_PAIRS:
        for sub in ("latin", "latin-ext"):
            assert (G._STATIC_FONT_DIR / G._static_font_name(sub, w, o)).exists(), (sub, w, o)


def test_static_font_css_offers_every_pair_with_matching_keys():
    css, keys = G._static_font_css()
    assert len(keys) == len(G.STATIC_FONT_PAIRS)
    assert "700|32" in keys and "600|14.5" in keys            # the key format the render-time script builds
    assert css.count("@font-face") == 2 * len(G.STATIC_FONT_PAIRS)


def test_build_html_itself_is_unchanged_by_the_static_fonts():
    """The swap happens only at render time; the HTML (and every test that reads it) keeps the variable face."""
    html = G.build_html({"pnr": "AAA111", "passengers": [{"name": "Mr. A B", "ticket_no": "1"}], "segments": []})
    assert "InterS" not in html


# --- 2026-12-29: the owner's stacked lockup (silver feather + Pivot / Travel / Management) replaces the dark tile ---
def test_masthead_uses_the_feather_and_the_stacked_gold_wordmark():
    html = G.build_html({"pnr": "AAA111", "passengers": [{"name": "Mr. A B", "ticket_no": "1"}], "segments": []})
    assert 'class="feather"' in html and 'class="tile"' not in html
    assert '<b>Pivot</b><br><span class="tm">Travel<br>Management</span>' in html
    assert ".wordmark .tm{color:#8a6a3a}" in html


def test_masthead_falls_back_to_the_tile_without_the_feather_file(monkeypatch):
    monkeypatch.setattr(G, "_feather_b64", lambda *a, **k: "")
    html = G.build_html({"pnr": "AAA111", "passengers": [{"name": "Mr. A B", "ticket_no": "1"}], "segments": []})
    assert 'class="tile"' in html and 'class="feather"' not in html


def test_email_header_and_promo_use_the_same_lockup():
    import email_templates as T, promo_page
    html = T._shell("", "logo", "t")
    assert 'width="26" height="48"' in html and "Travel<br>Management" in html and "#1e1e20" not in html
    page = promo_page.promo_html("ABCD123EF", "", "", "", "h", "e", "w", feather_b64="AAAA")
    assert 'class="feather"' in page and "Travel<br>Management" in page
