"""
Per-portal extractors — hardened against REAL inbox samples (Jun 2026).
=========================================================================
Body portals (Alhind, aJet, Pegasus) receive the RAW HTML body; each extractor
flattens or cell-parses internally. Akbar receives Drive-PDF text.

Each extractor: fn(src, ctx) -> data dict for generate_itinerary_v3.build_pdf.
ctx may carry {"date": "DD Mon YYYY"} (email received date) for booked_on fallback.

Design decisions (locked with Minh, 2026-06-08/09):
  * Alhind is parsed by HTML TABLE CELLS (passenger table + travel-details table),
    not brittle line-regex — this is the reliable source (cleaner than the PDF).
  * Baggage strings are captured RAW; the generator's _norm_bag() formats them
    (weight-only, "7kg + 3kg", "1Pcs", etc.).
  * Journey type is ONE-WAY or ROUND TRIP only (no MULTI-CITY / no "connecting").
  * Ticket number = the Ticket-No cell verbatim (real number when present, else
    the portal placeholder like "F8VJTS1").
"""
import re
import hashlib
import html as _htmllib
from datetime import datetime, timedelta

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MON_IDX = {m.lower(): i for i, m in enumerate(MONTHS)}
_FULLMON = {"january": 0, "february": 1, "march": 2, "april": 3, "may": 4, "june": 5,
            "july": 6, "august": 7, "september": 8, "october": 9, "november": 10, "december": 11}


# ── shared helpers ────────────────────────────────────────────────────────
def _m(text, pattern, group=1, flags=re.I):
    mo = re.search(pattern, text or "", flags)
    return mo.group(group).strip() if mo else ""


def _pad2(n):
    n = str(n)
    return n if len(n) >= 2 else "0" + n


def _valid_seat(s):
    """Accept only a plausible seat code (e.g. '8A', '14C', 'A8'); reject CTA text,
    section headings, or other cell content a layout-position/regex slip could pick
    up (e.g. 'Seat Selection', 'Flight and Passenger Information', 'Economy').
    Never invents a seat — just filters out non-seat strings down to "".
    """
    s = (s or "").strip()
    # Accept one OR several seat codes (connecting flights assign one seat per
    # leg, e.g. "28G / 11E"). Split on / , ; or whitespace, keep valid codes,
    # rejoin with " / ". Returns "" if none valid (filters CTA/button text).
    if not s:
        return ""
    toks = [t for t in re.split(r"[\s,;/]+", s.strip()) if t]
    good = [t for t in toks if re.fullmatch(r"\d{1,3}[A-Za-z]|[A-Za-z]\d{1,3}", t)]
    return " / ".join(good)


# Pegasus renders an UPSELL BUTTON in the baggage cell when the fare includes
# no allowance, and its template repeats the label — exactly like the
# "Seat Selection Seat Selection" CTA that _valid_seat already filters. Real
# booking 2BBTXC shipped with a flight card reading
# "CABIN: Add Baggage Add Baggage", i.e. a button caption presented to a client
# as their baggage entitlement.
_BAG_CTA = re.compile(r"^\s*(?:add|order|buy|purchase|select|choose|upgrade)\b", re.I)


def _valid_bag(v):
    """Accept only a stated allowance; reject a call-to-action caption.

    Every genuine allowance names a NUMBER — "20 kg", "1 pc (55x40x23cm)",
    "Adult - 2 Pieces | 1 BAG UP TO 32KG". A button label ("Add Baggage",
    "Order Food") never does, so a value with no digit at all is not an
    allowance. The CTA-verb check additionally catches an upsell that happens
    to quote a number ("Add 20 kg"). Returns "" so the caller falls through to
    "Not specified" -> N/A: incomplete, rather than wrong (§7).
    """
    s = (v or "").strip()
    if not s or not re.search(r"\d", s) or _BAG_CTA.match(s):
        return ""
    return s


def to_ddmon(s):
    """Normalise many date spellings to 'DD Mon YYYY'."""
    s = (s or "").strip()
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)        # 02 July 2026
    if m:
        mon = m.group(2).lower()
        idx = _FULLMON.get(mon, _MON_IDX.get(mon[:3]))
        if idx is not None:
            return f"{_pad2(m.group(1))} {MONTHS[idx]} {m.group(3)}"
    m = re.search(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", s)          # 06-Jun-2026
    if m:
        return f"{_pad2(m.group(1))} {m.group(2).title()} {m.group(3)}"
    m = re.search(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})", s)    # 06.06.2026
    if m:
        return f"{_pad2(m.group(1))} {MONTHS[int(m.group(2))-1]} {m.group(3)}"
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)              # 2026-06-06
    if m:
        return f"{_pad2(m.group(3))} {MONTHS[int(m.group(2))-1]} {m.group(1)}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{2})\b", s)    # 20 Jun 26  (2-digit year)
    if m:
        idx = _MON_IDX.get(m.group(2).lower())
        if idx is not None:
            return f"{_pad2(m.group(1))} {MONTHS[idx]} 20{m.group(3)}"
    return s


def _norm_dur(s):
    m = re.search(r"(\d+)\s*[Hh]\s*(\d+)\s*[Mm]?", s or "")
    return f"{int(m.group(1))}H {int(m.group(2)):02d}M" if m else (s or "").strip()


def _parse_dt(date_str, time_str):
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", date_str or "")
    t = re.search(r"(\d{1,2}):(\d{2})", re.sub(r"\s*\(\+\d\)", "", time_str or ""))
    if not m or not t:
        return None
    return datetime(int(m.group(3)), _MON_IDX[m.group(2).lower()] + 1, int(m.group(1)),
                    int(t.group(1)), int(t.group(2)))


def _diff_hm(d1, t1, d2, t2):
    a, b = _parse_dt(d1, t1), _parse_dt(d2, t2)
    if not a or not b:
        return ""
    mins = int((b - a).total_seconds() // 60)
    if mins < 0:
        mins += 24 * 60
    return f"{mins // 60}H {mins % 60:02d}M"


def _norm_flight(s):
    """'VF - 610' -> 'VF 610'; '9P - 9P711' -> '9P711'; 'G9 - G9557' -> 'G9557'."""
    parts = [p.strip() for p in re.split(r"\s*-\s*", (s or "").strip(), maxsplit=1)]
    if len(parts) == 2:
        carrier, num = parts
        return num if num.upper().startswith(carrier.upper()) else f"{carrier} {num}"
    return (s or "").strip()


def _flight_key(s):
    return re.sub(r"\s*-\s*", "-", (s or "").strip()).upper()


def fix_pegasus_words(text):
    """Fix Pegasus 'i'->'6' glitch in plain English words ONLY (never codes/names/IATA)."""
    def repl(mo):
        w = mo.group(0)
        if len(re.findall(r"\d", w.replace("6", ""))) >= 1:
            return w
        return w.replace("6", "i")
    return re.sub(r"[A-Za-z]+6[A-Za-z0-9]*", repl, text or "")


def _city(block):
    return re.split(r"\s*-\s*", (block or "").strip())[0].strip()


def _airport(block):
    parts = re.split(r"\s*-\s*", (block or "").strip(), maxsplit=1)
    ap = parts[1] if len(parts) > 1 else ""
    return re.sub(r"\s*Terminal\s*:?.*$", "", ap, flags=re.I).strip()


def _terminal(block):
    return _m(block or "", r"Terminal\s*:?\s*([A-Za-z0-9]+)")


def _html_to_text(h):
    h = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", h or "")
    h = re.sub(r"(?i)<br\s*/?>", "\n", h)
    h = re.sub(r"(?i)</(td|th|tr|div|p|li|h[1-6]|table)\s*>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    h = _htmllib.unescape(h)
    h = re.sub(r"[ \t\xa0]+", " ", h)
    return "\n".join(ln.strip() for ln in h.splitlines() if ln.strip())


def _cells(tr_html):
    out = []
    for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr_html, re.S | re.I):
        c = re.sub(r"(?is)<img[^>]*>", "", c)
        c = re.sub(r"(?i)<br\s*/?>", " ", c)
        c = re.sub(r"<[^>]+>", " ", c)
        c = _htmllib.unescape(c)
        out.append(re.sub(r"\s+", " ", c).strip())
    return out


# ── journey-type + grouping (ONE-WAY / ROUND TRIP only) ────────────────────
def _is_return(flights):
    return len(flights) > 1 and flights[-1].get("arr_iata") == flights[0].get("dep_iata")


def journey_label(flights):
    return "Round Trip" if _is_return(flights) else "One-Way"


def _connection_gaps(flights):
    gaps = []
    for i in range(len(flights) - 1):
        a, b = flights[i], flights[i + 1]
        if a.get("arr_iata") != b.get("dep_iata"):
            continue
        ta, tb = _parse_dt(a.get("arr_date"), a.get("arr_time")), _parse_dt(b.get("dep_date"), b.get("dep_time"))
        mins = int((tb - ta).total_seconds() // 60) if ta and tb else 0
        gaps.append((i, mins))
    return gaps


def _layovers_for(flights):
    out = []
    for i in range(len(flights) - 1):
        a, b = flights[i], flights[i + 1]
        if a.get("arr_iata") != b.get("dep_iata"):
            out.append(None)
            continue
        out.append({"airport": a["arr_iata"],
                    "duration": _diff_hm(a.get("arr_date"), a.get("arr_time"),
                                         b.get("dep_date"), b.get("dep_time"))})
    return out


def group_segments(flights):
    if not flights:
        return []
    if not _is_return(flights):
        return [{"type": "FLIGHT", "flights": flights, "layovers": _layovers_for(flights)}]
    gaps = _connection_gaps(flights)
    split_idx = max(gaps, key=lambda g: g[1])[0] if gaps else len(flights) // 2 - 1
    out, ret = flights[:split_idx + 1], flights[split_idx + 1:]
    if not ret:
        out, ret = flights[:1], flights[1:]
    return [
        {"type": "OUTBOUND", "flights": out, "layovers": _layovers_for(out)},
        {"type": "INBOUND", "flights": ret, "layovers": _layovers_for(ret)},
    ]


def _roll_overnight_connections(flights):
    """Advance a connecting leg's dates when the connection crosses midnight.

    Portals that state ONE date for a whole multi-leg journey stamp it on every
    leg, so a leg that actually departs after midnight keeps the previous day's
    date. Pegasus prints a single "Flight Date", and real booking 2BBZE2 shipped
    with PC698 departing SAW at 00:50 on the SAME date the previous leg landed
    there at 22:15 — impossible, and the client caught it before we did.

    Nothing surfaced the contradiction because _diff_hm wraps a negative gap
    into +24h, so the layover read a perfectly correct 2H 35M while the leg
    underneath it carried the wrong day.

    This only ever moves a leg FORWARD, and only when it starts before the
    previous leg ended — which cannot happen on a correctly-dated itinerary, so
    no good booking can be disturbed. A shift of more than two days is left
    alone: that is not a connection, and guessing is worse than reporting what
    the source said (§7). Pure arithmetic on stated times; nothing is invented.
    """
    for i in range(1, len(flights)):
        prev, cur = flights[i - 1], flights[i]
        pa = _parse_dt(prev.get("arr_date"), prev.get("arr_time"))
        cd = _parse_dt(cur.get("dep_date"), cur.get("dep_time"))
        if not pa or not cd or cd >= pa:
            continue
        gap = pa - cd
        days = gap.days + (1 if (gap.seconds or gap.microseconds) else 0)
        if not 0 < days <= 2:
            continue
        for key in ("dep_date", "arr_date"):
            base = _parse_dt(cur.get(key), "00:00")
            if base:
                cur[key] = (base + timedelta(days=days)).strftime("%d %b %Y")


def _mark_next_day(flights):
    """Mark ' (+1)' on arrivals that land the next calendar day; advance arr_date
    when the source only gave a single (departure) date."""
    for f in flights:
        if "(+1)" in (f.get("arr_time") or ""):
            continue
        a = _parse_dt(f.get("dep_date"), f.get("dep_time"))
        b = _parse_dt(f.get("arr_date"), f.get("arr_time"))
        if a and b:
            if b.date() > a.date():
                f["arr_time"] = f["arr_time"] + " (+1)"
            elif b < a:                                  # same date, earlier time => overnight
                f["arr_time"] = f["arr_time"] + " (+1)"
                f["arr_date"] = (a + timedelta(days=1)).strftime("%d %b %Y")
        elif f.get("dep_date") == f.get("arr_date") and (f.get("arr_time") or "") < (f.get("dep_time") or ""):
            f["arr_time"] = f["arr_time"] + " (+1)"


def _finalize(d, ctx=None):
    d.setdefault("status", "Confirmed")
    d.setdefault("passengers", [])
    if not d.get("booked_on") and ctx and ctx.get("date"):
        d["booked_on"] = ctx["date"]
    flights = d.pop("flights", [])
    # Correct any leg whose date fell behind an overnight connection BEFORE the
    # next-day marker and the outbound/inbound split read those dates.
    _roll_overnight_connections(flights)
    _mark_next_day(flights)
    # Every airline reference on the booking, in itinerary order, de-duplicated.
    # Normally one; a split-carrier booking has one per operating airline and the
    # document has to show them all (see the note in extract_akbar). Portals that
    # never set a per-flight "pnr" fall through to the single booking-level ref,
    # so nothing about a single-reference booking changes.
    refs = []
    for f in flights:
        r = (f.get("pnr") or "").strip().upper()
        if r and r not in refs:
            refs.append(r)
    d["pnrs"] = refs or ([d["pnr"].strip().upper()] if (d.get("pnr") or "").strip() else [])
    d["segments"] = group_segments(flights)
    d["journey_type"] = journey_label(flights)
    return d


# ═════════════════════════════════════════════════════════════════════════
# 1. ALHIND — HTML email. Parse the two tables by CELLS.
#    Passenger table:  <tbody id="seg_dt">  (name, segment IATA, flight no,
#                       ticket, cabin/checked baggage, class)
#    Travel-details table: 7-col rows (date, flight no, origin, dest, dep, arr, op)
# ═════════════════════════════════════════════════════════════════════════
def extract_alhind(html, ctx=None):
    d = {"portal": "Alhind"}
    head = _html_to_text(html)
    d["pnr"] = _m(head, r"Airline\s*PNR\s*\n\s*([A-Z0-9]{5,7})")
    d["crs_ref"] = _m(head, r"CRS\s*PNR\s*:?\s*([A-Z0-9]{5,7})")
    d["booking_ref"] = _m(head, r"Booking\s*Reference\s*:?\s*([A-Z0-9]+)")
    d["booked_on"] = to_ddmon(_m(head, r"Booked\s*On\s*:?\s*([0-9A-Za-z-]+)"))
    default_class = (_m(head, r"Class of Travel\s*:?\s*([A-Za-z]+)") or "Economy").title()

    # ── passenger table ──
    pax_tbody = _m(html, r'<tbody[^>]*id="seg_dt"[^>]*>(.*?)</tbody>', 1, re.S | re.I)
    passengers, seg_flightseq = [], []      # seg_flightseq: ordered (key, dep_iata, arr_iata, class)
    seg_pax = {}                            # flight_key -> [ {name, cabin_bag, checked_bag, seat} ]
    seg_seen = set()
    cur = None
    name_re = re.compile(r"^(?:Mr|Mrs|Ms|Mstr|Master|Miss|Dr)\.?\s+[A-Z]", re.I)
    iata_re = re.compile(r"^[A-Z]{3}\s*-\s*[A-Z]{3}$")
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", pax_tbody, re.S | re.I):
        cells = _cells(tr)
        if not cells:
            continue
        # locate the Segment cell (IATA-IATA); fields run consecutively from there:
        # Seg, Flight, Ticket, FF, Cabin, Checkin, ...
        si = next((i for i, c in enumerate(cells) if iata_re.match(c)), None)
        # passenger name = a cell with a title prefix
        nm = next((c for c in cells if name_re.match(c)), "")
        if nm:
            cur = {"name": re.sub(r"\s+", " ", nm).strip(), "ticket_no": "Not specified",
                   "cabin_bag": "Not specified", "checked_bag": "Not specified", "seat": ""}
            passengers.append(cur)
        if si is None:
            continue
        seg = cells[si]
        flt = cells[si + 1] if si + 1 < len(cells) else ""
        tkt = cells[si + 2] if si + 2 < len(cells) else ""
        # COLUMN OFFSETS DIFFER BY ROW TYPE. On a name row the FFNo cell is
        # present (si+3), so Cabin is si+4. On a continuation row Name/Image/FFNo
        # are rowspan'd away, so every field shifts one earlier and Cabin is si+3.
        # The old code always used si+4 — harmless only because baggage was
        # assigned once on the name row; reading per-SEGMENT baggage (2026-07-30)
        # makes the distinction matter, so it is handled properly here.
        _cab_i = (si + 4) if nm else (si + 3)
        cabin = cells[_cab_i] if _cab_i < len(cells) else ""
        # checked allowance: usually the Checkin column (next one along); some
        # carriers (e.g. Air Arabia / Himalaya) put it in Extra-Checkin instead.
        checked = ""
        for j in (_cab_i + 1, _cab_i + 2):
            if j < len(cells) and cells[j].strip():
                checked = cells[j]
                break
        klass = next((c for c in cells if re.fullmatch(r"(?i)economy|business|first|premium\s*economy", c)), "")
        # Seat column offsets (confirmed against real Alhind source PNR <ref>):
        # First/name row: Seg(si)·Flight(si+1)·Ticket(si+2)·FFNo(si+3)·Cabin(si+4)·
        #   Checkin(si+5)·ExtraCheckin(si+6)·ExtraCabin(si+7)·Meal(si+8)·Seat(si+9)
        # Continuation rows (2nd segment, return leg): Name, Image, and FFNo are
        #   rowspan'd and absent — Meal and Seat ARE present, just shifted one earlier:
        #   Seg(si)·Flight(si+1)·Ticket(si+2)·Cabin(si+3)·Checkin(si+4)·
        #   ExtraCheckin(si+5)·ExtraCabin(si+6)·Meal(si+7)·Seat(si+8)
        # Collect all per-segment seats and join with " / " for multi-leg bookings.
        if nm and si + 9 < len(cells):
            seat = _valid_seat(cells[si + 9])
            if cur and seat:
                cur["seat"] = seat
        elif not nm and cur and si + 8 < len(cells):
            # continuation row: FFNo absent (rowspan'd), seat shifts to si+8
            seat = _valid_seat(cells[si + 8])
            if seat:
                cur["seat"] = (cur["seat"] + " / " + seat) if cur["seat"] else seat
        if cur and cur["ticket_no"] == "Not specified":
            cur["ticket_no"] = tkt or "Not specified"
            cur["cabin_bag"] = cabin or "Not specified"
            cur["checked_bag"] = checked or "Not specified"
        dep_i, arr_i = re.split(r"\s*-\s*", seg)
        key = _flight_key(flt)
        # PER-SEGMENT pax record for this row (2026-07-30). Alhind's passenger
        # table has one row PER SEGMENT per passenger, so extra baggage bought on
        # a single leg — or a different seat per leg — is right here in the source.
        # Keyed by flight so the generator can attach it to the matching leg.
        _row_seat = _valid_seat(cells[si + 9] if (nm and si + 9 < len(cells))
                               else (cells[si + 8] if (not nm and si + 8 < len(cells)) else ""))
        seg_pax.setdefault(key, []).append({
            "name": (cur or {}).get("name", ""),
            "cabin_bag": cabin or "",
            "checked_bag": checked or "",
            "seat": _row_seat,
        })
        if key not in seg_seen:
            seg_seen.add(key)
            seg_flightseq.append((key, dep_i.strip(), arr_i.strip(),
                                  klass.title() if klass else default_class))
    iata_by_flight = {k: (di, ai, cl) for (k, di, ai, cl) in seg_flightseq}
    d["passengers"] = passengers or [{"name": "Not specified", "ticket_no": "Not specified",
                                      "cabin_bag": "Not specified", "checked_bag": "Not specified", "seat": ""}]

    # ── travel-details table (first <tbody> after the 'Travel Details' heading) ──
    tdi = html.find("Travel")
    tdi = html.find("Travel Details", tdi if tdi > 0 else 0)
    travel_html = html[tdi:] if tdi >= 0 else html
    travel_tbody = _m(travel_html, r"<tbody[^>]*>(.*?)</tbody>", 1, re.S | re.I)
    flights = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", travel_tbody, re.S | re.I):
        cells = _cells(tr)
        if len(cells) < 6:
            continue
        # identify columns by content (robust to minor shifts)
        flt_cell = next((c for c in cells if re.search(r"[A-Z0-9]{1,3}\s*-\s*[A-Z0-9]{2,5}", c)
                         and re.search(r"\d", c)), "")
        key = _flight_key(flt_cell)
        di, ai, cl = iata_by_flight.get(key, ("", "", default_class))
        # city/airport blocks = cells containing ' - '
        # Airport cells contain ' - ' (e.g. 'Islamabad - Islamabad Intl'). EXCLUDE the
        # flight-number cell ('PA - 270') which also contains ' - ' — otherwise it gets
        # read as the origin airport and scrambles the whole itinerary.
        ap_cells = [c for c in cells
                    if " - " in c and not re.search(r"\d{1,2}:\d{2}", c)
                    and c != flt_cell
                    and not re.fullmatch(r"\s*[A-Z0-9]{1,3}\s*-\s*[A-Z0-9]{2,5}\s*", c)]
        origin = ap_cells[0] if ap_cells else ""
        dest = ap_cells[1] if len(ap_cells) > 1 else ""
        # times + dates: scan whole row in order
        times = re.findall(r"\b(\d{1,2}:\d{2})\b", " ".join(cells))
        dates = re.findall(r"\d{1,2}-[A-Za-z]{3}-\d{4}", " ".join(cells))
        op = cells[-1] if cells else ""
        flights.append({
            "flight_no": _norm_flight(flt_cell), "airline": op.strip() or "",
            "dep_iata": di, "arr_iata": ai,
            "dep_city": _city(origin), "arr_city": _city(dest),
            "dep_airport": _airport(origin), "arr_airport": _airport(dest),
            # 2026-07-17: Alhind embeds each airport's terminal INSIDE its own
            # Origin/Destination table cell ("Riyadh - King Khaled Intl <p>Terminal
            # : 5</p>"). Pull the departure terminal from the origin cell and the
            # ARRIVAL terminal from the destination cell (previously only origin).
            "terminal": _terminal(origin), "arr_terminal": _terminal(dest),
            "dep_time": times[0] if times else "", "dep_date": to_ddmon(dates[0]) if dates else "",
            "arr_time": times[1] if len(times) > 1 else "", "arr_date": to_ddmon(dates[1]) if len(dates) > 1 else (to_ddmon(dates[0]) if dates else ""),
            "cabin": cl, "duration": "",
            # per-leg pax baggage/seat harvested from this flight's own row(s)
            "pax": seg_pax.get(key, []),
        })
    d["flights"] = flights
    return _finalize(d, ctx)


# ═════════════════════════════════════════════════════════════════════════
# 2. AKBAR TRAVELS — Drive PDF text (best-effort; tune with a real PDF)
# ═════════════════════════════════════════════════════════════════════════
# A 2-character IATA airline designator comes in exactly three shapes:
#   LL  (SV, TK, XY)   LD  (F3, G9, U2)   DL  (9P, 6E)
# The flight-number regexes below MUST accept all three. The historical
# `[0-9]?[A-Z]{1,2}` group silently missed the LD (letter-then-digit) shape —
# it matched only the leading letter and then failed on the digit — so codes
# like Air Arabia "G9" and Flyadeal "F3 310" came back empty and the segment
# was flagged "missing flight number". Use this constant everywhere instead.
_IATA_DESIG = r"(?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z])"

# Countries that bleed into the "Operated by:" cell — see _akbar_airline below.
# The From/To date column renders as "Mon, 24 Aug 26". When pdfplumber puts it
# on the same line as the "Operated by:" cell, cutting at the first comma leaves
# the WEEKDAY glued to the carrier — real booking 8CP5SK shipped with
# "OPERATED BY: Saudi Mon". No airline's name ends in a weekday, so strip it.
_WEEKDAY_TAIL = re.compile(
    r"\s+(?:Mon|Tue|Tues|Wed|Weds|Thu|Thur|Thurs|Fri|Sat|Sun)\.?\s*$", re.I)

# The From/To column's AIRPORT NAME can bleed into the same cell. Real booking
# AS261349396 renders "Operated by:Saudi International Airport , ..." with the
# carrier's own continuation ("Airline") on the next line, which shipped as
# "OPERATED BY: Saudi International Airport Airline" - a carrier that does not
# exist. No airline's name contains "Airport", so cut the value there (and drop
# the International/Domestic/Regional qualifier in front of it) before the
# continuation line is re-joined. "Saudi International Airport" -> "Saudi",
# + "Airline" -> "Saudi Airline", which is what the fare block states.
_AIRPORT_TAIL = re.compile(
    r"\s*(?:\b(?:International|Domestic|Regional)\b\s*)?\bAirports?\b.*$", re.I)

_COUNTRY_TAIL = re.compile(
    r"\s*(?:Saudi\s*Arabia|Pakistan|India|T[uü]rkiye|Turkey|United\s*Arab\s*Emirates|"
    r"Qatar|Kuwait|Bahrain|Oman|Egypt|Jordan|Nepal|Bangladesh|Sri\s*Lanka|Maldives|"
    r"Indonesia|Malaysia|Azerbaijan|Georgia|Ethiopia|Kenya|Morocco|Tunisia)\s*$", re.I)


# Countries the From/To columns print ("Germany,", "USA,") that can bleed onto the end of the carrier cell, in addition to
# _COUNTRY_TAIL (the Gulf/South-Asia set). Real booking AS261969749 printed "AMERICAN USA," and "Gulf Air Germany, Mon, 14 Dec 26".
# A country is stripped only when it sits where the From-cell's country line lands: directly before a comma that ends the
# line, or before a ", <weekday>, <date>" cell - and never when that would leave only a generic word, so "Air France",
# "Air China" and "Air Canada" keep their country.
_BLEED_COUNTRIES = ("United States", "United Kingdom", "USA", "UK", "Germany", "France", "Italy", "Spain", "Netherlands",
                    "Switzerland", "Austria", "Belgium", "Greece", "Ireland", "Portugal", "Sweden", "Norway", "Denmark",
                    "Finland", "Poland", "Russia", "China", "Japan", "South Korea", "Hong Kong", "Taiwan", "Thailand",
                    "Singapore", "Philippines", "Vietnam", "Australia", "New Zealand", "Canada", "Mexico", "Brazil",
                    "South Africa", "Kenya", "Uganda", "Tanzania", "Iraq", "Iran", "Lebanon", "Syria", "Yemen", "Sudan",
                    "Algeria", "Libya", "Cyprus", "Malta", "Kazakhstan", "Uzbekistan", "Azerbaijan")
_GENERIC_CARRIER_WORDS = {"air", "fly", "airline", "airlines", "airways", "aviation", "international", "intl"}
_DATE_CELL = re.compile(r"\s*,\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\s*,\s*\d{1,2}\s+[A-Za-z]{3}\s+\d{2,4}")


def _strip_bleed_country(val, after):
    """`after` = the rest of the line following the captured carrier text."""
    # ", " + end of line, or a run of further country cells that also end the line (", USA," when both ends are US)
    if not (re.match(r"\s*,(?:\s*[A-Za-z][A-Za-z ]*,)*\s*$", after) or _DATE_CELL.match(after)):
        return val
    for c in sorted(_BLEED_COUNTRIES, key=len, reverse=True):
        if re.search(r"\s" + re.escape(c) + r"\s*$", val, re.I):
            rest = re.sub(r"\s+" + re.escape(c) + r"\s*$", "", val, flags=re.I).strip()
            if rest and [w for w in rest.lower().split() if w not in _GENERIC_CARRIER_WORDS]:
                return rest
            return val
    return val


def _akbar_airline(detail):
    """Operating carrier out of an Akbar ticket's 'Operated by:' cell.

    Two real-world complications, both confirmed on actual pdfplumber output:

      1. pdfplumber splits the label across lines — the Flyadeal Ticket-Copy
         renders "Operated , Thu, 23 Jul 26 (02h:10m) Thu, 23 Jul 26\\nby:Flyadeal
         Saudi Arabia," — so a contiguous "Operated by:" match misses it entirely.
         Up to a line of junk is tolerated between the two words.

      2. The value is MULTI-WORD ("Air Sial", "Air Arabia", "Fly Jinnah"), but the
         neighbouring From/To column's country can be linearised onto the same line
         ("by:Flyadeal Saudi Arabia,"). Capturing one word truncated "Air Sial" to
         "Air" (a factual error on a client document, PNR A052SF); capturing the
         whole line would have made Flyadeal into "Flyadeal Saudi Arabia".
         So: take the line, cut at the first comma, then strip a trailing country.

    Returns "" when nothing parses. That is deliberate — the previous "IndiGo"
    default silently stamped a real airline's name onto other carriers' tickets
    (§7 never fabricate); a blank renders as N/A, which is merely incomplete.
    """
    m = re.search(r"Operated\b[\s\S]{0,80}?\bby\s*:?\s*([A-Za-z][A-Za-z .'&-]*)", detail)
    if not m:
        # Some Ticket-Copy layouts carry NO "Operated by:" line at all — the
        # carrier sits on its own line in the fare block, between the
        # "Travel Class ..." header and the cabin line (confirmed on the real
        # Air Arabia JED-SHJ-KTM ticket and on the Flyadeal fixture):
        #     Travel Class Product Class
        #     Air Arabia
        #     Economy BASIC FARE
        # Anchoring on both neighbours keeps this tight enough that a stray
        # line cannot be mistaken for a carrier; no match still returns "".
        m = re.search(r"Travel\s*Class[^\n]*\n\s*([A-Za-z][A-Za-z .'&-]{2,30}?)\s*\n"
                      r"\s*(?:Economy|Business|First|Premium)\b", detail)
    if not m:
        return ""
    val = m.group(1).split(",")[0]
    val = _WEEKDAY_TAIL.sub("", val.strip())
    val = _AIRPORT_TAIL.sub("", val.strip())
    val = _COUNTRY_TAIL.sub("", val.strip())
    val = _strip_bleed_country(val.strip(), detail[m.end():].split("\n", 1)[0])
    # The cell can WRAP: real booking 8CP5SK renders
    #     Operated by:Saudi Mon, 24 Aug 26 (02h:45m) Egypt, Mon, 24 Aug 26
    #     Airline Saudi Arabia,
    # so the carrier "Saudi Airline" is split across two lines and only "Saudi"
    # survives the cut above. Pull the continuation back when the following line
    # STARTS with a carrier-suffix word; anything else is a different column and
    # is left alone.
    #
    # 2026-09-30: Riyadh Air (RX, booking AS261599740) wraps the same way but its
    # continuation is the bare word "Air":
    #     Operated by:Riyadh , Sat, 10 Oct 26 (08h:00m) Airport , Sun, 11 Oct 26
    #     Air
    # so the document named the operator "Riyadh" — a city, not a carrier. "Air"
    # is matched ONLY when it is the whole continuation line: the To-column's
    # "Airport , ..." also begins with those three letters, and swallowing that
    # would put an airport back in the carrier field (the 2026-08-20 defect).
    _rest = detail[m.end():]
    _cont = (re.match(r"[^\n]*\n\s*(Airlines?|Airways|Aviation)\b", _rest)
             or re.match(r"[^\n]*\n\s*(Air)\s*$", _rest, re.M))
    if _cont and val:
        val = f"{val} {_cont.group(1)}"
    elif val and val.split()[-1].lower() not in _GENERIC_CARRIER_WORDS:
        # Real booking AS261969749 wraps the cell across a "Terminal 3" line:
        #     by:AMERICAN USA,
        #     Terminal 3
        #     AIRLINES Terminal 0
        # so the suffix sits TWO lines down (and in capitals). Look at the next two lines only, stop at anything that
        # starts another cell, and accept a suffix word only when it STARTS the line.
        for _ln in _rest.split("\n")[1:4]:
            if re.search(r"Airline\s*Ref|Operated|Layover", _ln):
                break
            _sx = re.match(r"\s*(Airlines?|Airways|Aviation)\b", _ln, re.I)
            if _sx:
                val = f"{val} {_sx.group(1)}"
                break
    if val and val.isupper():
        val = val.title()           # the ticket prints some carriers in capitals ("AMERICAN AIRLINES")
    val = re.sub(r"\s+", " ", val).strip(" .-")
    # The From column's AIRPORT NAME can sit between the carrier and "Airport":
    # real booking AS261958860 (return leg) renders
    #     Operated by:Riyadh Heathrow Airport , Fri, 22 Jan 27 ...
    #     Air
    # which cuts to "Riyadh Heathrow" and re-joins to "Riyadh Heathrow Air" - a
    # carrier that does not exist. The fare block states the carrier on its own
    # ("Riyadh Air Adult 7 Kg Cabin Bag"). Prefer that spelling, but ONLY when it
    # starts with the same word as what we parsed and the parsed value has extra
    # words the fare block does not, so a differently-worded carrier is never
    # overwritten and nothing is invented.
    _fm = (re.search(r"Travel\s*Class[^\n]*\n\s*([A-Za-z][A-Za-z .'&-]{2,30}?)\s+(?:Adult|Child|Infant)\b", detail)
           or re.search(r"Travel\s*Class[^\n]*\n\s*([A-Za-z][A-Za-z .'&-]{2,30}?)\s*\n\s*(?:Economy|Business|First|Premium)\b", detail))
    if _fm and val:
        _fare = re.sub(r"\s+", " ", _fm.group(1)).strip(" .-")
        _fw, _vw = _fare.lower().split(), val.lower().split()
        if len(_fw) >= 2 and _fw[0] == _vw[0] and set(_vw) - set(_fw):
            val = _fare
        # 2026-12-07 (H6SI3J, Air India Express): the "Operated by" cell wrapped as "Air India Airport , ..." /
        # "Express India," - the airport bleed cut it to "Air India" (and the country strip to "Air"). When what we
        # parsed is the START of the fare block's carrier, word for word, the fare block's full name is the carrier.
        elif len(_fw) > len(_vw) and _fw[:len(_vw)] == _vw:
            val = _fare
    # 2026-12-21 (8B3BKC, Qatar Airways PKX->DOH): the cell wrapped as "Operated by:Qatar Airport , ..." / "Airways Qatar,";
    # the airport cut left "Qatar", which the country strip then removed, so NOTHING was left and the card had no
    # carrier. When the parse ends empty, the fare block's own carrier line for this flight is the carrier.
    elif _fm and not val:
        val = re.sub(r"\s+", " ", _fm.group(1)).strip(" .-")
    # An airline name is at most a few words; anything longer means the column
    # bled and the tail is not part of the carrier's name.
    return " ".join(val.split()[:4])


def _akbar_direction_bags(t):
    """Per-direction baggage, keyed ONWARD / RETURN.

    Akbar states each direction's real allowance in a "Traveler(s) Information"
    block introduced by a bare ONWARD / RETURN heading:

        RETURN
        Code Name Ticket No.
        ...
        Carry-On :Adult 1 PC : 1 Piece equal 7 Kg
        Baggage Allowance : Adult - 1 PC | 1 Piece equal 23 Kg

    These blocks are NOT inside the direction's own "Airline Ref :" slice --
    booking AS261349396 puts both flight tables first and both traveller blocks
    after them, so slicing on Airline Ref gave the outbound leg nothing and the
    inbound leg the OUTBOUND block. Slice on the headings instead, which both
    observed layouts carry. A block can also repeat EMPTY before the populated
    copy (booking AS261347760), so take the first value that says something.

    Returns {} when the document has no such headings; the caller then falls
    back to the booking-level values, exactly as before this existed.
    """
    out = {}
    heads = list(re.finditer(r"(?m)^[ \t]*(ONWARD|RETURN)[ \t]*$", t))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(t)
        stop = re.search(r"(?m)^[ \t]*Base\s+Fare\b", t[h.end():end])
        blk = t[h.end(): h.end() + stop.start()] if stop else t[h.end():end]
        cab = _akbar_first_value(r"(?m)^[ \t]*Carry-?On[ \t]*:[ \t]*([^\n]*)", blk)
        chk = _akbar_first_value(r"(?m)^[ \t]*Baggage[ \t]*Allowance[ \t]*:[ \t]*([^\n]*)", blk)
        cur = out.setdefault(h.group(1).upper(), ["", ""])
        cur[0] = cur[0] or cab
        cur[1] = cur[1] or chk
    return {k: tuple(v) for k, v in out.items() if any(v)}


def _akbar_first_value(pattern, text):
    """First NON-BLANK value for a repeated labelled field inside one segment.

    Akbar repeats the "Traveler(s) Information / Baggage" block within a single
    direction, and on a split-carrier booking the first copy is EMPTY
    ("Carry-On :" / "Baggage Allowance :" with nothing after the colon) while a
    later copy carries the real allowance. Taking the first match would render a
    blank; taking the last would break the single-block layouts. Take the first
    that actually says something.
    """
    import re as _re
    for v in _re.findall(pattern, text):
        v = v.strip().strip(":|-").strip()
        if v:
            return v
    return ""


def akbar_terminals_from_words(words):
    """Per-segment departure/arrival terminals, attributed by X-POSITION.

    Akbar's flight table has "From (Terminal)" and "To (Terminal)" columns. A
    stated terminal renders as a bare "Terminal <n>" token BELOW its column and
    an unstated one renders as nothing at all, so in the flattened text the
    token is unattributable — that is why Akbar terminals have been left blank
    since 2026-07-17 (guessing once put the fragment "North" on the wrong side).

    In the PDF itself it is not ambiguous: the token's left edge lines up with
    its column's header. Real booking AS261379552 (RUH<->CCJ) proves both
    directions — segment 1's token sits at the From column's x0 (Riyadh is the
    departure) and segment 2's at the To column's x0 (Riyadh is the arrival),
    while Calicut, which states no terminal, contributes no token at all.

    `words` is pdfplumber's extract_words() output for one page, or the
    concatenation across pages with a distinct `page` key. Returns a list of
    {"dep": str, "arr": str}, one per flight table, in document order.

    Attribution is deliberately strict: a token is claimed only when its left
    edge is within X_TOL of exactly ONE column header. Anything else is left
    blank, because a blank terminal is incomplete while a wrong one sends a
    passenger to the wrong building (§7).
    """
    X_TOL = 12.0          # points; the token and its header share a left edge
    out = []
    # Column headers repeat once per flight table. Group them by row (top).
    heads = {}
    for w in words:
        if w.get("text") not in ("From", "To"):
            continue
        key = (w.get("page", 0), round(float(w["top"]), 1))
        heads.setdefault(key, {})[w["text"]] = float(w["x0"])
    tables = sorted((k for k, v in heads.items() if "From" in v and "To" in v))
    for i, key in enumerate(tables):
        nxt = tables[i + 1] if i + 1 < len(tables) else None
        col = heads[key]
        dep, arr = "", ""
        for w in words:
            if w.get("text") != "Terminal":
                continue
            pos = (w.get("page", 0), round(float(w["top"]), 1))
            if pos <= key or (nxt and pos >= nxt):
                continue                       # belongs to another table
            near_dep = abs(float(w["x0"]) - col["From"]) <= X_TOL
            near_arr = abs(float(w["x0"]) - col["To"]) <= X_TOL
            if near_dep == near_arr:
                continue                       # ambiguous or matches neither
            # pdfplumber tokenises "Terminal 2" as two words; take the value
            # sitting immediately to the right on the SAME row.
            val = ""
            for v in words:
                if v is w or v.get("page", 0) != w.get("page", 0):
                    continue
                if abs(float(v["top"]) - float(w["top"])) > 2.0:
                    continue
                if float(v["x0"]) < float(w["x1"]):
                    continue
                cand = (v.get("text") or "").strip(" .,;:")
                if cand and len(cand) <= 4:
                    val = cand
                break
            if not val:
                continue
            if near_dep and not dep:
                dep = val
            elif near_arr and not arr:
                arr = val
        out.append({"dep": dep, "arr": arr})
    return out


def akbar_codes_from_words(words):
    """Per-segment departure/arrival AIRPORT CODES, attributed by X-POSITION (same idea as the terminals).

    Every flight table prints "<City> [IATA]" under "From (Terminal)" and under "To (Terminal)". The flattened text
    cannot say which code belongs to which side (on a return leg the table even lists the arrival first), and the route
    header it was matched against breaks on any city spelled unexpectedly - real booking AS261969749 writes US cities as
    "New York, NY" / "Dallas, TX", so the header lookup found nothing, kept searching BACKWARDS into the previous table and
    printed a departure airport from the wrong flight (BAH for a JFK departure). The position of the bracket token in the
    PDF is unambiguous: From-column codes sit left of the midpoint between the two column headers, To-column codes right.

    Returns one {"dep": IATA, "arr": IATA} per flight table, in document order. A side is filled only when exactly ONE
    distinct code sits on it; otherwise it is left blank and the caller keeps its other evidence (never guessed).
    """
    heads = {}
    for w in words:
        if w.get("text") not in ("From", "To"):
            continue
        key = (w.get("page", 0), round(float(w["top"]), 1))
        heads.setdefault(key, {})[w["text"]] = float(w["x0"])
    tables = sorted(k for k, v in heads.items() if "From" in v and "To" in v)
    out = []
    for i, key in enumerate(tables):
        nxt = tables[i + 1] if i + 1 < len(tables) else None
        col = heads[key]
        mid = (col["From"] + col["To"]) / 2.0
        dep, arr = [], []
        for w in words:
            m = re.fullmatch(r"\[([A-Z]{3})\]", (w.get("text") or "").strip())
            if not m:
                continue
            pos = (w.get("page", 0), round(float(w["top"]), 1))
            if pos <= key or (nxt and pos >= nxt):
                continue
            (dep if float(w["x0"]) < mid else arr).append(m.group(1))
        dep, arr = list(dict.fromkeys(dep)), list(dict.fromkeys(arr))
        out.append({"dep": dep[0] if len(dep) == 1 else "", "arr": arr[0] if len(arr) == 1 else ""})
    return out


_NAME_TITLE = re.compile(r"(?:Mr|Mrs|Ms|Mstr|Master|Miss|Dr)\.?", re.I)


def akbar_names_from_words(words):
    """Passenger names from a Traveler table that has an "ADDITIONAL ADD-ONS" column, attributed by X-POSITION.

    2027-01-01: when a meal is bought, Akbar prints it in a column beside the name, so the flattened line reads
    "Mr. <name> Standard meal" or "Mr. <name> - 0.00". The name pattern needs a ticket number or the end of the line
    there, so no name was found and the ticket flagged "Passenger name missing". Where the meal text ends and the name
    begins cannot be told from the line; in the PDF the Name column and the next column have their own left edges.

    Returns [] (caller keeps the text-based names) when there is no add-on column, and also when a table is not fully
    understood - a row in the Name column without a title (a wrapped name), or a table that runs off the page.
    """
    rows = {}
    for w in words:
        rows.setdefault((w.get("page", 0), round(float(w["top"]))), []).append(w)
    keys = sorted(rows)
    for k in keys:
        rows[k].sort(key=lambda w: float(w["x0"]))
    names = []
    for i, k in enumerate(keys):
        head = rows[k]
        txt = [w["text"] for w in head]
        if txt[:2] != ["Code", "Name"] or len(txt) < 3:
            continue
        if not any("ADD-ONS" in [w["text"] for w in rows[j]] for j in keys[max(0, i - 3):i] if j[0] == k[0]):
            continue
        left, right = float(head[1]["x0"]) - 3, float(head[2]["x0"]) - 3
        closed = False
        for j in keys[i + 1:]:
            if j[0] != k[0]:
                break
            if rows[j][0]["text"] in ("Baggage", "Carry-On", "Base"):
                closed = True
                break
            cell = [w["text"] for w in rows[j] if left <= float(w["x0"]) < right]
            if not cell:
                continue
            if len(cell) < 2 or not _NAME_TITLE.fullmatch(cell[0]):
                return []
            names.append(" ".join(cell))
        if not closed:
            return []
    first = {}
    for n in names:                       # the table repeats per direction / per copy of the ticket
        first.setdefault(n.upper(), n)
    return list(first.values())


# 2026-12-07 (Saudia RUH->MNL, AS261997991): Akbar printed the "Ticket No." cell as a LETTERS-AND-DIGITS value
# ("A2EA6797E5"-shape) instead of the usual all-digit e-ticket, so the digit patterns found nothing and the PDF said
# "N/A" although the ticket states a value. Read ONLY as a last resort (no digit ticket anywhere), ONLY inside a
# Traveler block that has a "Ticket No." header, ONLY as the last token of its line (alone, or after the passenger's
# name), mixed letters AND digits, 8-14 characters, and never one of the booking's own references. Kept verbatim.
_ALNUM_TICKET = r"(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])[A-Z0-9]{8,14}"


def _akbar_alnum_tickets(t):
    refs = set(re.findall(r"\b(AS\d{6,})\b", t)) \
        | set(re.findall(r"(?:Airline|CRS)\s*Ref\s*:\s*([A-Z0-9]{5,13})\b", t))
    out = []
    for blk in re.finditer(r"Traveler[\s\S]*?(?=Base\s*Fare|Airline\s*Ref|\Z)", t):
        b = blk.group(0)
        if not re.search(r"Ticket\s*No", b):
            continue
        b = b[re.search(r"Ticket\s*No\.?", b).end():]
        for m in re.finditer(r"(?m)^(?:[ \t]*(?:Mr|Mrs|Ms|Mstr|Master|Miss|Dr)\.?\s+[A-Z][A-Z .'\-]+?[ \t]+)?[ \t]*("
                             + _ALNUM_TICKET + r")[ \t]*$", b):
            if m.group(1) not in refs:
                out.append(m.group(1))
    return out


def extract_akbar(pdf_text, ctx=None):
    """Akbar Travels. Source is read PRIMARILY from the PDF attached directly
    to the 'Booking Success' email ('Ticket Copy' layout — ONWARD/RETURN
    headers, 4-digit years e.g. '08 Jul 2026', a plain 'Flight Number'
    column, 'Stops' duration shown in parens), with the legacy Drive-folder
    PDF as fallback ('Airline Ref :' segment headers, 2-digit years e.g.
    '08 Jul 26', 'FlightNo (Aircraft)', 'Layover Time :'). Both date formats
    and both flight-number formats are handled below.

    2026-06-18 fix: the original version only matched 2-digit years and a
    '(Aircraft)' suffix after the flight number. Against the new Ticket-Copy
    layout that silently corrupted the flight number (it matched a fragment
    of the date instead, e.g. 'ul 26' out of '...Jul 2026...') AND made the
    return leg fail validation and get DROPPED entirely — producing a
    confirmed PDF that showed only the outbound leg and mislabeled a round
    trip as ONE-WAY. Fixed by: (a) accepting 2- or 4-digit years, (b)
    anchoring the flight number on the 'Flight Number' label first (with a
    month-name sanity guard) before falling back to the legacy parenthetical
    pattern, and (c) never silently dropping a segment the document clearly
    contains — an incomplete segment is still appended so qc_check() flags
    it for manual review instead of an incomplete itinerary going out as if
    it were complete."""
    if not pdf_text:
        raise ValueError("Akbar source document not found / unreadable")
    t = pdf_text
    d = {"portal": "Akbar Travels"}
    # Riyadh Air prints a 13-character locator ("RX1223C7Z6A2W", real booking
    # AS261958860). The old {5,7} cap SILENTLY kept only the first seven characters
    # ("RX1223C") - a wrong reference on a client document (§7), and the per-segment
    # `\b` match below failed so each flight lost its own reference too.
    d["pnr"] = _m(t, r"Airline\s*Ref\s*:?\s*([A-Z0-9]{5,13})\b")
    d["crs_ref"] = _m(t, r"CRS\s*Ref\s*:?\s*([A-Z0-9]{5,13})\b")
    # booking_ref + booked_on from the data row "<ref> 06 June 2026 CONFIRMED"
    mo = re.search(r"\b([A-Z]{2}\s?\d{6,})\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s+CONFIRMED", t, re.I)
    d["booking_ref"] = (re.sub(r"\s+", " ", mo.group(1)).strip() if mo else _m(t, r"Ref\.?\s*No\s*:?\s*([A-Z0-9]+)"))
    d["booked_on"] = to_ddmon(mo.group(2)) if mo else to_ddmon(_m(t, r"Date of Booking\s*:?\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})"))
    d["status"] = "Confirmed" if re.search(r"\bCONFIRMED\b", t, re.I) else ""
    default_class = (_m(t, r"\b(Economy|Business|First|Premium\s*Economy)\b") or "Economy").title()
    # Baggage strings vary ('Adult 07 Kg' OR 'Adult 1Pc : 1 BAG UP TO 7 KG' OR the
    # Ticket-Copy layout's 'Cabin Baggage' / 'Check-In Baggage' labelled columns).
    # Capture the raw allowance line; the generator's _norm_bag pulls the kg out.
    # Every labelled pattern is LINE-ANCHORED and requires the colon. Both were
    # optional before, and on real booking AS261349396 that let the fare-rules
    # sentence "...regarding carry-on baggage / allowance details..." satisfy
    # `Carry-On` (the helper searches case-INSENSITIVELY) and `Baggage
    # Allowance` -- the card shipped reading "CABIN: baggage". The colon-less
    # forms are column HEADERS ("Travel Class Check-In Baggage Cabin Baggage"),
    # never values, so demanding the colon also stops a header being read as an
    # allowance.
    cabin = (_m(t, r"(?m)^[ \t]*Cabin[ \t]*Baggage[ \t]*:[ \t]*\n?[ \t]*(Adult[^\n]*)")
             or _m(t, r"(?m)^[ \t]*Carry-?On[ \t]*:[ \t]*([^\n]+)")
             or _m(t, r"Adult\s+(\d+\s*K[gG])")
             # Ticket-Copy layouts with no labelled baggage block state it inside
             # the Traveler row instead: "20 Kg 1 Piece, Cabin-07Kg + 1 Personal
             # item". Only reached when every labelled pattern above missed.
             or _m(t, r"Cabin\s*[-:]?\s*(\d+\s*K[gG])") or "Not specified")
    checked = (_m(t, r"(?m)^[ \t]*Check-?In[ \t]*Baggage[ \t]*:[ \t]*\n?[ \t]*(Adult[^\n]*)")
               or _m(t, r"(?m)^[ \t]*Baggage[ \t]*Allowance[ \t]*:[ \t]*([^\n]+)")
               or _m(t, r"Adult\s*-\s*(\d+\s*K[gG])")
               or _m(t, r"(\d+\s*K[gG])\s+\d+\s*Piece") or "Not specified")

    names, seen = [], set()
    # 2026-06-22 fix (Saudia Business Class layout, <ref>): some layouts
    # put the passenger's name and ticket number on the SAME line
    # ("Mr. <name> <ticket-no>") rather than name-alone-at-end-of-line.
    # The old end-anchor (\s*$) never matched that case, so name extraction
    # returned nothing -> qc_check() correctly flagged "Passenger name
    # missing", but for the wrong underlying reason. Widened to a lookahead
    # that accepts either a trailing 10+ digit ticket number or end-of-line.
    # 2026-08-13 fix (Air Arabia G9 JED-SHJ-KTM, ref AS261308499): the Traveler
    # table can render the name and ticket number FUSED, with the baggage cell
    # trailing on the same line — "Mr. <NAME><TICKET> 20 Kg 1 Piece, Cabin-07Kg".
    # The old lookahead demanded whitespace before the ticket AND end-of-line
    # right after it, so neither branch matched, names came back empty and every
    # such booking flagged "Passenger name missing". The ticket may now follow
    # immediately (\s* not \s+) and need not end the line. The captured class
    # excludes digits, so the name still stops cleanly where the number starts.
    # 2026-12-07: a LETTERS-AND-DIGITS ticket (see _akbar_alnum_tickets) may sit at the end of the name line too.
    for nmo in re.finditer(r"(?m)\b((?:Mr|Mrs|Ms|Mstr|Master|Miss|Dr)\.?\s+[A-Z][A-Z .'\-]+?)"
                           r"(?=\s*(?:\d{3}-)?\d{10,}|\s*$|\s+" + _ALNUM_TICKET + r"\s*$)", t):
        nm = re.sub(r"\s+", " ", nmo.group(1)).strip()
        if nm.upper() not in seen:
            seen.add(nm.upper())
            names.append(nm)
    # 2027-01-01: a meal column beside the names hides some or all of them from the pattern above; the column
    # positions are then the better evidence (empty for every ticket without that column).
    names = (ctx or {}).get("names") or names
    # Ticket numbers: 'EXKT <num>' OR a plain 10+ digit number in the Traveler
    # section (Akbar's 'Ticket No.' column). Bound to that section to avoid
    # picking up fare/footer numbers.
    # 2026-08-20 fix (split-carrier round trip AS261347760): the window used to
    # run from the first "Traveler" to the first "Carry-On". On a two-airline
    # booking Akbar prints ONE Traveler table per direction, and the FIRST one
    # carries no "Ticket No." column at all ("Code Name" only) — the number lives
    # in the SECOND table, far past that first "Carry-On", so every passenger on
    # such a booking rendered "Not specified". Read every Traveler block instead,
    # each bounded by the fare table / next segment that follows it.
    trav = "".join(m.group(0) for m in re.finditer(
        r"Traveler[\s\S]*?(?=Base\s*Fare|Airline\s*Ref|\Z)", t)) or t
    # 2026-11-17 fix (Manila-Jeddah-Riyadh AS261880049): Akbar began printing the ticket number WITH the
    # airline-code dash ("065-2400567808"). Both the name lookahead and this pattern only knew a bare run
    # of 10+ digits, so the name was never terminated ("Passenger name missing") and, had it been, the
    # ticket would have kept only the last 10 digits — a silently WRONG number. The dashed form is now
    # accepted and kept verbatim; bare runs behave exactly as before.
    # A leading \b fails when the ticket is fused to the name ("DOE1234567890"),
    # because letter->digit is not a word boundary. Guard on "not a digit either
    # side" instead so both the fused and the spaced layouts are found. The rows
    # repeat once per leg, so the same ticket appears several times — dedupe
    # (order-preserving) or passenger 2 would inherit passenger 1's number.
    tickets = re.findall(r"EXKT\s*([0-9]{10,})", trav) \
        or re.findall(r"(?<![0-9])(\d{3}-\d{10}|\d{10,})(?![0-9])", trav) \
        or _akbar_alnum_tickets(t)
    tickets = list(dict.fromkeys(tickets))
    d["passengers"] = [{"name": n, "ticket_no": tickets[i] if i < len(tickets) else "Not specified",
                        "cabin_bag": cabin, "checked_bag": checked, "seat": ""}
                       for i, n in enumerate(names)] \
        or [{"name": "Not specified", "ticket_no": "Not specified",
             "cabin_bag": cabin, "checked_bag": checked}]

    # city -> IATA map. The text before '[IATA]' often carries airport/aircraft
    # words ("Indira Gandhi International Gorakhpur [GOP]"); strip those JUNK
    # tokens so the key is the clean city ("gorakhpur"). Direction comes from the
    # per-segment header line ("ONWARD Jeddah New Delhi"), not [IATA] text order.
    # 2026-07-12 fix: added "khalid"/"khaled" (King Khalid International Airport,
    # Riyadh). When pdfplumber merges the Saudia ticket table row into a single line
    # ("SV 1707 King Khalid International Airport Al-Baha [ABT]") and "king" is
    # already in JUNK but "khalid" is not, the compound remainder "khalid al-baha"
    # becomes the city2iata key. The ONWARD header says "ONWARD RIYADH AL-BAHA",
    # so lookups for "riyadh" and "al-baha" both miss -> dep/arr iata empty -> QC
    # flag "A segment is missing flight number / airport / time".
    JUNK = {"airbus", "jet", "a320", "a321", "indira", "gandhi", "international",
            "intl", "airport", "arpt", "chhatrapati", "shivaji", "maharaj", "king",
            "khalid", "khaled", "abdulaziz", "adnan", "menderes", "sabiha", "gokcen",
            "esenboga", "terminal", "non", "stop", "operated", "by", "india",
            "saudi", "arabia", "turkiye", "türkiye", "gandhinagar"}
    city2iata, city2disp = {}, {}
    # 2026-06-22 fix (<ref>): widened to allow a hyphen/apostrophe in the
    # city name. "Al-Baha [ABT]" was being captured as just "Baha" (the regex
    # stopped at the hyphen), so the route header's "Al-Baha" text never
    # matched any known key -> arr_iata (and dep_iata on the return leg) came
    # back empty. This was the direct cause of the QC flag.
    for cty, code in re.findall(r"([A-Za-z][A-Za-z .\-']+?)\s*\[([A-Z]{3})\]", t):
        words = [w for w in cty.split() if w.lower() not in JUNK]
        if not words:
            continue
        name = " ".join(words)
        k = name.lower()
        city2iata[k] = code
        city2disp[k] = name
        # 2026-07-12 fix (robustness): when pdfplumber merges airport-name words
        # that survive JUNK filtering with the actual city name (e.g. "khalid
        # riyadh"), the ONWARD header uses just the city ("riyadh"). Also add
        # the last word of compound keys as a standalone fallback so the lookup
        # succeeds even when the airport name leaks into the key.
        if len(words) > 1:
            last = words[-1].lower()
            if last not in city2iata:
                city2iata[last] = code
                city2disp[last] = words[-1]
    known = sorted(city2iata.keys(), key=len, reverse=True)
    MON = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    MONTH_WORDS = {"jan", "feb", "mar", "apr", "may", "jun",
                   "jul", "aug", "sep", "oct", "nov", "dec"}

    def _split_cities_line(line):
        # Multi-city bookings label segments "TRIP 1" / "TRIP 2" instead of
        # ONWARD/RETURN (first seen on AS261373110, RUH-HKT out / BKK-RUH back,
        # 2026-08-24). Same header shape, different word — strip either.
        line = re.sub(r"^\s*(?:ONWARD|RETURN|TRIP\s*\d+)\s+", "", line.strip(), flags=re.I)
        # 2026-07-06 fix: pdfplumber may render the Akbar Ticket-Copy arrow
        # image as a Unicode arrow character (e.g. →) between city names.
        # Normalise any such character to a plain space so city matching works.
        line = re.sub(r"[\u2192-\u21ff\u27a1\u25b6\u25ba]+", " ", line).strip()
        for dc in known:
            if line.lower().startswith(dc) and line[len(dc):].strip():
                return dc, line[len(dc):].strip().lower()
        return None, None

    def _airport_phrase_city(phrase):
        """'london heathrow airport , gb' -> 'london' (registered so the card shows a city)."""
        left = phrase.split(",")[0].strip().lower()
        words_ = re.sub(r"[^a-z'\-]+", " ", left).split()
        if not words_:
            return None
        # "new york, ny" -> "new york"; "london heathrow airport , gb" -> "london" (an airport phrase keeps only its city word)
        k = words_[0] if "airport" in words_ else " ".join(words_)
        city2disp.setdefault(k, k.title())
        return k

    def _iata_from_codes(prev_lines, detail, dep_iata, arr_iata, dep_c, arr_c):
        """Fill a missing airport code from the segment's own [IATA] tokens.

        Real booking AS261958860 (RUH-LHR-RUH, Riyadh Air). For a UK airport Akbar
        prints the AIRPORT NAME and the COUNTRY where every other city has a city
        name: the route header reads "ONWARD Riyadh LONDON HEATHROW AIRPORT , GB"
        and the table cell "GB [LHR]". So "london heathrow airport , gb" is never a
        key in city2iata (only "gb" is), the outbound leg lost its arrival code and
        the return, whose header STARTS with the unknown name, lost both.

        The segment's table holds exactly two codes. When one side of the route
        header is a known city, that side's code is known, and the other code in the
        table is the other side - no guessing between two possible readings. More
        or fewer than two distinct codes, or no known side, change nothing (the
        caller then lets qc_check() flag the leg for a person, as before).
        """
        body = re.split(r"(?m)^\s*(?:ONWARD|RETURN|TRIP\s*\d+)\b", detail)[0]
        codes = list(dict.fromkeys(re.findall(r"\[([A-Z]{3})\]", body)))
        if len(codes) != 2:
            return dep_iata, arr_iata, dep_c, arr_c
        hdr = ""
        for k, ln in enumerate(reversed(prev_lines[-6:])):
            if re.search(r"Layover\s*Time", ln):
                break
            mo = re.match(r"\s*(?:ONWARD|RETURN|TRIP\s*\d+)\s+(.*)$", ln, re.I)
            if mo:
                hdr = mo.group(1).strip().lower()
                break
            # The 2nd, 3rd... flight of a direction has a bare "<from> <to>" header with no ONWARD/RETURN word. It is
            # the line immediately above "Airline Ref :" and has no digits.
            if k == 0 and ln.strip() and not re.search(r"\d", ln) and len(ln.split()) >= 2:
                hdr = ln.strip().lower()
                break
        if not hdr:
            return dep_iata, arr_iata, dep_c, arr_c
        hdr_t = hdr.rstrip(" ,.")
        dep_key = next((k for k in known if hdr.startswith(k)), None)
        arr_key = next((k for k in known if hdr_t.endswith(k)), None)
        # Resolve a side only from a city the document itself named. A code that
        # would make both sides the same airport is never accepted.
        if not dep_iata and dep_key:
            dep_iata, dep_c = city2iata[dep_key], dep_key
        if not arr_iata and arr_key and city2iata[arr_key] != dep_iata:
            arr_iata, arr_c = city2iata[arr_key], arr_key
        if dep_iata and not arr_iata:
            other = [c for c in codes if c != dep_iata]
            if len(other) == 1:
                arr_iata = other[0]
                arr_c = _airport_phrase_city(hdr[len(dep_key or ""):]) if dep_key else arr_c
        elif arr_iata and not dep_iata:
            other = [c for c in codes if c != arr_iata]
            if len(other) == 1:
                dep_iata = other[0]
                dep_c = (_airport_phrase_city(hdr_t[:len(hdr_t) - len(arr_key)])
                         if arr_key else dep_c)
        # A two-letter "city" is a country code ("GB"), not a place a traveller
        # would recognise: name the city from the airport phrase instead.
        if arr_c and len(arr_c) <= 2 and dep_key:
            arr_c = _airport_phrase_city(hdr[len(dep_key):]) or arr_c
        if dep_c and len(dep_c) <= 2 and arr_key:
            dep_c = _airport_phrase_city(hdr_t[:len(hdr_t) - len(arr_key)]) or dep_c
        return dep_iata, arr_iata, dep_c, arr_c

    dir_bags = _akbar_direction_bags(t)

    def _direction(prev_lines):
        """ONWARD / RETURN / TRIP<n> off this segment's own route header."""
        for ln in reversed(prev_lines[-6:]):
            mo = re.match(r"\s*(ONWARD|RETURN|TRIP\s*\d+)\b", ln, re.I)
            if mo:
                return re.sub(r"\s+", "", mo.group(1)).upper()
        return ""

    def _split_cities(prev_lines):
        # The ONWARD/RETURN route header is USUALLY the line immediately
        # before 'Airline Ref :', but the Ticket-Copy layout can interpose a
        # date/duration line ('08 Jul 2026 | Non Stop | 02 hrs 40 mins')
        # between them. Scan back a few lines instead of only the last one,
        # so the header is still found regardless of exact adjacency.
        for ln in reversed(prev_lines[-6:]):
            # "At <airport> Layover Time : 03h:10m" is the LAST line of the previous flight table. Anything above it is
            # that table's body (airport names, "Bahrain International Airport , ..."), never this segment's header:
            # real booking AS261969749 read "Bahrain" off such a line and printed it as a New York departure.
            if re.search(r"Layover\s*Time", ln):
                break
            dep_c, arr_c = _split_cities_line(ln)
            if dep_c and arr_c:
                return dep_c, arr_c
        return None, None

    def _flight_no_for(detail):
        # Primary: Ticket-Copy layout labels the value explicitly, value on
        # the very next line.
        cand = _m(detail, r"Flight\s*Number\s*:?\s*\n?\s*(" + _IATA_DESIG + r"\s?-?\s?\d{2,4})")
        # 2026-06-22 fix (<ref>, Saudia Business Class layout): this
        # layout's "Flight Number" label is followed by a run of column
        # headers ("From (Terminal)", "Departure date & time", "Stops",
        # "To (Terminal)", "Arrival date & time") BEFORE the actual code
        # ("SV 1707") appears — too many intervening lines for the primary
        # pattern's single optional newline. The code itself reliably sits
        # at the START of a line immediately before that segment's
        # "Operated by:" line, so anchor on that instead.
        if not cand:
            m = re.search(r"\n\s*(" + _IATA_DESIG + r"\s?-?\s?\d{2,4})\b[^\n]*\n(?:[^\n]*\n){0,6}?\s*Operated\s*by",
                           detail, re.I)
            cand = m.group(1) if m else None
        # Fallback: legacy Drive layout 'FlightNo (Aircraft)'. Case-SENSITIVE
        # (flags=0) so a lowercase date fragment (e.g. 'ul 26' out of 'Jul
        # 2026') can never match — that case-insensitive match was the root
        # cause of the corrupted flight number in the 2026-06-18 bug.
        if not cand:
            cand = _m(detail, r"\b(" + _IATA_DESIG + r"\s?\d{2,4})\s*\(", flags=0)
        # 2026-07-06 fix (Fly Jinnah / Ticket-Copy non-Saudia layout): some
        # carriers (e.g. Fly Jinnah 9P) produce a flight cell that shows the
        # IATA carrier code twice: "9P 9P700". Handle by matching the doubled-
        # code pattern and reconstructing "9P 700". Also covers the case where
        # "Flight Number" has multiple column-header lines before the value
        # (re.S lets . match newlines; up to 8 intervening lines tolerated).
        # 2026-07-16 fix (Air Arabia G9 connecting, <ref> / PNR <ref>):
        # the code group only matched [0-9]?[A-Z]{1,2} (e.g. "9P", "6E"), which
        # cannot match a LETTER-then-DIGIT designator like "G9"/"U2" — so the
        # doubled cell "G9 G9148" was missed and the segment shipped with an
        # empty flight number (QC flag "missing flight number"). Widened the
        # code group to a proper 2-char IATA designator (LL | LD | DL). The
        # \1 back-reference (an exact repeat of the same 2-char code) keeps
        # this specific enough that ref numbers / times cannot false-match.
        if not cand:
            m = re.search(r"\b((?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z]))\s+\1(\d{2,4})\b", detail)
            if m:
                cand = f"{m.group(1)} {m.group(2)}"
        if not cand:
            m = re.search(
                r"Flight\s*Number[^\n]*\n(?:[^\n]*\n){0,8}?\s*(" + _IATA_DESIG + r"\s?[0-9]{2,4})\b",
                detail, re.I
            )
            cand = m.group(1) if m else None
        # Sanity guard: reject anything whose letters are actually a month name.
        letters = re.sub(r"[\d\s\-]", "", cand or "").lower()
        if letters in MONTH_WORDS:
            return ""
        return re.sub(r"\s+", " ", cand).strip() if cand else ""

    # Terminals attributed by column position, when the caller read the PDF's
    # word boxes (see akbar_terminals_from_words). Absent -> blank, exactly as
    # before; every .txt fixture and the Drive fallback take that path.
    seg_terms = (ctx or {}).get("terminals") or []
    parts = re.split(r"Airline\s*Ref\s*:", t)
    # Airport codes attributed by column position (akbar_codes_from_words), used only when there is exactly one
    # From/To table per "Airline Ref :" segment - otherwise the two lists cannot be lined up and the text-based result
    # stands, exactly as before. Absent (every .txt fixture, the Drive fallback) -> no change at all.
    seg_codes = (ctx or {}).get("codes") or []
    if len(seg_codes) != len(parts) - 1:
        seg_codes = []

    def _city_before(detail, code):
        """City text printed just before '[CODE]', e.g. 'New York, NY [JFK]' -> 'New York'; '' when unclear."""
        m = re.search(r"([A-Z][A-Za-z.'\- ]{2,40}?)(?:,\s*[A-Z]{2})?\s*\[" + re.escape(code) + r"\]", detail)
        if not m:
            return ""
        w = [x for x in m.group(1).split() if x.lower() not in JUNK]
        return " ".join(w[-2:]) if w else ""

    def _nice_city(key, iata, detail):
        """Display city. A 2-letter key is a US state ("TX" from "Dallas, TX [DFW]"), not a city: re-read the city instead."""
        name = city2disp.get(key, "")
        # 2026-12-21 (8B3BKC): Akbar printed "beijing" in lower case; a city written all in lower case is title-cased.
        if name.islower():
            name = name.title()
        if name and len(name) <= 2:
            return _city_before(detail, iata) or name
        return name

    flights, seen_fl = [], set()
    for i in range(1, len(parts)):
        prev_lines = [ln for ln in parts[i - 1].strip().splitlines() if ln.strip()]
        dep_c, arr_c = _split_cities(prev_lines)
        detail = parts[i]
        fl = _flight_no_for(detail)
        times = re.findall(r"\b(\d{1,2}:\d{2})\b", detail)
        # Dates: accept 4-digit years (new Ticket-Copy layout, '08 Jul 2026')
        # OR 2-digit years (legacy Drive layout, '08 Jul 26'). The original
        # code only accepted 2-digit years, so every 4-digit-year segment
        # failed validation and was silently dropped — root cause of the
        # missing return leg in the 2026-06-18 bug.
        dates4 = re.findall(r"(\d{1,2}\s+" + MON + r"\s+\d{4})", detail)
        dates = dates4 if len(dates4) >= 2 else re.findall(r"(\d{1,2}\s+" + MON + r"\s+\d{2})\b", detail)
        # 2026-08-25: terminals are now attributed by the token's X-POSITION in
        # the PDF (which column header its left edge lines up with) rather than
        # guessed from the flattened text — see akbar_terminals_from_words. The
        # flattened text genuinely cannot tell departure from arrival: on real
        # booking AS261379552 the SAME airport (RUH, Terminal 2) is the
        # departure on one leg and the arrival on the other, and both render as
        # one bare "Terminal 2" line in the same position. An airport that
        # states no terminal contributes no token, so it stays blank.
        _t = seg_terms[i - 1] if (i - 1) < len(seg_terms) else {}
        dep_term, arr_term = _t.get("dep", ""), _t.get("arr", "")
        # Stops-column "(Xh:Ym)" is fully inside this segment's own table and
        # can't bleed in from a neighbouring segment's header line the way the
        # looser "X hrs Y mins" phrase can (that phrase sits in the NEXT
        # segment's direction header, which — because we split on 'Airline
        # Ref :' — ends up appended to THIS segment's detail text). Try the
        # scoped pattern first.
        dm = (re.search(r"\((\d{1,2})h:?(\d{2})m\)", detail, re.I)
              or re.search(r"(\d+)\s*hrs?\s*(\d+)\s*min", detail, re.I))
        dep_iata, arr_iata = city2iata.get(dep_c, ""), city2iata.get(arr_c, "")
        if not (dep_iata and arr_iata):
            dep_iata, arr_iata, dep_c, arr_c = _iata_from_codes(
                prev_lines, detail, dep_iata, arr_iata, dep_c, arr_c)
        # The PDF's own column positions are the best evidence there is: where they name both airports and differ from what
        # the route-header lookup produced, they win (and the city is re-read from the code's own cell).
        _pc = seg_codes[i - 1] if (i - 1) < len(seg_codes) else {}
        if _pc.get("dep") and _pc.get("arr") and (_pc["dep"], _pc["arr"]) != (dep_iata, arr_iata):
            if _pc["dep"] != dep_iata:
                dep_iata = _pc["dep"]
                _nm = _city_before(detail, dep_iata)
                if _nm:
                    dep_c = _nm.lower(); city2disp.setdefault(dep_c, _nm)
                else:
                    dep_c = None
            if _pc["arr"] != arr_iata:
                arr_iata = _pc["arr"]
                _nm = _city_before(detail, arr_iata)
                if _nm:
                    arr_c = _nm.lower(); city2disp.setdefault(arr_c, _nm)
                else:
                    arr_c = None
        # Per-segment airline reference. It is the value we just split on, so it
        # sits at the very start of this segment's detail text. On a normal
        # booking every segment repeats the SAME ref; on a split-carrier booking
        # (two airlines under one agency ref) each direction has its own — real
        # booking AS261347760: Flyadeal B9PS6D out, Saudia 8XMVR7 back. The
        # return ref used to appear nowhere on the client document, so the
        # traveller could not check in for their own return leg.
        _rm = re.match(r"\s*([A-Z0-9]{5,13})\b", detail)
        seg_ref = _rm.group(1) if _rm else ""
        # Per-DIRECTION baggage, from the traveller block belonging to THIS
        # direction. On a split-carrier booking the two airlines allow different
        # amounts (32 Kg on Flyadeal, 1 x 23 Kg on Saudia), so one booking-level
        # value would state a wrong fact for one of the legs (§7). Falls back to
        # the booking-level value when the document carries no direction blocks.
        _dir = _direction(prev_lines)
        seg_cabin, seg_checked = dir_bags.get(_dir, ("", ""))
        # The multi-city (TRIP n) layout has ONE traveller block for the whole
        # booking, so there are no per-direction ONWARD/RETURN blocks to read —
        # but each TRIP's own fare header states that trip's allowance
        # ("Economy Adult - 2 Piece | Child - 2 Piece |" on trip 1 vs
        # "... 1 Piece ..." on trip 2, real booking AS261373110). Read it from
        # THIS segment's slice. Gated on TRIP so the two long-standing layouts
        # keep their exact current behaviour.
        if _dir.startswith("TRIP"):
            seg_checked = seg_checked or _m(detail, r"(?m)^[^\n]*?\b(Adult\s*-\s*\d+\s*(?:Pieces?|Pcs?|PC)\b[^\n]*)")
            seg_cabin = seg_cabin or _m(detail, r"(\d+\s*pcs?\s*x\s*\d+\s*K[gG])")
        seg_cabin = seg_cabin or cabin
        seg_checked = seg_checked or checked
        fkey = (re.sub(r"\s+", "", fl).upper() if fl
                else f"{dep_iata}-{arr_iata}-{times[0] if times else i}")
        if fkey in seen_fl:                       # PDF repeats on a 2nd page
            continue
        seen_fl.add(fkey)
        # NEVER silently drop a segment the document clearly contains (an
        # ONWARD/RETURN header was found) just because one field failed to
        # parse — append it with whatever was extracted and let qc_check()
        # flag the gap for manual review instead of an itinerary going out
        # with an entire leg missing.
        flights.append({
            # 2026-06-22 fix: do NOT default a failed flight-no match to
            # "Not specified" here — that's a non-empty (truthy) string, so
            # qc_check()'s "missing flight number" gate (which checks
            # `not f.get("flight_no")`) never caught it and a segment with no
            # real flight number could go out as CONFIRMED (see <ref>.pdf,
            # Ref <ref> — same root cause, flagged separately for
            # Minh to review before that already-shipped file is touched).
            # Leave it "" on failure so qc_check() flags it for manual review.
            "flight_no": fl,
            # Operating carrier — see _akbar_airline for the two pdfplumber quirks
            # this has to survive (split label, country bleeding in from the next
            # column) and why a failed parse returns "" rather than a default.
            "airline": _akbar_airline(detail),
            "dep_iata": dep_iata, "arr_iata": arr_iata,
            "dep_city": _nice_city(dep_c, dep_iata, detail), "arr_city": _nice_city(arr_c, arr_iata, detail),
            "dep_airport": "", "arr_airport": "",
            "terminal": dep_term, "arr_terminal": arr_term,
            "dep_time": times[0] if times else "", "dep_date": to_ddmon(dates[0]) if dates else "",
            "arr_time": times[1] if len(times) > 1 else "", "arr_date": to_ddmon(dates[1]) if len(dates) > 1 else "",
            "cabin": default_class,
            "duration": f"{int(dm.group(1))}H {int(dm.group(2)):02d}M" if dm else "",
            "pnr": seg_ref,
            "pax": [{"name": p.get("name", ""), "cabin_bag": seg_cabin,
                     "checked_bag": seg_checked, "seat": ""}
                    for p in d["passengers"]],
        })
    d["flights"] = flights
    return _finalize(d, ctx)


# ═════════════════════════════════════════════════════════════════════════
# 3. aJet — HTML email; one block per segment
# ═════════════════════════════════════════════════════════════════════════
def extract_ajet(src, ctx=None):
    text = _html_to_text(src)
    d = {"portal": "aJet"}
    d["pnr"] = _m(text, r"Reservation\s*Code\s*\n?\s*([A-Z0-9]{5,7})")
    d["booked_on"] = to_ddmon(_m(text, r"Transaction\s*Date\s*\n?\s*([0-9.\-/]+)"))
    # Passengers — the "Passenger Information" block has one row per passenger
    # (name -> check-in baggage -> cabin baggage -> Ticket No). aJet repeats this
    # block once per flight segment, so de-duplicate by ticket number. Anchoring on
    # the full Name…Baggage…Ticket-No run captures EVERY passenger (not just one).
    # Seat: aJet's "Passenger Information" block carries a "Seat" label right after
    # Ticket No (one line per label, value on the next line — often blank since no
    # seat is selected before ticketing). Capture it instead of hardcoding "" — the
    # group is optional so a missing/different layout still matches the rest.
    # Anchor each passenger on their OWN name line immediately preceding the
    # "Total Check-in Baggage" run inside the "Passenger Information" block —
    # NOT on the "Dear <Name>" greeting, which names only the lead/booker and
    # therefore captured a single passenger on 2-pax bookings (regression
    # 2026-06-22, PNR <ref>). Spec: references/portal_field_maps.md §3
    # "MULTIPLE PASSENGERS". De-dupe by Ticket No (block repeats per segment).
    pax_re = re.compile(
        r"(?m)^\s*([A-Z][A-Z'’.\-]+(?:\s+[A-Z][A-Z'’.\-]+)+)\s*\n"   # name line (2+ caps words)
        r"\s*Total\s*Check-?in\s*Baggage\s*\n?\s*([\s\S]*?)\s*"       # checked baggage
        r"Cabin\s*Baggage\s*\n?\s*([\s\S]*?)\s*"                      # cabin baggage
        r"Ticket\s*No\s*\n?\s*(\d{10,})"                             # ticket number
        r"(?:[ \t]*\n?[ \t]*Seat(?:[ \t]*\n?[ \t]*"                  # "Seat" label
        r"((?:\d{1,3}[A-Za-z]|[A-Za-z]\d{1,3})"                         # first seat code ONLY
        r"(?:[ \t]*[/,][ \t]*(?:\d{1,3}[A-Za-z]|[A-Za-z]\d{1,3}))*))?)?",  # extra legs; never eats a name line
    )
    # 2026-07-30: the repetition this used to dedupe away IS the per-segment data.
    # aJet emits, in document order: Ticket-Information (segment N) then
    # Passenger-Information (segment N, one block per passenger). So every pax
    # match is recorded WITH ITS POSITION, and later assigned to the segment whose
    # block most recently preceded it — giving true per-leg baggage/seat (extra
    # baggage bought on one leg only shows on that leg). The booking-level
    # passengers[] list is still built, deduped by ticket, for the passenger card.
    passengers, seen = [], set()
    pax_hits = []                     # (position, {name, cabin_bag, checked_bag, seat})
    for mo in pax_re.finditer(text):
        tkt = mo.group(4)
        rec = {
            "name": re.sub(r"\s+", " ", mo.group(1)).strip(),
            "ticket_no": tkt,
            "checked_bag": re.sub(r"\s+", " ", mo.group(2)).strip() or "Not specified",
            "cabin_bag": re.sub(r"\s+", " ", mo.group(3)).strip() or "Not specified",
            "seat": _valid_seat(mo.group(5) or ""),
        }
        pax_hits.append((mo.start(), rec))
        if tkt in seen:
            continue
        seen.add(tkt)
        passengers.append(dict(rec))
    if not passengers:
        # Fallback — single passenger from the greeting / contact person.
        name = _m(text, r"Contact\s*Person\s*\n\s*([A-Z][A-Za-z' .\-]+)") or \
            _m(text, r"Dear\s+([A-Z][A-Z' .\-]+)\b")
        passengers = [{
            "name": name or "Not specified",
            "ticket_no": _m(text, r"Ticket\s*No\s*\n?\s*([0-9]{10,})") or "Not specified",
            "cabin_bag": _m(text, r"Cabin\s*Baggage\s*\n?\s*([^\n]+)") or "Not specified",
            "checked_bag": _m(text, r"(?:Total\s*)?Check-?in\s*Baggage\s*\n?\s*([^\n]+)") or "Not specified",
            "seat": _valid_seat(_m(text, r"Seat\s*\n?\s*([^\n]*)")),
        }]
    d["passengers"] = passengers
    flights = []
    seg_re = re.compile(
        r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*\n\s*([^\n]+?)\s*\n\s*([A-Z]{3})\s*\n\s*(\d{1,2}:\d{2})\s*\n\s*"
        r"([^\n]+?)\s*\n\s*([A-Z]{3})\s*\n\s*(\d{1,2}:\d{2})\s*\n\s*(?:Connecting|Non[ -]?Stop|Direct)?\s*\n?\s*"
        r"(?:(\d+\s*[Hh]\s*\d+\s*[Mm]))?\s*\n?\s*(VF\s?\d{2,4})\s*\n\s*(ECOJET|BIZJET|PREMIUM|(?i:Basic))?")
    seg_starts = [mo.start() for mo in seg_re.finditer(text)]
    for si_, mo in enumerate(seg_re.finditer(text)):
        brand = (mo.group(10) or "").upper()
        # per-leg pax: every pax block positioned AFTER this segment's block and
        # BEFORE the next one belongs to this leg (see the note by pax_hits).
        _nxt = seg_starts[si_ + 1] if si_ + 1 < len(seg_starts) else len(text)
        _leg_pax = [dict(r) for pos, r in pax_hits if mo.start() <= pos < _nxt]
        flights.append({
            "pax": _leg_pax,
            "dep_date": to_ddmon(mo.group(1)), "arr_date": to_ddmon(mo.group(1)),
            "dep_city": mo.group(2).strip(), "dep_iata": mo.group(3), "dep_time": mo.group(4),
            "arr_city": mo.group(5).strip(), "arr_iata": mo.group(6), "arr_time": mo.group(7),
            "duration": _norm_dur(mo.group(8) or ""),
            "flight_no": re.sub(r"(VF)\s?", r"\1 ", mo.group(9)).strip(), "airline": "aJet",
            # 2026-07-16 fix (PNR <ref>): aJet also sells a "PREMIUM" fare
            # brand (e.g. "PREMIUM / A Class"). Previously only ECOJET/BIZJET
            # were recognised, so PREMIUM bookings rendered cabin = N/A. Map
            # PREMIUM -> "Premium Economy". (BIZJET->Business, ECOJET->Economy.)
            # 2026-08-15 fix (PNR 4B0NA3): aJet's return leg was sold on the
            # "Basic" brand ("VF213 Basic / M Class"), which was not in the
            # alternation — so a ROUND TRIP rendered Economy outbound and N/A
            # inbound on the same document. Basic is an economy fare family,
            # same as ECOJET.
            "cabin": ("Business" if brand == "BIZJET"
                      else "Economy" if brand in ("ECOJET", "BASIC")
                      else "Premium Economy" if brand == "PREMIUM"
                      else "Not specified"),
            # aJet tickets carry no terminal data at all (verified against real
            # emails) — both keys are emitted blank so the schema stays uniform.
            "dep_airport": "", "arr_airport": "", "terminal": "", "arr_terminal": "",
        })
    d["flights"] = flights
    return _finalize(d, ctx)


# aJet DISRUPTION emails (subjects "Flight change information" / "Flight Schedule
# Change Information" / "Flight delay information") carry a blue "New Flight
# Information" panel whose field order is IDENTICAL to a ticket segment, so we
# reuse the same segment shape to read the NEW flight. The intro line names the
# OLD flight ("your flight <date>, <VFxxx>, has been ...") which is the key we
# match against the original booking. Returns a change dict or None (never gates
# the disruption alert — used only to auto-draft a REVISED itinerary for review).
_AJET_NEW_SEG = re.compile(
    r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*\n\s*([^\n]+?)\s*\n\s*([A-Z]{3})\s*\n\s*(\d{1,2}:\d{2})\s*\n\s*"
    r"([^\n]+?)\s*\n\s*([A-Z]{3})\s*\n\s*(\d{1,2}:\d{2})\s*\n\s*(?:Connecting|Non[ -]?Stop|Direct)?\s*\n?\s*"
    r"(?:(\d+\s*[Hh]\s*\d+\s*[Mm]))?\s*\n?\s*(VF\s?\d{2,4})\s*\n\s*(ECOJET|BIZJET|PREMIUM|(?i:Basic))?")


def extract_ajet_change(src, ctx=None):
    text = _html_to_text(src)
    # aJet splits the panel date across two lines ("18 July\n2026"); rejoin so the
    # shared segment pattern (which expects the date on one line) still matches.
    text = re.sub(r"([A-Za-z]+)\n(\d{4})\b", r"\1 \2", text)
    pnr = _m(text, r"Reservation\s*Code\s*\n?\s*([A-Z0-9]{5,7})")
    # Case-SENSITIVE (not _m, which forces re.I) so the all-caps name doesn't run
    # on into the following "Your flight ..." sentence.
    _nm = re.search(r"Dear\s*\n\s*([A-Z][A-Z'’.\-]+(?:\s+[A-Z][A-Z'’.\-]+)+)", text)
    name = _nm.group(1).strip() if _nm else ""
    intro = _m(text, r"your\s+flight\s+[^,\n]+,\s*(VF\s?\d{2,4})\s*,\s*has\s+been")
    old_flight_no = re.sub(r"(VF)\s?", r"\1 ", intro).strip() if intro else ""
    low = text.lower()
    status = ("cancelled" if "cancel" in low
              else "delayed" if ("delay" in low or "estimated departure time" in low)
              else "rescheduled")
    # New flight = the LAST "New Flight Information" panel (the first hit is the
    # intro heading; on change/cancel emails an "Old Flight Information" panel
    # precedes it with struck-through times we deliberately ignore).
    idx = low.rfind("new flight information")
    seg = _AJET_NEW_SEG.search(text[idx:] if idx != -1 else text)
    if not (pnr and seg):
        return None
    brand = (seg.group(10) or "").upper()
    new_flight = {
        "dep_date": to_ddmon(seg.group(1)), "arr_date": to_ddmon(seg.group(1)),
        "dep_city": seg.group(2).strip(), "dep_iata": seg.group(3), "dep_time": seg.group(4),
        "arr_city": seg.group(5).strip(), "arr_iata": seg.group(6), "arr_time": seg.group(7),
        "duration": _norm_dur(seg.group(8) or ""),
        "flight_no": re.sub(r"(VF)\s?", r"\1 ", seg.group(9)).strip(), "airline": "aJet",
        "cabin": ("Business" if brand == "BIZJET" else "Economy" if brand in ("ECOJET", "BASIC")
                  else "Premium Economy" if brand == "PREMIUM" else "Not specified"),
        "dep_airport": "", "arr_airport": "", "terminal": "", "arr_terminal": "",
    }
    return {"portal": "aJet", "pnr": pnr, "passenger_name": name,
            "old_flight_no": old_flight_no, "status": status, "new_flight": new_flight}


def apply_flight_change(booking, change):
    """Overwrite the affected leg of `booking` (a finalised booking dict with
    segments[].flights[]) with the disruption's new flight. Matches by OLD flight
    number first (e.g. a cancel that re-numbers VF191->VF189), else by route
    (dep/arr IATA of the new flight). Returns True iff exactly one leg was patched.
    Pure — no I/O — so the cloud runner's revised-itinerary path is unit-tested."""
    new = (change or {}).get("new_flight") or {}
    def norm(x): return "".join((x or "").split()).upper()
    old_no = norm(change.get("old_flight_no"))
    dep, arr = norm(new.get("dep_iata")), norm(new.get("arr_iata"))
    for seg in booking.get("segments", []):
        for fl in seg.get("flights", []):
            by_number = old_no and norm(fl.get("flight_no")) == old_no
            by_route = dep and arr and norm(fl.get("dep_iata")) == dep and norm(fl.get("arr_iata")) == arr
            if by_number or by_route:
                for k in ("flight_no", "dep_time", "arr_time", "dep_date",
                          "arr_date", "duration", "cabin"):
                    if new.get(k):
                        fl[k] = new[k]
                return True
    return False


# ═════════════════════════════════════════════════════════════════════════
# 4. PEGASUS — HTML email; handles BOTH simple and connecting layouts.
# ═════════════════════════════════════════════════════════════════════════
def _pegasus_duration(chunk):
    """The flight's OWN duration. Pegasus drops the minutes on a whole-hour flight
    ("PC100 4h"), and the "Connection Time: 6h 20m" line follows in the same chunk -
    so an "Xh Ym"-only search returned the LAYOVER as the flight time (2026-12-27).
    Connection lines are removed first; an hour-only value reads as "4H 00M"."""
    own = re.sub(r"(?i)connection\s*time\s*:?\s*(?:\d+\s*h)?\s*(?:\d+\s*m)?\b", " ", chunk)
    full = _m(own, r"(\d+\s*[Hh]\s*\d+\s*[Mm])")
    if full:
        return _norm_dur(full)
    hours = re.search(r"(?m)^(?:\s*PC\s?\d{2,4})?\s*(\d{1,2})\s*[Hh]\s*$", own)
    return f"{int(hours.group(1))}H 00M" if hours else ""


def _pegasus_section_flights(sec, sec_date):
    flights = []
    codes = list(re.finditer(r"\bPC\s?\d{2,4}\b", sec))
    for i, mo in enumerate(codes):
        chunk = sec[mo.start(): codes[i + 1].start() if i + 1 < len(codes) else len(sec)]
        iatas = re.findall(r"(?m)^\s*([A-Z]{3})\s*$", chunk)
        times = re.findall(r"\b(\d{1,2}:\d{2})\b", chunk)
        cities = [_city(c) for c in re.findall(r"(?m)^\s*([A-Za-z][^\n]*?\s-\s[^\n]+?)\s*$", chunk)]
        dur = _pegasus_duration(chunk)
        # Codeshare: "PC100 / XY200 3h 50m Operated by <carrier>" - the ticket names who flies it.
        operator = _m(chunk.split("\n", 1)[0], r"(?i)\bOperated\s+by\s*:?\s*([A-Za-z][A-Za-z .&'-]{1,40}?)\s*$")
        if len(iatas) >= 2 and len(times) >= 2:
            flights.append({
                "flight_no": re.sub(r"\s+", "", mo.group(0)),
                "dep_iata": iatas[0], "arr_iata": iatas[1],
                "dep_time": times[0], "arr_time": times[1],
                "dep_city": cities[0] if cities else "", "arr_city": cities[1] if len(cities) > 1 else "",
                "dep_date": sec_date, "arr_date": sec_date,
                "duration": dur, "airline": operator or "Pegasus", "cabin": "Not specified",
                # Pegasus tickets carry no terminal data — both keys emitted blank
                # so every portal exposes the same flight-dict schema.
                "dep_airport": "", "arr_airport": "", "terminal": "", "arr_terminal": "",
            })
    return flights


def _pegasus_section_date(sec):
    return to_ddmon(_m(sec, r"Flight\s*Date:\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})")
                    or _m(sec, r"(?m)^\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*$"))


def _pegasus_passengers(text, fallback_name):
    """Pegasus emails list every passenger under a 'Passenger Information'
    heading as repeating blocks:
        <Name>   |   icon section   <Fare Package>
        icon  Seat
        <seat>
        icon  Cabin Baggage
        <cabin baggage>
        icon  Checked Baggage
        <checked baggage>
    The 'Dear <Name>,' salutation only ever names the lead passenger, so for
    multi-passenger bookings (e.g. PNR <ref>: <name>, <name>,
    <name>) it must NOT be used as the only source. Confirmed against a
    real 3-passenger PNR on 2026-06-17 — see [[pivot-pegasus-multi-passenger]].
    """
    sec_m = re.search(
        r"Passenger\s*Information\s*\n(.*?)"
        r"(?=\n\s*Switch to|\n\s*Banner|\n\s*Bol\s*Bol|\n\s*Enhance your travel|\Z)",
        text, re.S | re.I,
    )
    section = sec_m.group(1) if sec_m else ""
    blocks = re.split(r"(?m)^\s*([^\n|]+?)\s*\|\s*(?:icon section\s*)?([^\n]+)$", section)
    passengers, seen_names = [], set()
    for i in range(1, len(blocks), 3):
        name = blocks[i].strip()
        body = blocks[i + 2] if i + 2 < len(blocks) else ""
        if not name:
            continue
        # Pegasus repeats the WHOLE "Passenger Information" block once per
        # flight leg (Departure + Return) — the section regex above can't
        # stop between them when the email's only later stop-marker
        # ("Switch to Saver Plus Package", etc.) falls after the SECOND
        # occurrence, so both legs' blocks get captured together and the
        # same passenger is split out twice. Dedupe by name (no ticket
        # number exists on Pegasus to key on, unlike aJet's dedup-by-ticket
        # for the same per-segment repetition). Confirmed against PNR
        # <ref> (single pax, round trip) on 2026-06-21.
        key = name.upper()
        if key in seen_names:
            continue
        seen_names.add(key)
        # Seat: Pegasus's template repeats its "Seat Selection" CTA text
        # twice on the same line (e.g. "Seat Selection Seat Selection") when
        # no seat has actually been picked — that is a button label, NOT an
        # assigned seat code. _valid_seat() filters this (and any other
        # non-seat text) down to "" -> displays as Not specified. A real seat
        # code (e.g. "14A", "12C") still passes through untouched.
        seat = _valid_seat(_m(body, r"Seat\s*\n\s*([^\n]+)"))
        passengers.append({
            "name": name,
            "ticket_no": "Not specified",                                # Pegasus = PNR only
            "cabin_bag": _valid_bag(_m(body, r"Cabin\s*Baggage\s*\n\s*([^\n]+)")) or "Not specified",
            "checked_bag": _valid_bag(_m(body, r"Checked\s*Baggage\s*\n\s*([^\n]+)")) or "Not specified",
            "seat": seat,
        })
    if passengers:
        return passengers
    # Fallback (no 'Passenger Information' section parsed) — old single-passenger behavior.
    return [{
        "name": fallback_name or "Not specified",
        "ticket_no": "Not specified",
        "cabin_bag": _valid_bag(_m(text, r"Cabin\s*Baggage\s*\n\s*([^\n]+)")) or "Not specified",
        "checked_bag": _valid_bag(_m(text, r"Checked\s*Baggage\s*\n\s*([^\n]+)")) or "Not specified",
        "seat": "",
    }]


def extract_pegasus(src, ctx=None):
    text = fix_pegasus_words(_html_to_text(src))
    raw = _html_to_text(src)
    d = {"portal": "Pegasus"}
    d["pnr"] = _m(raw, r"PNR\s*No\s*:?\s*\n?\s*([A-Z0-9]{5,7})")     # raw — never de-glitch codes
    d["status"] = "Confirmed" if re.search(r"your booking is confirmed", text, re.I) else ""
    d["booked_on"] = ""
    name = _m(text, r"Dear\s+([A-Z][A-Za-z' .\-]+?)\s*,")
    d["passengers"] = _pegasus_passengers(text, name)
    parts = re.split(r"Return\s+Flight\s+Information", text, maxsplit=1, flags=re.I)
    out_sec = parts[0]
    ret_sec = parts[1] if len(parts) > 1 else ""

    # 2026-07-30: Pegasus repeats the WHOLE "Passenger Information" block once per
    # DIRECTION, so parsing each section separately yields that direction's own
    # baggage/seat (the previous dedupe-by-name collapsed them into one). Pegasus
    # gives no finer granularity than the direction, so every leg inside a
    # direction correctly shares that direction's values.
    def _attach(section, legs):
        if not legs:
            return legs
        sec_pax = _pegasus_passengers(section, name)
        for f in legs:
            f["pax"] = [{"name": p.get("name", ""), "cabin_bag": p.get("cabin_bag", ""),
                         "checked_bag": p.get("checked_bag", ""), "seat": p.get("seat", "")}
                        for p in sec_pax]
        return legs

    flights = _attach(out_sec, _pegasus_section_flights(out_sec, _pegasus_section_date(out_sec)))
    if ret_sec:
        flights += _attach(ret_sec, _pegasus_section_flights(ret_sec, _pegasus_section_date(ret_sec)))
    d["flights"] = flights
    return _finalize(d, ctx)


# ═════════════════════════════════════════════════════════════════════════
# 5. TURKISH AIRLINES — PDF attachment ("TicketDetails.pdf" on the
#    "Turkish Airlines - Ticket Details" email). Added 2026-07-27 from 2 real
#    bookings (TDYWK8, WENFE5) — both Gulf<->small-Turkish-city connections via
#    Istanbul. Source is pdfplumber text of the attachment, NOT the email body
#    (the body only shows an aggregate summary with no per-leg times).
#
#    Real pdfplumber quirks confirmed against both samples:
#      * The header summary block ("01:15 09:55 / IST / DMM OGU / ...") is
#        column-scrambled by pdfplumber — unusable. The DETAILED "Flight
#        details" listing below it reads cleanly and linearly; that's the
#        only thing this parses.
#      * Stops come in DEPARTURE/ARRIVAL PAIRS per leg, not a continuous
#        chain — e.g. 4 stops for a 1-stop connection: dep0, arr0(=IST),
#        dep1(=IST), arr1. Zipping stops[i]/stops[i+1] consecutively is
#        WRONG (would fabricate a 3rd "flight" out of the IST->IST layover
#        gap); pair them (0,1), (2,3), ... instead.
#      * The 3-column Fare-Rules table (Change / Refund / Baggage) gets
#        interleaved by row, so "Check-in Baggage : 1 piece x 23" and its
#        "kg" unit can land on DIFFERENT lines with an unrelated cell's text
#        in between. Don't require "kg" immediately adjacent to the number.
#      * "Aircraft type" can render as a broken template placeholder
#        ("planetypelookup.D21 - planemodellookup.D21") — a bug in Turkish
#        Airlines' own PDF, confirmed on TWO different real bookings. Not
#        extracted (aircraft type isn't part of this project's data model).
#      * Each direction's own "Journey duration" figure can be internally
#        inconsistent with the sum of its own leg segments (off by ~10 min
#        on one real sample) — Turkish Airlines' own rounding artifact, not
#        ours to reconcile. Duration is always computed from the parsed
#        dep/arr times (_diff_hm), never read from that summary figure.
#
#    A FLAT list of legs (outbound legs, then inbound legs, in booking order)
#    is handed to `_finalize()` — the existing group_segments()/
#    _layovers_for()/_mark_next_day() machinery correctly finds the
#    Outbound/Inbound split and computes layovers on its own: the artificial
#    week(s)-long "gap" between the last outbound leg and the first inbound
#    leg is by far the largest connection gap, so group_segments() splits
#    there naturally — verified against both real bookings.
# ═════════════════════════════════════════════════════════════════════════
_TA_DIR_RE = re.compile(
    r"([A-Za-zÇĞİÖŞÜçğıöşü\-]+(?:\s[A-Za-zÇĞİÖŞÜçğıöşü\-]+)*)\s*\(([A-Z]{3})\)\s*-\s*"
    r"([A-Za-zÇĞİÖŞÜçğıöşü\-]+(?:\s[A-Za-zÇĞİÖŞÜçğıöşü\-]+)*)\s*\(([A-Z]{3})\)\s+"
    r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s+\w+"
)
_TA_STOP_RE = re.compile(
    r"(\d{1,2}:\d{2})\s+([A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ\-]+(?:\s[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ\-]*)*)"
    r"\s*\(([A-ZÇĞİÖŞÜ\s]+)\)\s+([A-Za-zÇĞİÖŞÜçğıöşü .\-]+?)\s*\(([A-Z]{3})\)"
)
_TA_FNO_RE = re.compile(r"Airline\s*-\s*Flight\s*no:\s*TURKISH AIRLINES\s*-\s*([A-Z]{2}\d+)", re.I)


def _ta_norm_flight(carrier_num):
    m = re.match(r"([A-Z]{2})(\d+)", carrier_num)
    return f"{m.group(1)} {m.group(2)}" if m else carrier_num


# Turkish Airlines prints place names with Turkish locale capitals: RİYADH,
# SAUDİ ARABİA, TÜRKİYE. Python lowercases U+0130 (İ) to "i" PLUS a combining
# dot (U+0307), so a plain .title() turns RİYADH into "Ri̇yadh" — a visibly
# broken city name on a client document. Fold the two Turkish-only letters to
# their ASCII forms first, and drop any stray combining dot.
_TR_FOLD = {0x0130: "I", 0x0131: "i", 0x0307: ""}


def _tr_clean(s):
    """Normalise Turkish dotted/dotless i; leave every other character alone."""
    return (s or "").translate(_TR_FOLD)


def _tr_title(s):
    return _tr_clean(s).title()


def extract_turkish_airlines(pdf_text, ctx=None):
    if not pdf_text:
        raise ValueError("Turkish Airlines source document not found / unreadable")
    t = pdf_text
    d = {"portal": "Turkish Airlines"}
    d["pnr"] = _m(t, r"(?:Mr|Mrs|Ms)\.?\s+[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ '\-]+\n([A-Z0-9]{5,7})\b")
    d["booked_on"] = to_ddmon(_m(t, r"Transaction date:\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})"))
    d["status"] = "Confirmed" if re.search(r"ticket has been created", t, re.I) else ""

    # passengers — "Passenger information" table: "NAME  TICKETNO  ..."
    pax_block = t
    sec = re.search(r"Passenger information(.*?)Passenger contact information", t, re.S)
    if sec:
        pax_block = sec.group(1)
    # A long name WRAPS inside its narrow column: the ticket number sits on the
    # first line and the rest of the name drops to the line below, ahead of the
    # next column's lower-case text, e.g.
    #     MUSTAFA BULENT 2352530146363 The Frequent Flyer Program account ...
    #     KARAARSLAN logged in for this passenger.
    # Reading only the first line printed "Mustafa Bulent" with the surname
    # missing (real booking UVLPZR, 2026-10-28). Leading ALL-CAPS words on the
    # following line(s) are the name's continuation; the first lower- or
    # mixed-case word ("logged", "Earn") is a different column and ends it.
    _NAME_WORD = r"[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ'\-]*"
    passengers = []
    _lines = pax_block.splitlines()
    for _i, _ln in enumerate(_lines):
        _mm = re.match(r"([A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ '\-]+?)\s+(\d{10,})\b", _ln)
        if not _mm:
            continue
        _nm = _mm.group(1)
        for _nxt in _lines[_i + 1:]:
            _cont = re.match(rf"((?:{_NAME_WORD}\s+)*{_NAME_WORD})(?=\s|$)", _nxt.strip())
            # a following passenger's own row, or a line that is not caps-led
            if not _cont or re.search(r"\d{10,}", _nxt):
                break
            _nm += " " + _cont.group(1)
        passengers.append({"name": _tr_title(_nm), "ticket_no": _mm.group(2), "seat": "",
                           "cabin_bag": "", "checked_bag": ""})
    # baggage is per-booking in these samples (not per-passenger) — apply to all pax.
    # See the "3-column table interleaving" note above for why "kg" isn't required
    # immediately after the weight number.
    cm = re.search(r"Check-?in Baggage\s*:\s*(\d+)\s*piece[s]?\s*x\s*(\d+)", t, re.I)
    checked_str = f"{cm.group(1)} piece x {cm.group(2)} kg" if cm else ""
    cam = re.search(r"Cabin Baggage\s*:\s*(\d+)\s*piece[s]?\s*x\s*(\d+)", t, re.I)
    cabin_str = f"{cam.group(1)} piece x {cam.group(2)} kg" if cam else ""
    for p in passengers:
        p["checked_bag"], p["cabin_bag"] = checked_str, cabin_str
    d["passengers"] = passengers or [{"name": "Not specified", "ticket_no": "Not specified",
                                      "cabin_bag": "", "checked_bag": "", "seat": ""}]

    # Seat selection — "Additional services" lists one "<DEP> - <ARR> : <SEAT>"
    # line per leg. A lone "-" means no seat was taken on that leg. The block
    # repeats per passenger on a multi-passenger booking and its shape there is
    # unverified, so seats are read ONLY for a single-passenger booking; more
    # than one and they stay blank rather than being attached to the wrong
    # traveller (§7 — wrong is worse than missing).
    seat_by_route = {}
    _seat_sec = re.search(r"Seat selection(.{0,1200}?)(?:\n\s*Fare details|\Z)", t, re.S | re.I)
    if _seat_sec and len(d["passengers"]) == 1:
        for _dep, _arr, _st in re.findall(
                r"\b([A-Z]{3})\s*-\s*([A-Z]{3})\s*:\s*([0-9]{1,3}[A-Z])\b", _seat_sec.group(1)):
            seat_by_route[(_dep, _arr)] = _st

    headers = list(_TA_DIR_RE.finditer(t))
    all_flights = []
    for i, h in enumerate(headers):
        start = h.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(t)
        # Scope to this direction's own "Flight details" listing; cut before
        # Fare Rules so the NEXT direction's stops can't bleed in.
        scoped = t[start:end].split("Fare Rules")[0]
        stops = list(_TA_STOP_RE.finditer(scoped))
        fnos = _TA_FNO_RE.findall(scoped)
        if len(stops) < 2 or len(stops) % 2 != 0 or len(fnos) != len(stops) // 2:
            continue   # unexpected shape for this direction — leave it out; qc_check
                       # will flag the booking for missing segments rather than guess
        cabin = (_m(scoped, r"(Economy|Business|First|Premium\s*Economy)\s*Class") or "Economy").title()
        # 2026-07-30 per-leg pax: Turkish Airlines states baggage in a Fare-Rules
        # block PER DIRECTION (not per leg), so read THIS direction's own figures
        # from its full block (including the Fare Rules the `scoped` slice cuts
        # off) and apply them to every leg in the direction.
        #
        # Seats: TA's PDF DOES carry them, in an "Additional services / Seat
        # selection" block that lists one "<DEP> - <ARR> : <SEAT>" line per leg
        # (2026-09-24 — the note here used to say TA carried no seat data, which
        # was true of the two 2026-07 files but not of newer ones; a seat the
        # client paid for was being dropped). Parsed once per booking below and
        # attached per leg by route.
        _dir_block = t[start:end]
        _dcm = re.search(r"Check-?in Baggage\s*:\s*(\d+)\s*piece[s]?\s*x\s*(\d+)", _dir_block, re.I)
        _dca = re.search(r"Cabin Baggage\s*:\s*(\d+)\s*piece[s]?\s*x\s*(\d+)", _dir_block, re.I)
        _dir_checked = f"{_dcm.group(1)} piece x {_dcm.group(2)} kg" if _dcm else checked_str
        _dir_cabin = f"{_dca.group(1)} piece x {_dca.group(2)} kg" if _dca else cabin_str
        _dir_pax = [{"name": p["name"], "cabin_bag": _dir_cabin,
                     "checked_bag": _dir_checked, "seat": ""} for p in d["passengers"]]
        base_date = to_ddmon(h.group(5))
        # Walk the calendar date forward across the WHOLE stop chain on any
        # time rollover (e.g. a 20:15 departure arriving 00:15 next day).
        dates = [base_date]
        for i2 in range(1, len(stops)):
            prev_t, cur_t = stops[i2 - 1].group(1), stops[i2].group(1)
            if cur_t < prev_t:
                dt = datetime.strptime(dates[-1], "%d %b %Y") + timedelta(days=1)
                dates.append(dt.strftime("%d %b %Y"))
            else:
                dates.append(dates[-1])
        for i2 in range(0, len(stops), 2):
            s0, s1 = stops[i2], stops[i2 + 1]
            dep_time, dep_city, _dep_country, dep_ap, dep_iata = s0.groups()
            arr_time, arr_city, _arr_country, arr_ap, arr_iata = s1.groups()
            dep_date, arr_date = dates[i2], dates[i2 + 1]
            _leg_seat = seat_by_route.get((dep_iata, arr_iata), "")
            _leg_pax = [dict(px, seat=_leg_seat) for px in _dir_pax]
            all_flights.append({
                "flight_no": _ta_norm_flight(fnos[i2 // 2]), "airline": "Turkish Airlines",
                "dep_iata": dep_iata, "arr_iata": arr_iata,
                "dep_city": _tr_title(dep_city), "arr_city": _tr_title(arr_city),
                "dep_airport": _tr_clean(dep_ap).strip(), "arr_airport": _tr_clean(arr_ap).strip(),
                "terminal": "", "arr_terminal": "",
                "dep_date": dep_date, "dep_time": dep_time,
                "arr_date": arr_date, "arr_time": arr_time,
                "cabin": cabin, "duration": _diff_hm(dep_date, dep_time, arr_date, arr_time),
                "pax": _leg_pax,
            })
    d["flights"] = all_flights
    return _finalize(d, ctx)


# ── generic segment parser (Akbar PDF fallback) ───────────────────────────
def _parse_generic_segments(text):
    flights = []
    pat = (r"\b([A-Z]{3})\b[^\n]{0,40}?\b([A-Z]{3})\b[^\n]{0,60}?([A-Z]{1,3}\s?\d{2,4})"
           r"[^\n]{0,60}?(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4})"
           r"[^\n]{0,40}?(\d{1,2}:\d{2})[^\n]{0,40}?(\d{1,2}:\d{2})")
    for mo in re.finditer(pat, text):
        flights.append({
            "dep_iata": mo.group(1), "arr_iata": mo.group(2), "flight_no": re.sub(r"\s", "", mo.group(3)),
            "dep_date": to_ddmon(mo.group(4)), "arr_date": to_ddmon(mo.group(4)),
            "dep_time": mo.group(5), "arr_time": mo.group(6), "airline": "", "cabin": "Not specified",
            "dep_city": "", "arr_city": "", "dep_airport": "", "arr_airport": "",
            "terminal": "", "arr_terminal": "", "duration": "",
        })
    return flights


# ── QC gate (Project Instructions §7/§12) — flag, don't guess ──────────────
def qc_check(d):
    if not d:
        return "No data extracted"
    if not d.get("pnr") or re.search(r"not specified", d["pnr"], re.I):
        return "Missing PNR"
    if not d.get("passengers"):
        return "No passengers"
    if any(not p.get("name") or re.search(r"not specified", p["name"], re.I) for p in d["passengers"]):
        return "Passenger name missing"
    if not d.get("segments"):
        return "No flight segments"
    if d.get("status") and not re.search(r"confirm", d["status"], re.I):
        return "Status not Confirmed: " + d["status"]
    for g in d["segments"]:
        for f in g.get("flights", []):
            if not all([f.get("flight_no"), f.get("dep_iata"), f.get("arr_iata"),
                        f.get("dep_time"), f.get("arr_time")]):
                return "A segment is missing flight number / airport / time"
    return None


# ── Airport-name reference table ───────────────────────────────────────────
# Only ONE portal (Alhind) states airport names in a machine-readable way. The
# other four give the city and the IATA code but no name — Akbar's PDF does
# contain it, but pdfplumber linearises the From/To cells so badly that a name
# cannot be reliably attributed to the departure vs the arrival side (the same
# scrambling documented in §9), and printing "King Fahd" under the wrong airport
# would be worse than printing nothing. So the name comes from this table
# instead, keyed by IATA.
#
# This is a REFERENCE table, not extracted data, and that distinction is why it
# is allowed here while the equivalent terminal table was rejected (§8,
# 2026-07-27): an airport's NAME is a stable, single-valued fact — JED is King
# Abdulaziz International Airport on every ticket, every airline, every season.
# A TERMINAL is not: it varies by carrier, route and schedule at hubs like
# IST/DXB/JED, so a static terminal map would confidently print wrong ones.
#
# It is applied as a BACKFILL ONLY (generate_itinerary_v3.build_html): whatever
# the document itself stated always wins, and an IATA not listed here simply
# renders no name, exactly as today. Add codes as new routes appear.
AIRPORT_NAMES = {
    # Southeast Asia (first sold 2026-08-24, multi-city 873UGS RUH-HKT/BKK-RUH)
    "BKK": "Suvarnabhumi Airport",
    "DMK": "Don Mueang International Airport",
    "HKT": "Phuket International Airport",
    "KUL": "Kuala Lumpur International Airport",
    "SIN": "Singapore Changi Airport",
    "CGK": "Soekarno-Hatta International Airport",
    # Saudi Arabia
    "JED": "King Abdulaziz International Airport",
    "RUH": "King Khalid International Airport",
    "DMM": "King Fahd International Airport",
    "MED": "Prince Mohammad Bin Abdulaziz International Airport",
    "AHB": "Abha International Airport",
    "TIF": "Taif International Airport",
    "ELQ": "Prince Naif Bin Abdulaziz International Airport",
    "TUU": "Tabuk Regional Airport",
    "GIZ": "Jazan King Abdullah bin Abdulaziz Airport",
    # Gulf
    "DXB": "Dubai International Airport",
    "DWC": "Al Maktoum International Airport",
    "AUH": "Zayed International Airport",
    "SHJ": "Sharjah International Airport",
    "DOH": "Hamad International Airport",
    "KWI": "Kuwait International Airport",
    "BAH": "Bahrain International Airport",
    "MCT": "Muscat International Airport",
    "SLL": "Salalah International Airport",
    # Turkiye
    "IST": "Istanbul Airport",
    "SAW": "Istanbul Sabiha Gokcen International Airport",
    "ESB": "Ankara Esenboga Airport",
    "ADB": "Izmir Adnan Menderes Airport",
    "AYT": "Antalya Airport",
    "ADA": "Adana Sakirpasa Airport",
    "TZX": "Trabzon Airport",
    "GZT": "Gaziantep Airport",
    "DIY": "Diyarbakir Airport",
    "VAN": "Van Ferit Melen Airport",
    "ERZ": "Erzurum Airport",
    "MLX": "Malatya Erhac Airport",
    # Pakistan
    "ISB": "Islamabad International Airport",
    "KHI": "Jinnah International Airport",
    "LHE": "Allama Iqbal International Airport",
    "PEW": "Bacha Khan International Airport",
    "MUX": "Multan International Airport",
    "SKT": "Sialkot International Airport",
    "LYP": "Faisalabad International Airport",
    # India
    "DEL": "Indira Gandhi International Airport",
    "BOM": "Chhatrapati Shivaji Maharaj International Airport",
    "MAA": "Chennai International Airport",
    "BLR": "Kempegowda International Airport",
    "HYD": "Rajiv Gandhi International Airport",
    "CCU": "Netaji Subhas Chandra Bose International Airport",
    "COK": "Cochin International Airport",
    "TRV": "Trivandrum International Airport",
    "CCJ": "Calicut International Airport",
    "CNN": "Kannur International Airport",
    "AMD": "Ahmedabad International Airport",
    "GOI": "Dabolim Airport",
    "LKO": "Chaudhary Charan Singh International Airport",
    # 2026-12-07: H6SI3J showed Mangaluru (IXE) as a bare city — the e-mail's coverage check caught it. Added with the other
    # Indian airports that have scheduled or international service (official names only; never a terminal).
    "IXE": "Mangaluru International Airport",
    "CJB": "Coimbatore International Airport",
    "TRZ": "Tiruchirappalli International Airport",
    "IXM": "Madurai Airport",
    "TCR": "Tuticorin Airport",
    "TIR": "Tirupati Airport",
    "VGA": "Vijayawada International Airport",
    "VTZ": "Visakhapatnam International Airport",
    "PNQ": "Pune Airport",
    "GOX": "Manohar International Airport",
    "NAG": "Dr. Babasaheb Ambedkar International Airport",
    "IDR": "Devi Ahilya Bai Holkar Airport",
    "BHO": "Raja Bhoj Airport",
    "RPR": "Swami Vivekananda Airport",
    "JAI": "Jaipur International Airport",
    "UDR": "Maharana Pratap Airport",
    "JDH": "Jodhpur Airport",
    "ATQ": "Sri Guru Ram Dass Jee International Airport",
    "IXC": "Shaheed Bhagat Singh International Airport",
    "SXR": "Sheikh ul-Alam International Airport",
    "IXJ": "Jammu Airport",
    "IXL": "Kushok Bakula Rimpochee Airport",
    "DED": "Jolly Grant Airport",
    "VNS": "Lal Bahadur Shastri International Airport",
    "PAT": "Jay Prakash Narayan Airport",
    "GAY": "Gaya Airport",
    "BBI": "Biju Patnaik International Airport",
    "IXR": "Birsa Munda Airport",
    "IXB": "Bagdogra Airport",
    "GAU": "Lokpriya Gopinath Bordoloi International Airport",
    "IMF": "Bir Tikendrajit International Airport",
    "IXA": "Maharaja Bir Bikram Airport",
    "STV": "Surat International Airport",
    "RAJ": "Rajkot International Airport",
    "BDQ": "Vadodara Airport",
    "IXG": "Belagavi Airport",
    "HBX": "Hubli Airport",
    "AGR": "Agra Airport",
    # 2026-12-07 (owner: "add the remaining Indian airport names too"): every code in INDIA_IATA now has a name.
    "AJL": "Lengpui Airport",
    "BEP": "Bellary Airport",
    "BHJ": "Bhuj Airport",
    "CDP": "Kadapa Airport",
    "DBR": "Darbhanga Airport",
    "DIB": "Dibrugarh Airport",
    "DMU": "Dimapur Airport",
    "GWL": "Gwalior Airport",
    "HJR": "Khajuraho Airport",
    "IXD": "Prayagraj Airport",
    "IXS": "Silchar Airport",
    "IXU": "Aurangabad Airport",
    "IXW": "Sonari Airport",
    "IXY": "Kandla Airport",
    "IXZ": "Veer Savarkar International Airport",
    "JGA": "Jamnagar Airport",
    "JLR": "Jabalpur Airport",
    "JRG": "Veer Surendra Sai Airport",
    "JRH": "Jorhat Airport",
    "KLH": "Kolhapur Airport",
    "KNU": "Kanpur Airport",
    "KUU": "Kullu Manali Airport",
    "MYQ": "Mysuru Airport",
    "PBD": "Porbandar Airport",
    "PGH": "Pantnagar Airport",
    "RJA": "Rajahmundry Airport",
    "SAG": "Shirdi Airport",
    "SHL": "Shillong Airport",
    "SLV": "Shimla Airport",
    "TEZ": "Tezpur Airport",
    # 2026-12-07 (owner: "add the Pakistan airport names too"): KHI/LHE/ISB/PEW/MUX/SKT/LYP were already here.
    "UET": "Quetta International Airport",
    "SKZ": "Sukkur Airport",
    "GWD": "New Gwadar International Airport",
    "RYK": "Shaikh Zayed International Airport",
    "DEA": "Dera Ghazi Khan International Airport",
    "TUK": "Turbat International Airport",
    "BHV": "Bahawalpur Airport",
    "GIL": "Gilgit Airport",
    "KDU": "Skardu International Airport",
    "CJL": "Chitral Airport",
    "DSK": "Dera Ismail Khan Airport",
    "PJG": "Panjgur Airport",
    "MJD": "Moenjodaro Airport",
    "WNS": "Nawabshah Airport",
    "HDD": "Hyderabad Airport",
    # 2026-12-07 (owner: "add the Bangladesh and Sri Lanka airport names too"): DAC and CMB were already here.
    "CGP": "Shah Amanat International Airport",
    "ZYL": "Osmani International Airport",
    "CXB": "Cox's Bazar International Airport",
    "JSR": "Jessore Airport",
    "RJH": "Shah Makhdum Airport",
    "SPD": "Saidpur Airport",
    "BZL": "Barisal Airport",
    "IRD": "Ishwardi Airport",
    "HRI": "Mattala Rajapaksa International Airport",
    "JAF": "Jaffna International Airport",
    "RML": "Colombo International Airport, Ratmalana",
    "TRR": "China Bay Airport",
    "BTC": "Batticaloa International Airport",
    "KCT": "Koggala Airport",
    # 2026-12-07 (owner: "enhance the airport list of Turkey, Saudi Arabia, all GCC, Pakistan, India, Bangladesh,
    # Philippines"): every airport with scheduled passenger service in those countries; names only, never a terminal.
    # Turkey
    "DLM": "Dalaman Airport",
    "BJV": "Milas-Bodrum Airport",
    "COV": "Cukurova International Airport",
    "KYA": "Konya Airport",
    "ASR": "Kayseri Airport",
    "SZF": "Samsun Carsamba Airport",
    "EZS": "Elazig Airport",
    "HTY": "Hatay Airport",
    "GZP": "Gazipasa-Alanya Airport",
    "OGU": "Ordu-Giresun Airport",
    "RZV": "Rize-Artvin Airport",
    "BAL": "Batman Airport",
    "MQM": "Mardin Airport",
    "GNY": "Sanliurfa GAP Airport",
    "NAV": "Nevsehir Kapadokya Airport",
    "KSY": "Kars Harakani Airport",
    "AJI": "Agri Ahmed-i Hani Airport",
    "EDO": "Balikesir Koca Seyit Airport",
    "DNZ": "Denizli Cardak Airport",
    "KCM": "Kahramanmaras Airport",
    "ISE": "Isparta Suleyman Demirel Airport",
    "MSR": "Mus Sultan Alparslan Airport",
    "SXZ": "Siirt Airport",
    "VAS": "Sivas Nuri Demirag Airport",
    "TEQ": "Tekirdag Corlu Ataturk Airport",
    "KZR": "Zafer Airport",
    "ERC": "Erzincan Yildirim Akbulut Airport",
    "ADF": "Adiyaman Airport",
    "NOP": "Sinop Airport",
    "KFS": "Kastamonu Airport",
    "AOE": "Eskisehir Hasan Polatkan Airport",
    "USQ": "Usak Airport",
    "TJK": "Tokat Airport",
    "BGG": "Bingol Airport",
    "YKO": "Hakkari Yuksekova Airport",
    "IGD": "Igdir Sehit Bulent Aydin Airport",
    "CKZ": "Canakkale Airport",
    "ONQ": "Zonguldak Caycuma Airport",
    # Saudi Arabia
    "BHH": "Bisha Domestic Airport",
    "ULH": "AlUla International Airport",
    "TUI": "Turaif Domestic Airport",
    "URY": "Gurayat Domestic Airport",
    "RAH": "Rafha Domestic Airport",
    "SHW": "Sharurah Domestic Airport",
    "EJH": "Al Wajh Domestic Airport",
    "AQI": "Al Qaisumah Airport",
    "RSI": "Red Sea International Airport",
    "NUM": "Neom Bay Airport",
    # UAE / Oman (Qatar, Bahrain, Kuwait have one airport each, already listed)
    "RKT": "Ras Al Khaimah International Airport",
    "FJR": "Fujairah International Airport",
    "AAN": "Al Ain International Airport",
    "DQM": "Duqm International Airport",
    "KHS": "Khasab Airport",
    "OHS": "Sohar International Airport",
    # Philippines
    "DVO": "Francisco Bangoy International Airport",
    "ILO": "Iloilo International Airport",
    "KLO": "Kalibo International Airport",
    "MPH": "Godofredo P. Ramos Airport",
    "PPS": "Puerto Princesa International Airport",
    "TAG": "Bohol-Panglao International Airport",
    "BCD": "Bacolod-Silay Airport",
    "CGY": "Laguindingan Airport",
    "ZAM": "Zamboanga International Airport",
    "GES": "General Santos International Airport",
    "TAC": "Daniel Z. Romualdez Airport",
    "LAO": "Laoag International Airport",
    "DGT": "Sibulan Airport",
    "BXU": "Bancasi Airport",
    "USU": "Francisco B. Reyes Airport",
    "TUG": "Tuguegarao Airport",
    "DRP": "Bicol International Airport",
    "SJI": "San Jose Airport",
    "RXS": "Roxas Airport",
    "CYZ": "Cauayan Airport",
    "VRC": "Virac Airport",
    "PAG": "Pagadian Airport",
    "DPL": "Dipolog Airport",
    "OZC": "Labo Airport",
    "CBO": "Awang Airport",
    "IAO": "Sayak Airport",
    "SUG": "Surigao Airport",
    "CYP": "Calbayog Airport",
    "WNP": "Naga Airport",
    "MBT": "Moises R. Espinosa Airport",
    "BSO": "Basco Airport",
    "SFS": "Subic Bay International Airport",
    # China (2026-12-21: 8B3BKC from Beijing Daxing showed the city only)
    "PKX": "Beijing Daxing International Airport",
    "SHA": "Shanghai Hongqiao International Airport",
    "SZX": "Shenzhen Bao'an International Airport",
    "CTU": "Chengdu Shuangliu International Airport",
    "TFU": "Chengdu Tianfu International Airport",
    "CKG": "Chongqing Jiangbei International Airport",
    "KMG": "Kunming Changshui International Airport",
    "XIY": "Xi'an Xianyang International Airport",
    "HGH": "Hangzhou Xiaoshan International Airport",
    "WUH": "Wuhan Tianhe International Airport",
    "CSX": "Changsha Huanghua International Airport",
    "XMN": "Xiamen Gaoqi International Airport",
    "NKG": "Nanjing Lukou International Airport",
    "TAO": "Qingdao Jiaodong International Airport",
    "CGO": "Zhengzhou Xinzheng International Airport",
    "SYX": "Sanya Phoenix International Airport",
    "HAK": "Haikou Meilan International Airport",
    "TSN": "Tianjin Binhai International Airport",
    "DLC": "Dalian Zhoushuizi International Airport",
    "SHE": "Shenyang Taoxian International Airport",
    "HRB": "Harbin Taiping International Airport",
    "FOC": "Fuzhou Changle International Airport",
    "NNG": "Nanning Wuxu International Airport",
    "KWE": "Guiyang Longdongbao International Airport",
    "MFM": "Macau International Airport",
    # India (airports outside the original India list, incl. new ones: Navi Mumbai, Noida, Ayodhya)
    "HSR": "Rajkot International Airport",
    "NMI": "Navi Mumbai International Airport",
    "DXN": "Noida International Airport",
    "AYJ": "Maharishi Valmiki International Airport",
    "KQH": "Kishangarh Airport",
    "DHM": "Kangra Airport",
    "RDP": "Kazi Nazrul Islam Airport",
    "JSA": "Jaisalmer Airport",
    "BKB": "Bikaner Airport",
    "HGI": "Donyi Polo Airport",
    "PYG": "Pakyong Airport",
    "IXI": "Lilabari Airport",
    "BEK": "Bareilly Airport",
    "DGH": "Deoghar Airport",
    "VDY": "Jindal Vijaynagar Airport",
    "SXV": "Salem Airport",
    "NDC": "Nanded Airport",
    "KJB": "Kurnool Airport",
    "BHU": "Bhavnagar Airport",
    "DIU": "Diu Airport",
    "BUP": "Bathinda Airport",
    "IXP": "Pathankot Airport",
    "IXK": "Keshod Airport",
    "GOP": "Gorakhpur Airport",
    # Elsewhere on the network
    "CAI": "Cairo International Airport",
    "AMM": "Queen Alia International Airport",
    "BEY": "Beirut Rafic Hariri International Airport",
    "KTM": "Tribhuvan International Airport",
    "DAC": "Hazrat Shahjalal International Airport",
    "CMB": "Bandaranaike International Airport",
    "MLE": "Velana International Airport",
    "KUL": "Kuala Lumpur International Airport",
    "CGK": "Soekarno-Hatta International Airport",
    "LHR": "London Heathrow Airport",
    # Added 2026-12-01 after booking 7CTIDZ (CMB-BKK-MNL, Thai Airways): Manila had no entry, so the arrival card showed only
    # "Terminal 3". Stable, single-valued names only (the same rule as above - a TERMINAL is never added here).
    # Philippines
    "MNL": "Ninoy Aquino International Airport",
    "CEB": "Mactan-Cebu International Airport",
    "CRK": "Clark International Airport",
    # Saudi Arabia (domestic)
    "ABT": "Al-Baha Domestic Airport",
    "YNB": "Prince Abdul Mohsin bin Abdulaziz Airport",
    "EAM": "Najran Domestic Airport",
    "HOF": "Al-Ahsa International Airport",
    "AJF": "Al-Jouf Domestic Airport",
    "HAS": "Ha'il Regional Airport",
    "ELQ": "Prince Nayef bin Abdulaziz International Airport",
    "RAE": "Arar Domestic Airport",
    "WAE": "Wadi al-Dawasir Domestic Airport",
    "DWD": "Dawadmi Domestic Airport",
    # East and Southeast Asia
    "HKG": "Hong Kong International Airport",
    "ICN": "Incheon International Airport",
    "NRT": "Narita International Airport",
    "HND": "Tokyo Haneda Airport",
    "PEK": "Beijing Capital International Airport",
    "PVG": "Shanghai Pudong International Airport",
    "CAN": "Guangzhou Baiyun International Airport",
    "TPE": "Taiwan Taoyuan International Airport",
    "SGN": "Tan Son Nhat International Airport",
    "HAN": "Noi Bai International Airport",
    "RGN": "Yangon International Airport",
    "CNX": "Chiang Mai International Airport",
    "USM": "Samui Airport",
    "DPS": "Ngurah Rai International Airport",
    "SUB": "Juanda International Airport",
    "PNH": "Phnom Penh International Airport",
    "REP": "Siem Reap-Angkor International Airport",
    # Europe and Africa
    "LGW": "London Gatwick Airport",
    "MAN": "Manchester Airport",
    "CDG": "Paris Charles de Gaulle Airport",
    "FRA": "Frankfurt Airport",
    "AMS": "Amsterdam Airport Schiphol",
    "MUC": "Munich Airport",
    "ZRH": "Zurich Airport",
    "VIE": "Vienna International Airport",
    "ADD": "Addis Ababa Bole International Airport",
    "NBO": "Jomo Kenyatta International Airport",
    "CMN": "Mohammed V International Airport",
    "TUN": "Tunis-Carthage International Airport",
    # Added 2026-12-02 after booking AS261969749 (Dallas/New York printed only "Terminal n"): major US, Canada, Australia and
    # European airports. Names only, never a terminal (the static table never carries one, §8 2026-07-27).
    "DFW": "Dallas/Fort Worth International Airport",
    "JFK": "John F. Kennedy International Airport",
    "EWR": "Newark Liberty International Airport",
    "LAX": "Los Angeles International Airport",
    "ORD": "Chicago O'Hare International Airport",
    "ATL": "Hartsfield-Jackson Atlanta International Airport",
    "IAH": "George Bush Intercontinental Airport",
    "IAD": "Washington Dulles International Airport",
    "BOS": "Boston Logan International Airport",
    "SFO": "San Francisco International Airport",
    "SEA": "Seattle-Tacoma International Airport",
    "MIA": "Miami International Airport",
    "DTW": "Detroit Metropolitan Airport",
    "MSP": "Minneapolis-Saint Paul International Airport",
    "PHL": "Philadelphia International Airport",
    "CLT": "Charlotte Douglas International Airport",
    "LAS": "Harry Reid International Airport",
    "PHX": "Phoenix Sky Harbor International Airport",
    "DEN": "Denver International Airport",
    "MCO": "Orlando International Airport",
    "YYZ": "Toronto Pearson International Airport",
    "YVR": "Vancouver International Airport",
    "YUL": "Montreal-Trudeau International Airport",
    "SYD": "Sydney Kingsford Smith Airport",
    "MEL": "Melbourne Airport",
    "FCO": "Leonardo da Vinci-Fiumicino Airport",
    "MAD": "Adolfo Suarez Madrid-Barajas Airport",
    "BCN": "Josep Tarradellas Barcelona-El Prat Airport",
    "ATH": "Athens International Airport",
    "BRU": "Brussels Airport",
    "CPH": "Copenhagen Airport",
    "DUB": "Dublin Airport",
    "OSL": "Oslo Airport",
    "ARN": "Stockholm Arlanda Airport",
    "MXP": "Milan Malpensa Airport",
    "GVA": "Geneva Airport",
    "BUD": "Budapest Ferenc Liszt International Airport",
    "WAW": "Warsaw Chopin Airport",
    "PRG": "Vaclav Havel Airport Prague",
    "LIS": "Lisbon Humberto Delgado Airport",
    "SVO": "Sheremetyevo International Airport",
}


# ── India-arrival detection (drives the Air Suvidha guide attachment) ──────
# Air Suvidha 2.0 is a health self-declaration required for INTERNATIONAL
# arrivals into India. So the trigger is: a booking that contains at least one
# flight whose ARRIVAL airport is in India while its DEPARTURE airport is not —
# i.e. an inbound international leg. Purely domestic Indian hops (both ends in
# India) do NOT trigger it. IATA codes of Indian airports (international + major
# domestic; the domestic ones matter so a domestic leg isn't mistaken for an
# international arrival).
INDIA_IATA = {
    "DEL", "BOM", "MAA", "BLR", "HYD", "CCU", "COK", "TRV", "CJB", "CCJ",
    "GOI", "GOX", "AMD", "PNQ", "JAI", "LKO", "VNS", "IXC", "ATQ", "GAU",
    "IXE", "TIR", "TRZ", "IXM", "VTZ", "NAG", "IXB", "BBI", "PAT", "IXZ",
    "IXA", "IMF", "IXJ", "SXR", "KNU", "BDQ", "STV", "HBX", "IXR", "RPR",
    "IDR", "BHO", "JLR", "IXD", "GWL", "DED", "IXL", "JDH", "UDR", "BHJ",
    "DIB", "IXS", "TEZ", "RJA", "VGA", "MYQ", "IXU", "JRH", "DMU", "SHL",
    "AJL", "IXG", "JGA", "PBD", "RAJ", "CDP", "JRG", "GAY", "IXW", "DBR",
    "KUU", "SLV", "AGR", "HJR", "PGH", "SAG", "KLH", "TCR", "BEP", "IXY",
    "HSR", "NMI", "DXN", "AYJ", "KQH", "DHM", "RDP", "JSA", "BKB", "HGI", "PYG", "IXI", "BEK", "DGH", "VDY", "SXV", "NDC", "KJB", "BHU", "DIU", "BUP", "IXP", "IXK", "GOP",   # 2026-12-07: Indian airports that were missing here
    "CNN",   # Kannur (2026-12-07): was missing, so a Gulf->Kannur ticket got no Air Suvidha guide
}


def india_arrival(data):
    """True if the booking includes an INTERNATIONAL flight arriving in India
    (arrival in India, departure outside India). Triggers the Air Suvidha guide."""
    for seg in (data or {}).get("segments", []):
        for f in seg.get("flights", []):
            arr = (f.get("arr_iata") or "").strip().upper()
            dep = (f.get("dep_iata") or "").strip().upper()
            if arr in INDIA_IATA and dep and dep not in INDIA_IATA:
                return True
    return False


# ── disruption watch (cancellations / schedule changes) ─────────────────────
# The PORTALS registry only ever matches NEW ticket CONFIRMATIONS. Cancellation
# and schedule-change emails have different subjects and were slipping past the
# automation entirely — buried in the cs@ inbox and missed by staff. The cloud
# runner (main.scan_disruptions) does a subject-line keyword scan of the whole
# inbox and raises ONE private ACTION-REQUIRED alert per new match.
#
# Two lists, on purpose:
#   * DISRUPTION_QUERY_TERMS — the COARSE net handed to Gmail search (spelled-out
#     words Gmail tokenises well).
#   * DISRUPTION_KEYWORDS    — the AUTHORITATIVE substring stems checked here in
#     Python (unit-tested offline, no Gmail needed). Gmail returns candidates;
#     disruption_match() has the final say so the rule is testable and precise.
# Tuned broad on purpose (better a rare false alarm than a missed cancellation);
# refine the lists as real false alarms surface.
# NOTE: both lists were cross-checked (2026-07-19) against REAL disruption emails
# across the whole cs@ mailbox. Confirmed templates the watch must catch:
#   aJet      "Flight change information" / "Flight Schedule Change Information"
#   IndiGo    "Your Revised IndiGo Itinerary"
#   airblue   "Flight Delayed Notification"
#   Turkish   "Schedule Change"
#   flydubai  "Booking cancelled #..." / "Important changes to your booking: ..."
#   Qatar     "Your flight schedule has changed"
#   Emirates  "The departure time has changed for your flight to ..."
#   Etihad    "Important: Flight change"
#   ITA       "Delay of your flight to ..."
#   Gulf Air  "Gulf Air Flight Time Change"
#   Fly Jinnah"Fly Jinnah Booking Change Notification"
#   Himalaya  "FLIGHT CANCELLATION INFORMATION" / "SCHEDULE CHANGE INFORMATION"
#   Akbar/Alhind B2B  "SCHEDULE CHANGE // <PNR>" / "FLIGHT DISRUPTED"
# Must NOT match (real noise in the same mailbox): "Update on your upcoming flight"
# / "Update on your flight to <city>" (upsell), "Oman Air - Important Update",
# "PIA Contact Change" (contact info, not the flight), and Air Arabia "Itinerary
# for the Reservation <ref>" (a confirmation) — hence no bare "change"/"itinerary"
# keyword. Keep the lists in sync if new templates appear.
DISRUPTION_QUERY_TERMS = [
    "cancel", "cancelled", "canceled", "cancellation", "cancelling",
    "reschedule", "rescheduled", "rescheduling",
    "schedule change", "flight change", "time change", "timing change",
    "changed", "changes", "booking change",
    "revised", "itinerary change", "updated itinerary",
    "delay", "delayed", "postponed",
    "disruption", "disrupted", "rebooked", "rebooking", "new departure",
]

DISRUPTION_KEYWORDS = [
    "cancel",              # cancelled / cancellation / canceled / cancelling
    "reschedul",           # reschedule(d) / rescheduling
    "schedule change", "change in schedule",
    "schedule has changed",   # Qatar "Your flight schedule has changed"
    "flight change", "flight changed",
    "time change", "timing change",
    "has changed",         # Emirates "departure time has changed" / generic
    "booking change",      # Fly Jinnah "Booking Change Notification"
    "change to your booking", "changes to your booking",   # flydubai
    "revised",             # "Your Revised IndiGo Itinerary" / revised departure
    "itinerary change", "updated itinerary",
    "delay",               # delayed / delay ("Flight Delayed Notification")
    "postponed", "brought forward",
    "disrupt",             # disruption / disrupted
    "rebook",              # rebook / rebooked / rebooking
    "new departure", "departure change",
]


# NEGATIVE rule, checked BEFORE the keywords. We routinely ASK Alhind / Akbar to
# cancel, refund or reissue a ticket; their B2B desk then replies inside that
# thread. The reply is from THEIR domain (so `-from:<our domains>` can't catch it)
# and its subject carries our own words — "CANCELLATION AND REFUND REQUEST",
# "REQUEST FOR TICKET CANCELLATION" — so "cancel" matched and the watch raised an
# ACTION REQUIRED alert for a cancellation WE initiated and already know about.
#
# The discriminator, checked against every real example in the cs@ mailbox: a
# subject framing the matter as a REQUEST is our own ticket thread; an airline
# NOTIFIES, it does not send us requests. Verified 2026-10-13 — present in 6/6 of
# our own request threads and 0/4 genuine disruptions, including the two that come
# from Alhind's own address ("FLIGHT CANCELLATION INFORMATION //<ref>" forwarded
# from Himalaya, and "RE: ALQ...- FLIGHT DISRUPTED"), which both still alert.
#
# Matched as a WHOLE WORD on purpose: every real subject uses the bare noun
# ("... REFUND REQUEST"), while an airline might plausibly write "action
# requested" — and `\brequest\b` leaves that one alerting. Fails OPEN, per §7:
# a rare false alarm beats a missed cancellation.
_DISRUPTION_EXCLUDE_RE = re.compile(r"\brequest\b", re.I)


def disruption_match(subject):
    """Return the first disruption keyword found in `subject` (case-insensitive
    substring match), or "" if none. Pure/offline — the authoritative filter
    behind main.scan_disruptions, so the exact rule is unit-tested without Gmail.
    Cross-checked against real airline/B2B disruption subjects (see note above).

    A subject that frames the matter as OUR OWN request (see
    `_DISRUPTION_EXCLUDE_RE`) never matches, however many disruption keywords it
    also contains — it is our B2B cancellation/refund thread coming back, not a
    disruption the airline is telling us about."""
    s = (subject or "").lower()
    if _DISRUPTION_EXCLUDE_RE.search(s):
        return ""
    for kw in DISRUPTION_KEYWORDS:
        if kw in s:
            return kw
    return ""


def disruption_category(subject="", preview="", keyword=""):
    """Classify a disruption into 'cancellation' | 'delay' | 'schedule_change'
    from its subject + preview (keyword as a fallback signal). Used only to
    colour/label the alert e-mail — it never gates whether an alert is sent.

    CANCELLATION wins over everything: an email whose subject is only "Flight
    change information" but whose body says "has been canceled" IS a cancellation
    (this is the real aJet case), so we look at the preview text too, not just the
    subject/keyword."""
    text = f"{subject} {preview} {keyword}".lower()
    if "cancel" in text:
        return "cancellation"
    if "delay" in text or "postpone" in text:
        return "delay"
    return "schedule_change"


# A booking reference / PNR following a strong label. The code group is OUTSIDE
# the case-insensitive scope so it only matches an UPPERCASE alnum token (a real
# PNR shape like Turkish's "UCHMPF"), never the lowercase prose around it.
_DISRUPTION_PNR_RE = re.compile(
    r"(?i:reservation\s+code|reservation\s+number|reservation\s+no|"
    r"booking\s+reference|booking\s+ref(?:erence)?|booking\s+code|booking\s+id|"
    r"record\s+locator|file\s+key|\bPNR\b)"
    r"[\s:#/\-]*([A-Z0-9]{5,7})\b")
# Uppercase words that can follow "PNR"/"booking ..." but are NOT a code — keeps a
# stray "PNR CHANGED" from becoming a bogus dedup key.
_DISRUPTION_STOPWORDS = {
    "CHANGE", "CHANGED", "CANCEL", "CANCELLED", "CANCELED", "FLIGHT", "UPDATE",
    "UPDATED", "DELAY", "DELAYED", "BOOKING", "TICKET", "STATUS", "NUMBER",
    "PLEASE", "REVISED", "INFORM", "NOTICE", "ALERT", "ACTION", "DETAILS",
}


# The disruption's ACTIONABLE facts — flight number, route, date, times. These
# are what make one notice genuinely different from another; the surrounding
# prose (greeting, apology wording) is not. Used to fingerprint a notice so an
# airline's identical re-sends collapse while a real revision still alerts.
_FACT_FLIGHT = re.compile(r"\b((?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z]))\s?-?\s?(\d{2,4})\b")
_FACT_ROUTE = re.compile(r"\b([A-Z]{3})\s*[-–>]+\s*([A-Z]{3})\b")
_FACT_HHMM = re.compile(r"\b(\d{1,2}:\d{2})\b")
_FACT_HHMM4 = re.compile(r"\b(\d{4})\s*-\s*(\d{4})\b")          # IndiGo "0510-0755"
_FACT_DATE = re.compile(
    r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*)\b", re.I)


def disruption_facts(text=""):
    """Order-stable fingerprint of the flight facts in a disruption notice.
    Empty string when the notice carries no extractable facts."""
    t = text or ""
    facts = set()
    for m in _FACT_FLIGHT.finditer(t):
        facts.add(f"{m.group(1)}{m.group(2)}")
    for m in _FACT_ROUTE.finditer(t):
        facts.add(f"{m.group(1)}-{m.group(2)}")
    for m in _FACT_HHMM.finditer(t):
        facts.add(m.group(1))
    for m in _FACT_HHMM4.finditer(t):
        facts.add(f"{m.group(1)}-{m.group(2)}")
    for m in _FACT_DATE.finditer(t):
        facts.add(re.sub(r"\s+", " ", m.group(1)).strip().title())
    return "|".join(sorted(facts))


# Sender domain -> the airline / portal name a person recognises. Used ONLY to label an alert; an
# unknown domain falls back to its second-level name, title-cased ("flynas.com" -> "Flynas").
_SENDER_NAMES = {
    "turkishairlines.com": "Turkish Airlines", "thy.com": "Turkish Airlines", "ajet.com": "aJet",
    "flypgs.com": "Pegasus", "goindigo.in": "IndiGo", "goindigo.com": "IndiGo", "saudia.com": "Saudia",
    "flynas.com": "flynas", "flyadeal.com": "flyadeal", "airindia.com": "Air India",
    "airindiaexpress.com": "Air India Express", "gulfair.com": "Gulf Air", "flydubai.com": "flydubai",
    "emirates.com": "Emirates", "qatarairways.com": "Qatar Airways", "etihad.com": "Etihad",
    "lufthansa.com": "Lufthansa", "airarabia.com": "Air Arabia", "alhindsanchar.com": "Alhind",
    "akbartravels.com": "Akbar Travels", "consolidator.aero": "Consolidator", "tconsolidator.com": "Consolidator",
}


def sender_label(sender=""):
    """'Turkish Airlines <onlineticket@mail.turkishairlines.com>' -> 'Turkish Airlines'."""
    m = re.search(r"@([A-Za-z0-9.\-]+)", sender or "")
    if not m:
        return (sender or "").strip() or "Unknown sender"
    dom = m.group(1).lower()
    for known, name in _SENDER_NAMES.items():
        if dom == known or dom.endswith("." + known):
            return name
    parts = dom.split(".")
    core = parts[-3] if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net") else (parts[-2] if len(parts) >= 2 else dom)
    return core.title()


def disruption_summary(subject="", preview="", sender=""):
    """What a person needs to see at a glance about a disruption notice — pulled with the SAME patterns
    the dedup fingerprint uses, from the subject + preview only (nothing is guessed or inferred).
    Every field is optional; a missing one is simply absent, never invented."""
    text = f"{subject}  {preview}"
    pnr = ""
    for m in _DISRUPTION_PNR_RE.finditer(text):
        c = m.group(1).upper()
        if c not in _DISRUPTION_STOPWORDS:
            pnr = c
            break
    flights, routes, dates, times = [], [], [], []
    for m in _FACT_FLIGHT.finditer(text):
        f = f"{m.group(1)} {m.group(2)}"
        if f not in flights:
            flights.append(f)
    for m in _FACT_ROUTE.finditer(text):
        r = f"{m.group(1)} → {m.group(2)}"
        if r not in routes:
            routes.append(r)
    for m in _FACT_DATE.finditer(text):
        d = re.sub(r"\s+", " ", m.group(1)).strip().title()
        if d not in dates:
            dates.append(d)
    for m in _FACT_HHMM.finditer(text):
        if m.group(1) not in times:
            times.append(m.group(1))
    return {"pnr": pnr, "airline": sender_label(sender), "flights": flights[:3], "routes": routes[:2],
            "dates": dates[:2], "times": times[:3]}


def revision_key(refs) -> str:
    """Public-safe key for the revision counter: a truncated SHA-256 of the
    booking's reference(s).

    The counter has to live in the repo so it survives between runs, and the repo
    is PUBLIC — so the raw PNR must never be written to it (§11; the disruption
    log made exactly that mistake on 2026-07-22 and was scrubbed). Hashing keeps
    the counter working while storing nothing a reader could tie to a passenger.

    `refs` is a list (split-carrier bookings carry one reference per airline) or a
    single string. Order and case are normalised so the same booking always keys
    the same way. An empty reference gives "" — the caller then skips counting
    rather than lumping unrelated bookings under one key.
    """
    if isinstance(refs, str):
        refs = [refs]
    joined = "/".join(sorted(r.strip().upper() for r in (refs or []) if r and r.strip()))
    if not joined:
        return ""
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def disruption_dedup_key(subject="", preview="", sender="", category=""):
    """Booking-level dedup key for the disruption watch, or "" if no reliable
    booking reference can be extracted (caller then falls back to message_id).

    Airlines re-send a disruption notice for the SAME booking repeatedly, each a
    NEW message_id — Turkish Airlines re-sent "Flight Delay Information" for one
    reservation 3x in 5 hours; IndiGo re-sent a byte-identical "Revised Itinerary"
    5x across two days. De-duping on message_id alone re-alerts every time.

    The key is <sender-domain>:<PNR>:<category>:<facts-fingerprint>, so:
      * an IDENTICAL re-send collapses to one alert — permanently, not just for
        a day (the earlier day-based key re-alerted every calendar day, and also
        broke on airlines that backdate the Date header — IndiGo's re-send that
        ARRIVED on 03 Aug was stamped 02 Aug and alerted a second time);
      * a genuinely NEW revision (different flight/route/date/time) still alerts,
        even minutes later on the same day — which the day-based key wrongly
        suppressed;
      * a different booking, or an escalation (cancellation after a delay), still
        alerts.

    RETURNS A HASH, never the raw reference: this key is persisted to
    disruption_ids.json in a PUBLIC repo, so it must not leak a PNR (§11 — the
    other logs deliberately store only opaque ids)."""
    text = f"{subject}  {preview}"
    code = ""
    for m in _DISRUPTION_PNR_RE.finditer(text):
        c = m.group(1).upper()
        if c not in _DISRUPTION_STOPWORDS:
            code = c
            break
    if not code:
        return ""
    dom = ""
    md = re.search(r"@([A-Za-z0-9.\-]+)", sender or "")
    if md:
        dom = md.group(1).lower()
    raw = f"{dom}:{code}:{(category or '').lower()}:{disruption_facts(text)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ── Pivot OS sync payload (Producer side of PIVOT_OS_INTEGRATION.md) ─────────
# Build the JSON event that main.notify_pivot_os() POSTs to Pivot OS's
# /api/itinerary-sync when an itinerary is produced. Pure (no I/O) so the exact
# shape is unit-tested. Contract v1.0 agreed with the Pivot OS session:
#   * departure/arrival DATES converted to ISO YYYY-MM-DD (their one ask; times &
#     flight_no stay as-is — display-only on their side);
#   * idempotency_key = "<pnr>:<status>:<source_ref>" (they upsert on it);
#   * reference.match_key = "<pnr>:<portal>" (their duplicate lookup is composite);
#   * financials ALWAYS null (this system has no fare data — the user fills it in).
def _iso_date(s):
    """'19 Jul 2026' -> '2026-07-19'; blank / unparseable -> None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d %b %Y").strftime("%Y-%m-%d")
    except Exception:
        return None


def pivot_os_payload(booking, pdf_url="", event="itinerary.created", source_ref=""):
    pnr = (booking.get("pnr") or "").strip()
    portal = (booking.get("portal") or "").strip()
    status = (booking.get("doc_status") or "confirmed").strip().lower()
    crs = (booking.get("crs_ref") or "").strip()
    first_iata = last_iata = ""
    first_dep = None
    segments = []
    for seg in booking.get("segments", []):
        flights = []
        for f in seg.get("flights", []):
            iso = _iso_date(f.get("dep_date"))
            if first_dep is None and iso:
                first_dep = iso
            if not first_iata and f.get("dep_iata"):
                first_iata = f.get("dep_iata")
            if f.get("arr_iata"):
                last_iata = f.get("arr_iata")
            flights.append({
                "airline": f.get("airline", ""), "flight_no": f.get("flight_no", ""),
                "cabin": f.get("cabin", ""),
                "dep_iata": f.get("dep_iata", ""), "dep_city": f.get("dep_city", ""),
                "dep_airport": f.get("dep_airport", ""), "terminal": f.get("terminal", ""),
                "dep_date": iso, "dep_time": f.get("dep_time", ""),
                "arr_iata": f.get("arr_iata", ""), "arr_city": f.get("arr_city", ""),
                "arr_airport": f.get("arr_airport", ""), "arr_terminal": f.get("arr_terminal", ""),
                "arr_date": _iso_date(f.get("arr_date")), "arr_time": f.get("arr_time", ""),
                "duration": f.get("duration", ""),
            })
        segments.append({"type": seg.get("type", ""), "flights": flights,
                         "layovers": seg.get("layovers", [])})
    passengers = [{
        "name": p.get("name", ""), "ticket_no": p.get("ticket_no", ""),
        "cabin_bag": p.get("cabin_bag", ""), "checked_bag": p.get("checked_bag", ""),
        "seat": p.get("seat", ""),
    } for p in booking.get("passengers", [])]
    jt = (booking.get("journey_type") or "ONE-WAY").upper()
    journey = "ROUND TRIP" if ("ROUND" in jt or "RETURN" in jt) else "ONE-WAY"
    return {
        "schema_version": "1.0",
        "event": event,
        "idempotency_key": f"{pnr}:{status}:{source_ref}",
        "source": "itinerary-automation",
        "reference": {
            "pnr": pnr,
            "booking_ref": (booking.get("booking_ref") or "").strip() or None,
            "crs_ref": crs if (crs and crs.upper() != pnr.upper()) else None,
            "portal": portal,
            "source_ref": source_ref,
            "match_key": f"{pnr}:{portal}",
        },
        "status": status,
        "journey_type": journey,
        "booked_on": booking.get("booked_on", ""),
        "passengers": passengers,
        "segments": segments,
        "route_summary": f"{first_iata} → {last_iata}" if (first_iata and last_iata) else "",
        "first_dep_date": first_dep,
        "india_arrival": india_arrival(booking),
        "pdf_url": pdf_url or None,
        "financials": None,
    }


# ── registry ───────────────────────────────────────────────────────────────
PORTALS = [
    {"name": "Alhind",        "from": "alhind@alhindsanchar.com",   "subject": "Air Ticket",                                      "source": "body",      "fn": extract_alhind},
    {"name": "Akbar Travels", "from": "sanoreply@akbartravels.com", "subject": "Booking Success",                                 "source": "drive_pdf", "fn": extract_akbar},
    {"name": "Akbar Travels", "from": "sanoreply@akbartravels.com", "subject": "Ticket Copy",                                    "source": "drive_pdf", "fn": extract_akbar},
    {"name": "aJet",          "from": "onlineticket@mail.ajet.com", "subject": "Ticket information",                              "source": "body",      "fn": extract_ajet},
    {"name": "Pegasus",       "from": "pegasus@flypgs.com",         "subject": "Your booking is confirmed! View your ticket now", "source": "body",      "fn": extract_pegasus},
    {"name": "Turkish Airlines", "from": "onlineticket@mail.turkishairlines.com", "subject": "Turkish Airlines - Ticket Details", "source": "drive_pdf", "fn": extract_turkish_airlines},
]
