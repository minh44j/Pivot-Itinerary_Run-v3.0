# Pivot Travel Management — Itinerary Automation (CLAUDE.md)

> Read this first. It is the at-a-glance memory of what this project is, how it works,
> and what has been polished so far. Repo: `minh44j/Pivot-Itinerary_Run-v3.0`
> (all runtime files live at the **repo root** on `main`).

---

## 1. What this project does

Turns airline ticket-confirmation emails (arriving at **cs@pivottmc.com**) into one
**print-ready A4 PDF booking confirmation** per booking, styled to the Pivot luxury brand.

Two ways it runs:
- **Cloud (hands-off):** `main.py` runs on GitHub Actions (triggered by cron-job.org every few
  minutes), scans the inbox, extracts, renders, and emails the finished PDF from info@ → cs@.
- **Assistant (`\run` / `\process`):** a person triggers it. `\run` = scan inbox + process new
  qualifying emails. `\process` = process an attached/uploaded PDF only. Nothing runs without an
  explicit trigger.

## 2. Company facts (canonical — renamed 2026-07-15)

- **Pivot Travel Management** *(formerly "Pivot Travel & Tourism" — do NOT use the old name)*
- CR No. **7043148696** · VAT No. **311788697700003** · Suite 20, 2nd Floor, Mobco Building, 2762 Ibn Al Anbari Street,
  Al Amal District, Riyadh, Kingdom of Saudi Arabia
- **Primary domain is `pivottmc.com`** (Workspace primary changed 2026-10-11; every user
  renamed). **`pivot-travels.com` remains an ALIAS** — mail to the old addresses still
  delivers, so documents already in clients' hands keep working. Every client-facing
  string in this repo now prints the NEW domain.
- **info@pivottmc.com** (canonical public contact) · www.pivottmc.com ·
  monitored inbox: cs@pivottmc.com
- **The itinerary HEADER carries `cs@pivottmc.com` + hotline `+966 11 220 0296`**
  (`HEADER_EMAIL` / `COMPANY_HOTLINE`, owner's explicit call 2026-09-09, asked and confirmed): a
  client with a booking question is meant to reach the ticketing desk that watches that inbox. This
  is a deliberate exception to the line below, which still governs the T&C page and the guide.
- **info@ is what every issued PDF shows** (`COMPANY_EMAIL` in `generate_itinerary_v3.py`,
  mirrored in `air_suvidha/generate_air_suvidha_guide.py`). cs@ is the automation's own
  inbox and must NOT appear on a document a client reads.
- (Sister company Pivot Shipping: CR 7034458500, sales@pivotscl.com — not part of this repo.)

## 3. Core files

| File | Role |
|---|---|
| `generate_itinerary_v3.py` | **Design engine.** Builds the HTML and renders the A4 PDF via Playwright/Chromium. Contains the whole locked visual design + pagination. |
| `extractors.py` | **Portal parsers.** One `extract_*()` per portal + `qc_check()` + `PORTALS` registry. |
| `main.py` | Cloud runner (Gmail scan → extract → render → email). Public repo, so it deliberately strips PNRs/IDs from its Action-log summary. |
| `assets/brand/` | **Brand logo since 2026-12-29:** `pivot_logo_lockup.webp` (owner's master: silver feather + Pivot / Travel / Management, gold `#8A6A3A`), `feather_200.png` (PDFs) and `feather_email.png` (e-mails), both cut from it. The words are live Inter text. The old feather-on-dark-tile files (`logo.png`, `assets/logo_256.png`, `logo_email.png`) are fallbacks only. |
| `PROJECT_INSTRUCTIONS.md`, `AGENTS.md` | Longer-form spec (kept in sync with this file). |

## 4. Portals (source of truth per portal)

| Portal | Sender | Subject contains | Extract from |
|---|---|---|---|
| **Alhind** | alhind@alhindsanchar.com | `Air Ticket` | Email **body** (HTML table cells) |
| **Akbar Travels** | sanoreply@akbartravels.com | `Booking Success` **or** `Ticket Copy` | **PDF attachment** (pdfplumber) — body unreliable |
| **aJet** | onlineticket@mail.ajet.com | `Ticket information` | Email **body** |
| **Pegasus** | pegasus@flypgs.com | `Your booking is confirmed! View your ticket now` | Email **body** |
| **Turkish Airlines** | onlineticket@mail.turkishairlines.com | `Turkish Airlines - Ticket Details` | **PDF attachment** (`TicketDetails.pdf`, pdfplumber) — body is a scrambled summary only |

Process only when sender AND subject both match. Ignore everything else. Turkish Airlines sends
several OTHER subjects from the same address (Gate Change Information, Flight Delay Information,
Seat Selection Details) — none of those are booking confirmations; only the exact subject above is.

## 5. The design (LOCKED — Apple-guidelines redesign, approved 2026-10-30)

Light page, **Inter only** (variable, optical sizing; inlined from `assets/fonts/` so a render needs
no network — Cormorant Garamond is retired). Ink `#1d1d1f`, secondary `#5b6470` (6.0:1 on white),
hairline `#e3e3e8`, grouped surface `#f5f5f7`. Gold `#c9a84c` is an **ornament** (rules, the plane
line, the logo ring); gold **text** is `#85660f` (5.4:1). Every text style passes WCAG AA; nothing on
the page is smaller than 10px except the footer (8.5px). Chosen by the owner from rendered candidates
(three layouts and a refresh were drawn through the real engine first); applied the same day.

- **Masthead (2026-12-29, owner's "B stacked"):** the **silver feather** on the white page (no tile) beside the stacked wordmark
  `Pivot` (700, ink) / `Travel` / `Management` (400, gold `#8A6A3A`, 17px, line-height 1.02); feather 60px tall. The SAME lockup is on
  the promo page, the Air Suvidha guide and the three e-mails. Missing feather file -> the old dark tile + one-line wordmark. Right-aligned stack: the document label (`_DOC_STATE`, tinted
  by `ink`), `Issued <date> · <HH:MM> AST[ · Revision N]`, and `COMPANY_HOTLINE · HEADER_EMAIL` on its
  own line. **There is no dark header band and no dark footer band** — the "black trim" went at the
  owner's request.
- **Hero:** `PNR reference` (or `PNR references`) with the reference set large (54px; 46/38px for long
  or split values). Below it the facts row — `Agency ref. / CRS ref. / Booked on / Journey` — each cell
  an equal share of the width, hairline-divided. `Booked on` is the one cell that can be empty, so it
  goes through `_na()` (§8 2026-10-25).
- **Travellers:** an inset grouped list, one row per passenger: name left, `Ticket no.` right.
- **Journeys:** a heading per segment (`Outbound` / `Inbound` / `Flight`, route, weekday date), then one
  **boarding-pass card per flight**: carrier line (`SV 774  Operated by Saudi Airline` · `Economy · 4h 45m`),
  codes + times + dates + cities + airport/terminal, a **perforation with side notches** (the signature),
  and a per-passenger table `Passenger | Cabin | Checked | Seat`. **The seat is the boldest figure.**
  **The airline's logo sits in the CENTRE of the card, above the plane line** (each logo sized from its OWN shape so they look the same size: area ~2300px², max 100px wide / 32px high — owner asked for "visibly same size", 2026-12-01);
  an airline with no file in `assets/airlines/` shows its bold 2-letter code instead — never a wrong logo.
  A column is omitted entirely when no passenger on that leg has a value. Layovers are a grey pill
  between cards.
- **Split-carrier bookings:** the header shows the references joined (`B9PS6D / 8XMVR7`) under
  `PNR references`, and **each flight card carries its own `PNR <ref>` chip** (it used to sit on the
  segment banner, which mis-labelled a mixed-carrier segment with only its first carrier's reference —
  seen on 72CH2K, TK legs `UR8ANH` + SV leg `72CH2K`). Chips are suppressed on single-reference bookings.
- **Terms & conditions:** the eight clauses at 10px in two columns, always on a fresh last page, always
  issued by "Pivot Travel Management".
- **Footer:** Chromium footer template on every page — `PIVOT AUTOMATED ITINERARY | <PNR> | WWW.PIVOTTMC.COM`
  and `Page n of N`. **CR and VAT are no longer printed** (owner's call, 2026-10-30); `COMPANY_CR` /
  `COMPANY_VAT` stay defined, unrendered, so restoring them is one line in `_footer_template`.
- **Pagination:** browser-driven, single pass. Cards never split, a segment heading stays with its
  first card, layover pills stay with the card before them, T&C starts a new page. (The old two-pass
  Layout A/B measuring is gone; `build_html(..., layout=)` still accepts the argument and ignores it.)
- **NO `box-shadow` anywhere** (still true; §8 2026-07-30 explains why Apple's PDF viewer paints shadows
  as grey slabs). The perforation notches are bordered half-circles, not shadows.
- **Retired with the old design:** the dark header + reference rail, the dark footer and its second CR/VAT
  line, the black segment pills, the gold-outlined plane badge, the `OPERATED BY / CABIN CLASS / DURATION`
  chips (the same airline name was printed twice — now one line), the Cormorant serif.
  `COMPANY_ADDRESS` and `BRAND_STRAPLINE` remain defined and unrendered, as before.
- **Mirrored the same day:** the three alert/digest emails in `main.py` (confirmation digest, manual-review
  digest, disruption alert) — light white masthead with the logo on a dark tile, one sans stack
  (`-apple-system` → SF on Apple Mail/iOS, Inter elsewhere), light footer, gold text darkened to `#85660f`;
  and the Air Suvidha guide (`air_suvidha/generate_air_suvidha_guide.py`, regenerated PDF committed).
  The guide now renders with **Chromium** like the itinerary — WeasyPrint garbled every bold (700) heading
  with the variable Inter — and inlines the same `assets/fonts`. It is still ONE page and still appended
  after the itinerary by `main._append_air_suvidha`. **Regenerate `air_suvidha_guide.pdf` whenever that
  generator changes** (§8 2026-10-11).

**⚠️ Design is locked.** Before changing any layout/CSS, ask the user twice for explicit
confirmation, then apply the SAME change everywhere the generator lives.

## 6. Data model (one dict per booking → `build_pdf`)

```
pnr, booking_ref, crs_ref (shown only if != pnr), booked_on, journey_type (ONE-WAY | ROUND TRIP),
passengers[]: { name, ticket_no }                      # identity only (card shows just these)
segments[]:  { type: Outbound|Inbound, flights[]: { dep_iata, arr_iata, dep_city, arr_city,
               dep_airport, arr_airport, terminal (dep), arr_terminal, dep_date, dep_time,
               arr_date, arr_time, flight_no, airline, cabin, duration,
               pax[]: { name, cabin_bag, checked_bag, seat }   # PER-LEG (2026-07-30)
             }, layovers[]: {airport,duration} }
```
Split-carrier bookings (two airlines, one agency ref) additionally carry
`pnrs[]` (ordered, de-duplicated) and a per-flight `pnr`; `generate_itinerary_v3.booking_refs()`
is the single reader. Single-reference bookings get a one-item list and render unchanged.

Generator normalises: journey type → ONE-WAY/ROUND TRIP only; names → Title Case; baggage →
weight-only ("7kg", "7kg + 3kg", "1Pcs") — **plus the piece count when the source states more
than one piece for a single weight** ("2 × 23kg", approved 2026-08-19; weight alone understated a
2-piece allowance); missing values → **N/A**; next-day arrival → `HH:MM (+1)`.

## 7. Accuracy rules (non-negotiable)

Never fabricate — missing value = `Not specified`/N/A. Verbatim for PNR, ticket no., flight no.,
names (re-read after writing). Times stay local (no timezone conversion). One booking = one PDF.
If a document is ambiguous / not a confirmation / missing PNR or passenger name → **flag for manual
review, do not produce a PDF**. `qc_check()` gates this (missing PNR / passengers / segments /
flight-no / airport / time; non-Confirmed status).

**Hand-built itineraries (owner's standing instruction, 2026-12-01, "strict"):** whenever the owner asks for an
itinerary from a screenshot / passports / typed details, **check the source FIRST and report what is missing, ambiguous or
unusual BEFORE building** — never silently fill or assume. Typical checks: PNR, names (from passports: surname last as
printed on the MRZ), ticket numbers (format/length, which passenger each belongs to), seats per passenger, baggage
(weights stated?), booked-on date, cabin, confirmed vs hold (a fare-search screenshot is not a ticket), flight facts
cross-checked (weekday vs date, duration vs local times). Build only once the gaps are answered or the owner has said to
proceed with stated assumptions.

## 8. What has been polished (recent history)

- **2027-01-01 — Akbar "Passenger name missing" when a MEAL was bought (weekly check):**
  Two old flags (flydubai, IndiGo; both trips long past, one re-issued at the time from a later "Ticket Copy") shared a live cause: Akbar
  prints the meal in an `ADDITIONAL ADD-ONS` column beside the name, so the line reads `Mr. <name> Standard meal` or `Mr. <name> - 0.00` and
  the name pattern (ticket number or end of line) never ends. New `akbar_names_from_words()` reads the Name column by X-POSITION, like the
  terminals and airport codes; `ctx["names"]` is passed by `main.py`, `tools/manual_issue.py`, `tools/sweep_overnight.py`. It answers only
  when the add-on column exists; a name wrapped onto a second line, or a table running off the page, returns nothing and the ticket still flags.
  **Replay old vs new: zero fields changed on the 12 pinned real tickets and on the week's 6 Akbar PDFs** (one pinned Fly Jinnah ticket has
  this column too, and gives the same names). Two scrubbed fixtures, `tests/test_akbar_meal_column.py`; 509 tests pass.
  Not a bug: a third old flag's first ticket PDF has an EMPTY Traveler table; refusing it was right.

- **2027-01-01 — Pivot OS link RETIRED (owner: "no more required, take it off"):**
  Removed the webhook sender, the one-off backfill, `extractors.pivot_os_payload`, the `pivot_os_sync` tally in the run summary,
  the "Pivot OS wire test" and "Pivot OS backfill" workflows, `tools/pivot_os_selftest.py`, the three `PIVOT_OS_*.md` documents
  and the `PIVOT_OS_*` variables in `poll.yml`. Itineraries, e-mails and Drive uploads are unchanged. **Nothing is sent to Pivot OS
  any more; do not report a missing sync as an error.** Older entries below that mention Pivot OS are history. The GitHub secrets
  `PIVOT_OS_SYNC_URL` / `PIVOT_OS_SYNC_SECRET` are now unused (owner may delete them).

- **2026-12-29 — new brand logo everywhere: silver feather + stacked "Pivot / Travel / Management" (owner chose B from rendered samples, confirmed twice):**
  The owner supplied the lockup (transparent WebP). Two headers were drawn through the real generator — A one line, B stacked — and the owner
  chose B, then confirmed "apply B everywhere". The dark tile is retired: the feather (cut from the master, `assets/brand/feather_200.png`)
  sits on white beside the live-text wordmark, gold taken from the logo itself (`#8A6A3A`, ~5:1 on white, passes AA). Applied to the
  itinerary (`_feather_b64`, `.feather`, `.wordmark .tm`), the promo page (`promo_html(..., feather_b64=)`), the Air Suvidha guide
  (`FEATHER_B64`; PDF regenerated: 1 page, 304 -> 288 KB) and the e-mail header (`email_templates._logo`/`_shell`; `main._email_logo_bytes`
  prefers `assets/brand/feather_email.png`). Every place falls back to the old tile when the feather file is missing. **Page counts: identical
  on all 12 real Akbar bookings** (the taller header was the one risk; checked before asking). The new 16/17px wordmark weights were added to
  `STATIC_FONT_PAIRS` (52 instances) so they embed compactly: itineraries are now 123-169 KB. 487 tests pass.

- **2026-12-27 — Pegasus: the LAYOVER was printed as the flight time, and a Flynas codeshare as "Operated by Pegasus" (weekly check):**
  Nothing had flagged; found by reading the week's delivered itineraries against the real tickets. (1) Pegasus drops the minutes on a
  whole-hour flight (`PC100 4h`); the duration search wanted "Xh Ym", so it ran on to the next line, `Connection Time: 6h 20m`, and a
  4-hour flight was shown as `6h 20m`. New `_pegasus_duration` removes the connection line first and reads an hour-only value as
  `4h 00m`; nothing stated stays N/A, never the layover. (2) A codeshare line (`PC100 / XY200 3h 50m Operated by Flynas`) now names the
  stated operator instead of a fixed "Pegasus" (the logo still follows the flight code). **Replay old vs new on 18 real Pegasus tickets:
  zero fields changed on the 10 that were right; 8 changed, only in those two fields** (a whole-hour flight on 7, the operator on 2);
  the 12 pinned Akbar tickets are identical. Fixture `pegasus_whole_hour_connection.html`, `tests/test_pegasus_duration.py`; 481 tests pass.
  **Not changed, owner to decide:** newer Pegasus e-mails DO state terminals (`T5`, `Main Terminal`), which are not read; and seats print as
  `19F / 13F` on both legs instead of one per leg.

- **2026-12-27 — PDFs ~58% lighter (≈360 KB → ≈150 KB): Chromium cannot embed a VARIABLE font:**
  Owner asked to cut the ~360 KB itinerary. Measured on a real PDF (VYS3KC): **Chromium's PDF writer draws every glyph of a
  variable font as a vector path (Type 3)** — 412 glyph drawings in 37 font copies, ~176 KB plus ~100 KB of object overhead, i.e.
  ~3/4 of the file; the logo (39 KB), an airline logo (15 KB) and the rest were small. Fix: **44 static Inter instances**
  (`assets/fonts/static/`, 1.4 MB in the repo, cut from the SAME masters by `tools/build_static_fonts.py`) at the exact
  (weight, optical size) pairs the pages use (`STATIC_FONT_PAIRS`; opsz = font-size clamped 14..32, exactly what
  `font-optical-sizing:auto` does). In `_render_pdf` only, `_use_static_fonts()` adds the faces and a script points each Inter
  element at its instance, keeping the variable face behind it — **`build_html()` is unchanged**, so nothing else moves. Any
  failure, or missing files, renders exactly as before (verified: 412 KB with the folder removed). Pixel comparison against the
  old render on 3 real bookings: same page counts, same line breaks and positions; only anti-aliasing at letter edges differs
  (Type 3 paths vs hinted TrueType). Results: 362 → 152 KB, 385 → 170 KB, 412 → 181 KB. ~8 KB of footer/page-number glyphs
  stay Type 3. Not done (owner's call): the 256 px logo could drop to 128 px (~30 KB more). 484 tests pass.

- **2026-12-21 — 8B3BKC (Qatar Airways PKX→DOH→RUH): no name for Beijing Daxing, "beijing" in lower case, and a BLANK carrier:**
  The e-mail's coverage check flagged PKX; the real ticket showed two more faults. (1) `AIRPORT_NAMES` gains PKX and 24 more
  Chinese airports + Macau (378). (2) Akbar printed the city `beijing`; `_nice_city` title-cases a city written all in lower case.
  (3) The cell wrapped as `Operated by:Qatar Airport , …` / `Airways Qatar,`: the airport cut left `Qatar`, the country strip removed
  it, and the first card had NO carrier. When `_akbar_airline` ends empty, it now takes the fare block's carrier line for that flight.
  Replay of all 12 real Akbar PDFs: identical on 11; only this one changed. Fixture `real_akbar/qatar_lowercase_city_blank_carrier.json`.

- **2026-12-07 (evening) — H6SI3J (Air India Express HYD→IXE→JED): Mangaluru had no name, the carrier read "Air" / "Air India":**
  The e-mail's coverage check flagged IXE. `AIRPORT_NAMES` gains IXE and 37 more Indian airports with scheduled service (185 now;
  names only). **Kannur (CNN) was missing from `INDIA_IATA`**, so a Gulf→Kannur ticket got no Air Suvidha guide — added.
  Carrier: Akbar wrapped the cell as `Operated by:Air India Airport , …` / `Express India,`; the airport cut left `Air India` and the
  country strip `Air`. `_akbar_airline` now takes the fare block's carrier when the parsed value is its word-for-word START
  (`Air` / `Air India` -> `Air India Express`). **Later the same evening (owner's request):** the remaining 30 Indian codes were named too, so every code in
  `INDIA_IATA` now has a name (`AIRPORT_NAMES` 215; a test enforces it). Then all 22 Pakistani airports (15 new: Quetta, Sukkur, Gwadar,
  Rahim Yar Khan, D.G. Khan, Turbat, Bahawalpur, Gilgit, Skardu, Chitral, D.I. Khan, Panjgur, Moenjodaro, Nawabshah, Hyderabad; 230). Then Bangladesh (8 new: Chattogram, Sylhet, Cox's Bazar, Jessore,
  Rajshahi, Saidpur, Barisal, Ishwardi) and Sri Lanka (6 new: Mattala, Jaffna, Ratmalana, Trincomalee, Batticaloa, Koggala); 244. **Then (owner: "enhance Turkey, Saudi Arabia, all GCC, Pakistan, India, Bangladesh,
  Philippines")** 109 more: every Turkish (38), Saudi (10), UAE/Oman (6) and Philippine (32) airport with scheduled service, plus 23 Indian
  airports outside the old India list (Navi Mumbai NMI, Noida DXN, Ayodhya AYJ, Rajkot's new HSR, …) — added to `INDIA_IATA` too, with
  Gorakhpur (GOP), so an international arrival there gets the Air Suvidha guide; 353 airports. Pakistan and Bangladesh were already complete.
  Old-vs-new render of all 11 real Akbar tickets: identical. Turkish names are written without Turkish letters, matching the existing entries. The ticket number is genuinely absent (that ticket's Traveler table has no
  "Ticket No." column) — `Not specified` is correct. Replay of all 11 real Akbar PDFs: identical on 10; only this one changed (both
  carriers). Fixture `real_akbar/air_india_express_split_carrier_cell.json`; 462 tests pass.

- **2026-12-07 (later still) — the confirmation e-mail's flight cards came out SQUARE in the owner's mail app (owner asked for rounded):**
  The cards already carried `border-radius:12px`, but readers like Outlook default tables to `border-collapse:collapse`, which drops
  the radius on any box that also has a border (the borderless grey traveller box stayed round, which gave it away). Every bordered,
  rounded box in `email_templates.py` (flight cards, status bar, alert cards, the shell) now sets `border-collapse:separate;border-spacing:0`.
  Rendered with tables forced to collapse, before vs after: square -> rounded. E-mail only; the PDF is unchanged. 460 tests pass.

- **2026-12-07 (later) — cabin column never shows a checked-bag weight; "Terminal N/A" no longer printed (same booking, 9KQXYR):**
  Owner's rule: a cabin bag is 7/8/9/10kg — 23kg is checked. Akbar printed Saudia's carry-on as
  `Adult 7KG PC | 1PC IS UP TO 23KG` (the checked rule bled into the cabin cell), so the card read `Cabin 7kg + 23kg`.
  `generate_itinerary_v3._norm_cabin` drops weights above `CABIN_MAX_KG` from the CABIN column only (nothing left -> N/A, then
  the standing `1Pcs` fallback); the Checked column is untouched. **The limit is 15kg, not 10:** a real Saudia Business ticket
  (AS261379552) states a genuine 12kg cabin bag, and every checked weight (20/23/25/30/32kg) is still above 15. Also: a terminal
  stated as `N/A` / `-` / `None` / `TBA` is treated as empty (`_real_terminal`) before the terminal backfill, so the card never
  prints "Terminal N/A". Rendered HTML of all 10 real Akbar tickets, old vs new: identical on 9; only 9KQXYR changed, in exactly
  those two places. 459 tests pass.

- **2026-12-07 — Akbar ticket number with LETTERS in it printed as N/A (Saudia RUH→MNL, AS261997991):**
  The owner spotted `Ticket no. N/A` on a delivered itinerary; the real PDF's "Ticket No." column held a 10-character
  letters-and-digits value (shape `A2EA6797E5`), not the usual all-digit e-ticket, and every ticket pattern only knew digits
  (`EXKT …`, `065-…`, a bare 10+ digit run). No QC flag fired because a missing ticket number is reported, not blocking.
  New `_akbar_alnum_tickets()` is a LAST resort (only when no digit ticket exists anywhere): only inside a Traveler block that
  has a "Ticket No." header, only as the last token of its line (alone, or after the passenger's name), mixed letters AND digits,
  8-14 characters, never one of the booking's own references; kept verbatim. The name pattern also stops before such a token
  when it shares the name's line. **Replay old vs new on all 10 real Akbar PDFs: 0 fields changed on the 9 that already worked**
  (with and without word boxes); only this ticket changed, and only its ticket number. Fixture
  `real_akbar/saudia_alnum_ticket_no.json` (the real value replaced by a fake of the same shape) + 5 tests; 457 pass.
  Note: this shape is not a standard 13-digit IATA e-ticket — it is printed exactly as Akbar states it.

- **2026-12-02 (later) — Akbar flag on a 6-flight Gulf Air / American ticket (AS261969749, DFW-FRA-BAH-RUH, RUH-BAH-JFK-DFW): airports now read by COLUMN POSITION, plus a regression net:**
  The manual-review alert said "a flight number, airport or time could not be read". Diagnosed per §9 on the real PDF; run through the code as it was
  BEFORE any of the day's changes and as it was just before this fix — identical failure, so it was a layout the parser had never met, not a
  regression. Three causes. (1) **US cities are written "New York, NY" / "Dallas, TX"**: the city->IATA map is keyed on the text before `[IATA]`
  and the comma broke it, so the route header found nothing. Worse, `_split_cities` then kept scanning BACKWARDS through the previous flight's table
  and matched a body line starting "Bahrain International Airport", silently printing **BAH as the departure of a JFK flight** (only the empty arrival
  tripped QC). Now the scan stops at the previous table's "Layover Time" line. (2) The 2nd/3rd flight of a direction has a bare "<from> <to>" header with
  no ONWARD/RETURN word, so `_iata_from_codes` (added earlier today) never ran for it; it now reads that header too. (3) **New: `akbar_codes_from_words()`** —
  the `[IATA]` tokens are attributed by X-position (left of the midpoint between the "From"/"To" column headers = departure, right = arrival), exactly like
  terminals; `ctx["codes"]` is passed by `main.py`, `tools/manual_issue.py`, `tools/sweep_overnight.py`. It overrides the header lookup only when both
  sides are unambiguous AND differ, and only when there is exactly one From/To table per "Airline Ref :" segment; no word boxes (every `.txt` fixture, the Drive
  fallback) -> no change at all. Carrier names: `AMERICAN USA` -> `American Airlines` and `Gulf Air Germany` -> `Gulf Air` — a country glued onto the carrier
  is stripped only where a bleed lands (before a comma that ends the line, or before a ", <weekday>, <date>" cell) and never when it would leave only "Air"
  (so Air France / Air China / Air Canada keep their country); a suffix "AIRLINES" two lines down is re-joined; all-caps names are title-cased; the fare
  block's own spelling is used when the carrier sits alone on its line. "TX" is no longer shown as a city. **Replay of all 9 real tickets, old vs new: 0 fields
  changed on the 8 that already worked**; only the failing one changed (and is now a correct Round Trip). The flight CODE decides the logo, so American-operated
  GF 6670 / GF 4112 show Gulf Air's logo under "Operated by American Airlines". 41 more airports added to `AIRPORT_NAMES` (147): DFW and JFK printed only
  "Terminal n", the Manila problem again — now the major US, Canadian, Australian and European airports. **New safeguard:** the confirmation e-mail's "Worth a look"
  box now lists any airline without a logo and any airport without a name (`email_templates.coverage_gaps`), so a gap is seen BEFORE the PDF is forwarded.
  `tests/test_akbar_real_layouts.py` + `tests/fixtures/real_akbar/` (532 KB); 450 tests pass.

- **2026-12-02 — PDFs are ~4x lighter (logo embedded at 256px, not 1750px):**
  Owner asked what an itinerary weighs. Measured on real PDFs: **~1.5 MB each** (7CTIDZ 1.49 MB), and of that the brand logo alone was
  **1.1 MB** — `logo.png` is 1750x1750 but is drawn at ~25px in a 42px tile, and Chromium embeds the whole image. Everything else (text,
  fonts, the airline logos, Terms) is ~0.4 MB. The Air Suvidha guide was 1.4 MB for the same reason (an India-bound itinerary was ~2.9 MB).
  Now `assets/logo_256.png` (37 KB, LANCZOS copy of the master) is embedded by the itinerary, the promo page and the guide
  (`_logo_b64` prefers it, falls back to `logo.png`); **`logo.png` is untouched as the master**. Rendered header compared at 300 dpi: no
  visible difference. Results: itinerary **402 KB** (was 1,503 KB), with the promo page **930 KB** (the promo background image is now the
  largest piece), Air Suvidha guide **304 KB** (was 1,438 KB; regenerated, still 1 page, text identical), so an India-bound itinerary is
  ~0.7 MB. The automatic e-mails were already light: `main._email_logo_bytes` prefers `logo_email.png` (120px, 10 KB). `tests/test_logo_size.py`;
  415 tests pass.

- **2026-12-01 — airline logo in the centre of every flight card (owner-approved: asked for logos, chose "C" centre placement from
  rendered candidates, asked for a smaller size, confirmed "build C at three-quarter"):**
  Sample candidates were drawn through the real engine first (tile beside the flight number, wide tile, centre). Centre won: the
  airline sits between the two airport codes above the gold plane line, the carrier line is unchanged. `generate_itinerary_v3`:
  `_carrier_code()` (LL / LD / DL designators; a bare `774` is not a carrier — a test caught that), `_airline_logo_b64()`
  (reads `assets/airlines/<IATA>.png`, cached, inlined as base64 so a render needs no network), `_airline_mark()` (logo, else the bold
  code, else nothing). A flight number that is not recognisable leaves the card byte-for-byte as before. Page counts unchanged on the
  4-leg Turkish round trip (3 pages) and a 2-passenger one-way (2 pages). **Logos are only added after being checked by eye:** the
  free bulk source (`pics.avs.io`, allowed in the cloud environment for this) returned the WRONG airline for `RX` (Riyadh Air ->
  Regent Airways), `9P` (Fly Jinnah -> Air Arabia), `PF` (Air Sial -> the defunct Primera Air) and a defunct one for `IG`. So `RX` is the
  owner's own Riyadh Air file, and `PF` / `9P` were extracted from the logos printed inside our own Akbar ticket PDFs (genuine Air Sial /
  Fly Jinnah bookings found in cs@); `IG` stays absent. 31 logos ship (see `assets/airlines/README.md`); a scan of the cs@ mailbox
  (200 days) found the airlines actually booked and every one of them now has a logo. Any airline without a file still shows its bold code. **Sizing:** a single max-height/max-width box made wide wordmarks look tiny next to round marks (and Riyadh Air small), so `_airline_logo_size()` reads each PNG's shape and sets `height = sqrt(2300 / aspect)` clamped to 14-32px, width-capped at 100px (the card's middle column is 104px) — a wide wordmark ends up width-bound, a compact mark height-bound; Riyadh Air went from 64x22 to 82x28. Owner's per-airline corrections live in `_LOGO_SCALE` (IndiGo x0.8 because it LOOKS bigger than the rest; Gulf Air x1.3 and Oman Air x1.12 because they LOOK smaller — the owner judges by how a logo looks, not its pixel size; a corrected logo may be up to 112px wide). **2026-12-01 later:** booking 7CTIDZ (CMB-BKK-MNL) showed Thai Airways as a bare `TG` — the mailbox scan had not seen it — so a second batch of 36 likely carriers was added after checking each logo against its code (67 logos now; `NA` and `OV` left out, the source shows the wrong airline for them; `AF`, `VN`, `JL` got a small `_LOGO_SCALE` lift). **When a booking shows only a code, add that carrier to `assets/airlines/` after checking the logo.** **Manila fix (same booking, 7CTIDZ):** the arrival card showed only `Terminal 3` because `MNL` was missing from `extractors.AIRPORT_NAMES` (65 airports); Manila plus 40 more Gulf/Asia/Europe/Africa airports were added (106 now, names only — the static table still never carries a terminal, §8 2026-07-27). A bare-terminal line means the airport is missing from that table. `tests/test_airline_logo.py`; 410 tests pass.

- **2026-12-01 — Akbar "flight number, airport or time could not be read" on a UK airport (Riyadh Air RUH↔LHR, AS261958860), plus two wrong facts hiding behind it:**
  Diagnosed per §9 on the real PDF pulled from cs@ by message id. (1) **Airport codes.** For a UK airport Akbar prints the AIRPORT NAME and the
  COUNTRY where other cities carry a city name — header `ONWARD Riyadh LONDON HEATHROW AIRPORT , GB`, cell `GB [LHR]` — so `city2iata` (keyed by the
  text before `[IATA]`) had `gb`, never the header's name; the outbound lost its arrival code and the return, whose header STARTS with the unknown
  name, lost both. On the return the table also lists `RUH` before `LHR`, so reading codes in text order would have SWAPPED them. New
  `_iata_from_codes`: when a segment's table holds exactly two distinct codes and one side of the header is a known city, the other code is the
  other side; anything else changes nothing and still flags. A two-letter "city" (`GB`) is replaced by the first word of the airport phrase
  (`London`). (2) **The airline locator was truncated to 7 characters** (`{5,7}` cap): Riyadh Air prints 13 (`RX1223C7Z6A2W`) and the document
  would have shown `RX1223C` — a wrong reference (§7); also the per-segment `\b` match failed. Caps are now `{5,13}` with a word boundary.
  (3) **Carrier `Riyadh Heathrow Air`** (the From column's airport name bled into `Operated by:`): `_akbar_airline` now prefers the fare block's own
  spelling (`Riyadh Air Adult …`) but only when it starts with the same word and the parsed value has extra words. Zero-PII fixture
  `akbar_uk_airport_13char_ref.txt` + `test_akbar_uk_airport.py`; 377 tests pass. The flagged booking is retried by the next poll once this is on `main`.

- **2026-10-31 (later) — manual itinerary SHEET (type a ticket into a Google Sheet → BUILD NOW → PDF), so a person can
  issue a rare partner ticket without Claude (`manual_sheet.py`, `tools/build_manual_sheet.py`, `manual_form/`):**
  Owner: "our ticketing executive could do that without need of me or Claude" — then, when a Google Form
  needed a script run by hand: "I think you can do it by yourself… make it easy." A Form cannot be created from
  here (no Forms access), but a Google SHEET can, so the entry point is one sheet, built and uploaded through
  the Drive connector (owner `cs@`, the very mailbox the runner impersonates, so it needs no sharing). Design
  constraints, all deliberate: (1) the repo is PUBLIC and `workflow_dispatch` inputs show in run logs, so
  passenger names/tickets are never typed into GitHub — they live in the Workspace sheet and the runner PULLS them,
  as it pulls Gmail; (2) the PDF goes to **the person who typed it** (cell B9, **Pivot domains only** — it holds
  passenger data), cc cs@, never to a client; (3) the same `_finalize` → `qc_check` → revision → `build_pdf` →
  Air-Suvidha path as every portal; (4) §7 holds — `manual_sheet.parse_row` REFUSES an unreadable date (a
  locale-ambiguous `03/04/2026` is refused, not interpreted), a bad time/IATA/ticket/seat, an arrival before
  departure, or a seat for a passenger that does not exist. Names are typed as title / given name(s) / surname
  (settles the surname-first ambiguity). **Layout is one source of truth:** the constants in `manual_sheet.py`
  generate the workbook (`tools/build_manual_sheet.py`) AND drive the runner's reads, so they cannot drift.
  **Flow:** choose BUILD NOW (B28) → the runner CLAIMS it first (clears B28, B29 "Building…") so a crash cannot
  duplicate a PDF → on success e-mails the PDF, wipes the inputs (`CLEAR_RANGES`, keeping B9) and writes DONE; on a
  problem it LEAVES the typing in place, writes the plain-language list into B29, e-mails it too, and the person
  fixes in place and chooses BUILD NOW again. A History tab records each attempt. Sheets returns dates/times as
  numbers with `UNFORMATTED_VALUE`; serial dates and time fractions are decoded. **Rollout safety:** the Sheets
  scope uses its OWN credential, built only when `MANUAL_SHEET_ID` is set (`main._sheets_service`) — adding it
  to `SCOPES` would have failed every poll until Domain-wide delegation approved it; the step is wrapped and the
  log prints counts only. Remaining owner steps: add the DWD scope, add the GitHub secret, share the sheet with the
  executives (`manual_form/README.md`). Tested end to end with fake Sheets/Drive/Gmail clients (good / outside
  e-mail / bad time / no trigger / empty sheet). 335 tests pass.

- **2026-11-30 — manual Form: connections made obvious, and 8 flights (was 6):**
  The Form already handled connections (each flight is entered separately; `_finalize` groups outbound/inbound by the biggest gap and
  computes layovers — verified on the four-flight DMM–IST–OGU round trip: 7h 40m and 2h 35m, as printed on the ticket) but nothing
  said so. Every flight page now says a connection is the next flight, "Add another flight?" explains when to choose Yes, and the
  limit is **8** (`manual_sheet.MAX_FLIGHTS`, the `.gs`, parser). The typed sheet keeps **6** rows (`SHEET_MAX_FLIGHTS`; its layout is
  fixed and the live sheet already exists). **Takes effect only when the owner re-runs the script** (new Form, new link; the old
  responses tab is renamed automatically — see `manual_form/README.md`). 370 tests pass.

- **2026-11-24 (later) — Heroicons now used: the Air Suvidha guide and the promo page swapped from hand-drawn SVGs (owner confirmed):**
  Guide (`air_suvidha/generate_air_suvidha_guide.py`, imports `/icons.py`): passport→`identification`, phone→`phone`,
  flight→`paper-airplane`, health→`heart`, edit→`pencil-square`, download→`arrow-down-tray`, show→`eye`, free→`gift`,
  clock→`clock`, person→`user`; `air_suvidha_guide.pdf` regenerated (still one page; needs `qrcode[pil]` + Playwright to regenerate).
  Promo page: `phone`, `envelope`, `chat-bubble-left-right` (Heroicons has no WhatsApp logo, so a chat bubble marks the WhatsApp
  number), `map-pin`. The itinerary itself has no icons except the plane glyph on the flight card, left as is. 367 tests pass.

- **2026-11-24 — Heroicons embedded as the system icon set (owner's request):**
  Heroicons v2.2.0 (MIT, Tailwind Labs): all 324 outline + 324 solid 24px icons in `assets/icons/heroicons.json` (276 KB), licence
  in `assets/icons/HEROICONS_LICENSE.txt` (MIT requires the notice to travel with them). `icons.py` (pure) gives
  `icons.icon("phone", style="outline"|"solid", size=20, color="currentColor")` -> inline `<svg>`; unknown names raise, so a typo
  fails a test, not a client's PDF. Inline, so a render needs no network. **Nothing existing was swapped yet:** the Air Suvidha
  guide (10 hand-drawn icons) and the promo page (4 contact icons) still use their hand-drawn SVGs, and the itinerary's only
  icon is the plane glyph; replacing them changes the look, so it waits for the owner's explicit OK (§5). 367 tests pass.

- **2026-11-18 (later) — PROMO PAGE before the Terms page, with a personal coupon per itinerary (approved: owner chose the design from
  rendered candidates, confirmed the build twice, 2026-11-18):**
  A full-bleed A4 page "Thanks for choosing Pivot as your travel partner" (photo cards: airport transfers / curated trips / premium
  pilgrimage / visa assistance; **5% OFF\*** coupon; contacts; very small terms line). `promo_page.py` (pure) holds the offer
  constants (`PROMO_PCT=5`, `PROMO_MIN_SAR=1000` "more than", `PROMO_MAX_SAR=200`, 90 days), the terms text and the page HTML;
  `assets/promo/promo_bg.jpg` is the owner-supplied artwork with its text removed (headline, paragraph and contacts are LIVE
  Inter text, headings regular weight). **Coupon code** `HDUR738HE` (4 letters, 3 digits, 2 letters; no I/O/L/0/1) =
  HMAC-SHA256(secret, booking references), so it is stable per booking, re-computable by staff
  (`PROMO_SECRET=… python tools/verify_coupon.py <PNR> [code]`) and unforgeable although the repo is public. **GitHub secret
  `PROMO_SECRET`**: without it NO promo page is printed (an unverifiable code is worse than none) — this is also why manual
  builds made outside CI have none. **Never on revised drafts** (`doc_status` ≠ confirmed). **Mechanics:** the main render holds an
  invisible one-page *slot* before the Terms so "Page n of N" counts and numbers it correctly; the promo is rendered as its own
  PDF (margin 0, no footer) and `pypdf` replaces the slot page. Any failure (slot not found, pypdf/render error) falls back to the
  plain itinerary — **a promo can never stop a booking being issued**. The confirmation e-mail's "Worth a look" lists the code.
  Page order: itinerary, promo, Terms, then the Air Suvidha guide when applicable. 361 tests pass; verified end to end (3 pages,
  numbering 1/3 and 3/3; no secret → 2 pages; revised draft → 2 pages; forced splice failure → plain 2-page itinerary).
  Owner's open choices: a 5% cap of SAR 200 only bites at SAR 4,000; the claim route is "call or write" (no booking link).

- **2026-11-18 — PDF file name is now `<PNR> - <Passenger Name>.pdf` (was `<PNR>.pdf`):**
  Owner's request, so a PDF is recognisable in an inbox or Drive. `generate_itinerary_v3.pdf_stem()` builds it: every airline
  reference (`B9PS6D-8XMVR7`) then the FIRST passenger, title dropped, Title Case, file-unsafe characters removed (Turkish
  letters kept); more travellers add ` +N`; a missing name leaves the bare reference, i.e. the old name. The same name is
  used for the e-mail attachment and the Drive upload (both take the file's basename); revised drafts become
  `REVISED-<that name>.pdf`. `main._find_drive_pdf` now uses `name contains <PNR>`, so it finds both the new and the old
  names. Not a layout change. `tests/test_pdf_filename.py`; 350 tests pass.

- **2026-11-17 — Akbar "Passenger name missing" on a dashed ticket number (MNL→JED→RUH, AS261880049):**
  The alert said the name was missing; the real PDF (pulled from the cs@ mailbox by message id, §9) printed
  `Mr. <NAME> 065-2400567808`. Akbar now writes the ticket WITH the airline-code dash. The name pattern ended only at
  a bare 10+ digit run or end of line, so it never terminated; and the ticket pattern would have kept just the last
  10 digits (`2400567808`) — a silently wrong number (§7). Both now accept `\d{3}-\d{10}` and keep it verbatim; bare runs
  are unchanged. Zero-PII fixture `akbar_dashed_ticket.txt` + `test_akbar_dashed_ticket.py`; 344 tests pass.

- **2026-11-11 — Air Suvidha guide tweaked to match the itinerary (approved, mockup shown first):**
  The guide was already in the new design but kept three leftovers. Gold gradient bars on the intro and step cards are
  gone (plain hairline cards, as on the itinerary); section headings lose the gold dot + rule and become plain bold 18px;
  the **Government of India strip** is no longer a grey slab with a gold date — it is a white row between hairlines with
  the date in ink, and the **2px gold line under the masthead** is a hairline; the footer is the itinerary's quiet one
  (`PIVOT AUTOMATED ITINERARY | AIR SUVIDHA 2.0 | WWW.PIVOTTMC.COM`, no logo tile; help line kept). The QR caption is 10px and
  list/step text 11px. Still ONE page, wording/QR/steps unchanged; `air_suvidha_guide.pdf` regenerated (§8 2026-10-11).

- **2026-11-01 — Google FORM added as the main manual entry (executive fills the form → PDF in the inbox):**
  Owner: "executive open the form, fill it, click submit, and the itinerary arrives in the inbox." The sheet
  (§8 2026-10-31 later) stays as a fallback tab. A Form cannot be created from here (no Forms access; Drive refuses
  to create an Apps Script project), so `manual_form/create_manual_form.gs` is pasted into script.google.com once
  and Run as cs@. It points the Form's destination at the EXISTING manual sheet (so no new secret) and renames the
  new tab **Form responses**. `main.process_manual_form` reads that tab each poll (`manual_sheet.form_pending`: rows
  with an answer and an empty **Runner status**), CLAIMS each row (`Building…`), then writes `DONE …` or
  `NOT BUILT — reasons`; the same `parse_row` → QC → PDF → e-mail path; PDF to the form's collected e-mail (Pivot
  domains only), cc cs@. **Ticket numbers are asked as `070-6021922265` on purpose:** a purely numeric answer is
  stored by Sheets as a NUMBER and loses a leading zero (a silently WRONG ticket); the dash keeps it text.
  Missing tab → counts stay zero. Live check showed first the Sheets API had to be enabled in the Cloud project
  (`manual_form_error` now logs HTTP status + Google's reason, no sheet data). 340 tests pass; tested end to end with
  fake Sheets/Gmail (good / already done / outside e-mail / bad time / no responses). The first live submit is the real test.

- **2026-10-31 — the three internal e-mails redesigned around "what do I do next?" (new `email_templates.py`):**
  Owner: "make it more useable and easy to understand", for the alert e-mail and for the e-mail that arrives
  with each itinerary. Before: the confirmation was a monospace data readout, the manual-review digest showed
  a raw reason string and a bare message id, and the disruption alert listed From / Subject / Received / Preview
  / Ref — nothing said which booking was hit, how urgent it was, or where to click.
  **Confirmation** (`Booking Confirmation — <PNR> (<portal>) · RUH→COK · 17 Dec`; the old prefix is kept so any
  mail filter still matches): a green "Itinerary ready" bar with the next step, the PNR large, route + date,
  a **"Worth a look"** box that lists what a person should check before forwarding — Revision N, India arrival
  (Air Suvidha page included), two airline references, a missing Booked-on date or ticket number (reported,
  never filled in) — then travellers + tickets and one card per flight with its **seat per passenger per leg**
  (this also retires `_bags_vary_by_leg`: allowances are now shown per leg). **Manual review**: a headline in
  plain words ("A flight number, airport or time could not be read from the ticket"), the technical detail in
  small type, an **Open the e-mail** button (Gmail deep link) and a three-line fix list. **Disruption alert**:
  "3 flight alerts to deal with — 1 cancellation, 1 schedule change, 1 delay", a 3-step what-to-do box, then a
  card per alert, most urgent first, with a severity pill, the **airline named** (`extractors.sender_label`),
  the booking ref / flight / route / date / times **read from the subject and preview only**
  (`extractors.disruption_summary`, same patterns as the dedup fingerprint; absent when not stated, and labelled
  "confirm in the e-mail"), what the airline wrote, the draft-revised-itinerary note, and an **Open the airline
  e-mail** button. The subject now carries the counts and the booking refs
  (`⚠️ ACTION REQUIRED — 1 cancellation, 1 delay (8JS4ID, UCHMPF)`). Times are listed with `·`, never `→`, because
  the order in an airline's sentence is not reliably old-then-new and an arrow would assert one.
  The templates live in a pure module so the offline suite can import them (`main.py` imports Google at load, so
  it never could be tested); `main.py` now only builds the message, attaches the logo and PDF, and sends.
  `tests/test_email_templates.py` (22 tests). 295 pass. The Gmail deep link uses the API message id and is
  best-effort; the Source ref stays printed beside it.

- **2026-10-30 — itinerary redesigned to Apple's guidelines; Inter only; dark bands gone; CR/VAT off the footer:**
  The owner asked for a redesign "according to the Apple design skill". Three completely different
  layouts (Poster, Timeline, Bento) and a refresh of the old look were rendered through the real data
  before anything was applied; the owner chose the boarding-pass layout (§5) and asked for no CR/VAT.
  **Why it was worth doing — measured, not taste:** on the old render **18 of 37 text styles failed WCAG
  AA** (gold `#c9a84c` on white is 2.29:1 and carried the labels, section titles, flight numbers and
  dates; the airport line was 2.84:1, the airline name 2.85:1, the footer ~3:1), and the smallest text was
  6.5px (4.9pt) — about 3pt once an A4 page is shrunk to a phone, below Apple's 11pt floor. New render:
  0 failures, lowest contrast 5.38:1, smallest body text 10px.
  **Fonts:** SF Pro was requested; it cannot be used (Apple's licence covers Apple-platform apps and
  mock-ups, not documents sent to clients, and the Linux runner does not have it). Inter with optical
  sizing is the open (SIL OFL) equivalent. The variable `latin` + `latin-ext` subsets are committed in
  `assets/fonts/` and **inlined as base64**, so rendering needs no network and cannot fall back to a system
  face (this also retires the 2026-10 sandbox problem where Chromium silently used Liberation). Latin-ext
  carries the Turkish letters in names (verified: `Şükrü Güllü İbrahim Çağlar` renders in Inter).
  **Code:** `generate_itinerary_v3.py` rewritten around the same data-prep (the airport/terminal/name
  backfills and the per-leg pax fallback are carried over verbatim); helpers, constants, `_norm_bag`, the
  T&C wording and `booking_refs` are unchanged. `build_pdf` is single-pass and uses Chromium's footer
  template for `Page n of N`. `_flight_card` keeps its name but takes `(flight, multi=False)`.
  **Tests:** 273 pass. Markup-coupled assertions were moved to the new classes (`hdr-val` → `fact`,
  `pnr-value` → `pnr`, `seg-pnr` → per-flight `chip`) without weakening what they check; the old
  `_pax_card` test became "the Traveller row never shows baggage or seat". `tests/test_new_design.py`
  adds guards: no serif, font inlined and latin-ext present, no dark bands, footer has reference + website
  and **no CR/VAT**, seat column, state colours, gold-text token.
  **Cost, stated plainly:** a round trip still fits one itinerary page plus the terms page; the 3-leg
  UR8ANH / 72CH2K booking still spills its last leg onto a second page, exactly as the old layout did.
  The footer is now a Chromium template, so a PDF is no longer one self-contained HTML render with a
  footer pinned inside it. The three alert emails and the Air Suvidha guide are NOT yet restyled (§5).

- **2026-10-25 — "BOOKED ON" could print as a bare label with nothing under it:**
  Found while hand-building a Saudia DOH→JED document from a portal quote screen. The
  header rail drew **`BOOKED ON` with no value beneath it**, out of alignment with
  `JOURNEY` beside it, because an empty value collapses the cell. Cause:
  `booked_on = data.get("booked_on", "N/A")` — a `.get()` default fires only when the KEY
  IS ABSENT, so a key present-but-empty went through unprotected, unlike every other field,
  which passes through `_na()`. Now `_na(data.get("booked_on", ""))`: missing renders **N/A** (§6).
  **Not only a hand-built-data problem:** `extract_pegasus` sets `booked_on = ""` outright
  and `_finalize` backfills it only when a ctx date is supplied. The cloud runner passes the
  email date, which masked it in production — but **every manual build and every `\process`
  upload would have shipped the empty label to a client**. Both routes were tested before fixing.
  "Booked On" is the ONLY cell that can be reached empty: Agency Ref. and CRS Ref. are appended
  only when they hold a value, and Journey always resolves to ONE-WAY or ROUND TRIP.
  New `tests/test_booked_on_na.py` locks in both shapes (absent key, present-but-empty), the
  real-date case, and the Pegasus production shape; the suite was re-run with the fix REVERTED
  to confirm the tests actually catch it (3 fail). 260 tests pass.


- **2026-10-13 — our OWN cancellation requests to Alhind / Akbar no longer raise alerts:**
  Staff ask the Alhind/Akbar B2B desk to cancel, refund or reissue a ticket; the desk
  replies inside that thread, and the watch raised an ⚠️ ACTION REQUIRED alert for a
  cancellation **we initiated and already knew about**. `-from:<our domains>` cannot
  catch it — the reply comes from THEIR domain, carrying our own wording
  (`RE: ALQ...- CANCELLATION AND REFUND REQUEST`, `REQUEST FOR TICKET CANCELLATION`),
  so `disruption_match` saw "cancel" and fired. Fix: a NEGATIVE rule
  (`_DISRUPTION_EXCLUDE_RE`) checked BEFORE the keywords — **a subject framing the
  matter as a REQUEST is our own ticket thread; an airline NOTIFIES, it does not send
  us requests.** Checked against every real example in the mailbox: the standalone noun
  is in **6/6** of our request threads and **0/4** genuine disruptions — including the
  two that arrive from Alhind's OWN address (`FLIGHT CANCELLATION INFORMATION //<ref>`
  forwarded from Himalaya, and `RE: ALQ...- FLIGHT DISRUPTED`), which both still alert.
  Deliberately matched as a WHOLE WORD (`\brequest\b`): every real subject uses the bare
  noun, while an airline might plausibly write "action requested" — that one still
  alerts, so the rule **fails open** per §7. The Gmail query is unchanged (it stays the
  coarse net; `disruption_match` keeps the final say, so the rule is unit-tested
  offline). 255 tests pass.

- **2026-10-12 — itinerary header redesigned (One Rail): the dead gap in the reference row is gone:**
  Asked and confirmed twice per §5, chosen from three directions drawn and rendered through the REAL
  generator rather than mocked up. The complaint was measurable, not a matter of taste: the
  2026-09-09 reference row left **a dead gap through its middle** — the reference sat left, the four
  cells huddled right as a fixed-width group, and the space between them was a function of the
  reference's length. On a 13-character Riyadh Air locator it was tolerable; on a 6-character PNR it
  was most of the row. It could not be closed while the cells were a group, so each cell now takes an
  equal share of the width and the rail spans the page. Rendered at both lengths and on the longest
  disruption label: **110px in every case, down from 120px**.
  Also at the owner's call: the **registered address is out of the header** and the wordmark grew
  into the space (24px → 30px, logo 34 → 40px), and the **service strip carrying the strapline is
  gone**. The address still prints on the T&C page, so the document does not lose it; both
  `COMPANY_ADDRESS` and `BRAND_STRAPLINE` are kept defined but rendered nowhere.
  The hotline and cs@ had been riding on the strapline row, so they moved into the right-hand stack
  as **their own line**. Appending them to the issue stamp was tried first and produced a single
  `nowrap` line that **overran the page edge, clipping both the state label and the email** — caught
  by rendering the candidate, not by reading it.
  Verified: 247 tests pass (checked by swapping the real file in, not by shadowing it on
  `PYTHONPATH`, which silently kept using the repo copy and proved nothing); three states rendered
  and measured. Confined to the itinerary header — grep confirmed nothing else renders the address,
  the strapline or any `.hdr-*` class, and the emails and guide keep their own simpler headers.


- **2026-10-11 — Workspace primary domain moved to `pivottmc.com`; every client-facing
  string follows, and two latent faults surfaced while doing it:**
  The Workspace primary became `pivottmc.com` and all users were renamed;
  `pivot-travels.com` stays an **alias**, so old addresses still deliver and documents
  already issued keep working — which makes this a safe cutover rather than a flag day.
  Changed: `COMPANY_EMAIL` → info@pivottmc.com (T&C page + Air Suvidha guide),
  `HEADER_EMAIL` → cs@pivottmc.com (header service bar), and the website in all five
  footers.
  (1) **The website was a bare literal repeated in five places** across three files —
  the itinerary footer, the guide footer, and the three alert/digest email footers.
  That is the same shape of drift that let the T&C page keep printing cs@ for months
  (§8 2026-08-02), and a domain change could easily have updated four and left the
  fifth lying to a client. It is now the single `COMPANY_WEBSITE` constant, imported by
  `main.py` and mirrored in the standalone guide generator exactly as `COMPANY_EMAIL` is.
  (2) **`scan_disruptions` excluded only `-from:pivot-travels.com`.** Since staff and the
  runner now send as pivottmc.com, that filter no longer matched our own mail and the
  disruption watch would have begun alerting on Pivot's **own** outbound messages —
  including cancellation requests WE send to portals. Both domains are now excluded.
  (3) **The Air Suvidha generator had been broken since 2026-09-09.** The wordmark
  bolding added that day wrote `.company-name b { font-weight: 700; }` with UNESCAPED
  braces inside the CSS f-string, so `build_html` died with
  `NameError: name 'font' is not defined` — the exact failure recorded in §8 2026-07-30
  (`name 'box' is not defined`). Nobody noticed because the guide is a committed runtime
  asset and had not been regenerated since. Escaped, regenerated and re-committed; the
  guide now prints the new domain. **Regenerating that PDF is a required step whenever
  the guide generator changes** — editing the generator alone ships nothing.
  Verified by extracting text from a freshly rendered itinerary (header, T&C and footer)
  and from the rebuilt guide: new domain present, old domain absent from both. The three
  email bodies were rendered and asserted too, since a non-f-string would have printed the
  brace literally. 247 tests pass.


- **2026-09-30 — "OPERATED BY: Riyadh" (a city as the carrier), and a terminal that crossed
  between two separate tickets:**
  Real Akbar booking AS261599740 (RX 863, RUH→KUL) shipped naming the operator **`Riyadh`**.
  Diagnosed per §9 against the real PDF's pdfplumber text (medic run, message 1a0f2950768a5fa3),
  which wraps the cell as `Operated by:Riyadh , Sat, 10 Oct 26 (08h:00m) Airport , Sun, 11 Oct 26`
  / `Air` — the carrier is **Riyadh Air**, a new RUH-hub airline, split over two lines. The
  2026-08-19 re-join only pulled a continuation back when it STARTED with
  `Airline(s)`/`Airways`/`Aviation`, and this one is the bare word `Air`. Matching `Air` loosely
  would have re-opened the 2026-08-20 defect — the To-column's `Airport , …` bleed begins with the
  same three letters — so **`Air` counts only when it is the ENTIRE continuation line**. Every
  previously-working shape is asserted unchanged (Saudi Airline, Air Sial, Flyadeal, Saudi Arabian
  Airlines, the airport bleed, no-match).
  **Second, found while consolidating two bookings onto one document** (RX12239 Riyadh Air RUH→KUL
  + BMGECWP Spring Airlines KUL→CAN, three days later): `build_html`'s terminal backfill copied
  Spring's stated **KUL Terminal 2** onto Riyadh Air's KUL arrival, where the Akbar ticket states
  no terminal at all — and a full-service carrier into KLIA need not use the low-cost terminal.
  The backfill's premise ("the same IATA is the same physical airport") holds for one ticket but
  **not across separately-ticketed journeys**, so the terminal map is now keyed
  `(reference, IATA)`. Airport NAMES stay global — a name is the same fact on every ticket, which
  is why the static table is allowed at all (§8 2026-08-02). A single-reference booking behaves
  exactly as before. 247 tests pass.

- **2026-09-24 — Turkish Airlines: a mangled city name and a dropped seat:**
  Real one-way KYA→IST→RUH ticket (T67TR3). Two defects on one document.
  (1) **"Ri̇yadh".** Turkish Airlines prints place names with Turkish locale capitals —
  `RİYADH (SAUDİ ARABİA)`, `TÜRKİYE`. Python lowercases U+0130 (İ) to "i" **plus a combining dot**
  (U+0307), so the plain `.title()` produced `Ri̇yadh` — a visibly broken destination on a client
  document. New `_tr_clean` / `_tr_title` fold the two Turkish-only letters (İ, ı) to ASCII and drop
  a stray combining dot; every other character, accents included, is left alone (asserted:
  `München` survives). (2) **The seat never reached the itinerary.** The same PDF carries an
  `Additional services / Seat selection` block listing `<DEP> - <ARR> : <SEAT>` per leg — this
  booking had 19A on the IST→RUH leg. The code's note said Turkish carried no seat data at all,
  which was true of the two files it was written against in July and **false for newer ones**; the
  client had paid for a seat that was silently dropped. Seats are now parsed per leg and attached by
  route, with a lone `-` correctly meaning none. Read **only for single-passenger bookings**: the
  block repeats per passenger and its shape there is unverified, so a seat is never attached to a
  traveller it might not belong to (§7 — wrong is worse than missing). Zero-PII fixture reproduces
  both. 242 tests pass.

- **2026-09-09 (later) — revision counter: two copies of one booking can finally be told apart:**
  The gap left open by the header redesign, closed. A reissue produced a second PDF carrying the
  same reference, the same "Booked On" date and no way to tell which copy was current — a passenger
  travelling on the older print-out goes to the wrong gate at the wrong hour (8JS4ID reissued
  07 Sep, 8JVF9L 27 Aug). The header now stamps `· Revision N` from the second copy onward.
  **The counter is keyed on a truncated SHA-256 of the reference** (`extractors.revision_key`), NOT
  the PNR: `revision_ids.json` is committed to a PUBLIC repo, and the disruption log made exactly
  that mistake on 2026-07-22 and had to be scrubbed (§11). The key normalises case, order and
  whitespace, so a split-carrier booking counts once however its two references are spelled.
  `main.next_revision` counts a render and returns which copy it is; it is called BEFORE `build_pdf`
  at both render sites (the poll loop and the revised-draft builder), and the log is checkpointed
  next to `processed_ids.json` so a crash between the two cannot issue the same number twice. A
  booking with no usable reference returns 0 and prints nothing — a number that cannot be tied to a
  booking is worse than none (§7). `poll.yml` persists the new file beside the other logs.
  Deliberately shown only from copy 2: "Revision 1" on a first issue tells the reader nothing, so
  every first-issue document is byte-identical to what it would have been. 237 tests pass.

- **2026-09-09 — header redesigned (Reference Block) and "Official Travel Document" retired:**
  Asked and confirmed twice per §5, chosen from three drawn directions. Three complaints, all
  measurable rather than matters of taste. (1) **The label was wrong.** In aviation and immigration
  language a *travel document* is a passport, visa or laissez-passer, and *official* implies an
  authority issued it — this page is neither, and calling it official invites a passenger to present
  it where it carries no weight. It now reads **Itinerary Confirmation**, flexing to *Revised
  Itinerary · Rescheduled* etc. (2) **The reference was set at 18px** on a 794px page — smaller than
  the wordmark above it, so the eye landed on the brand and never travelled to the code. It is now
  34px and reads first. (3) **The bottom row was half empty**: a pill left, the reference right, a
  wide dead gap through the middle. Filled with the reference cells lifted out of the capsule that
  used to sit BELOW the header — a move, not an addition, and the page is ~70px shorter for it.
  Also approved in the same pass: the wordmark goes inline with `Pivot` bold against `Travel
  Management` regular (mirrored in the Air Suvidha guide and all three alert/digest emails); the
  registered address prints under it; the strapline drops to a service bar carrying the hotline; and
  the **CONFIRMED pill is retired** — it duplicated the label beside it, and its dot glow was the
  last `box-shadow` in the file (the one primitive Apple's PDF viewer paints as a grey slab, §8
  2026-07-30). **Deliberately NOT done: the revision counter.** The header stamps the issue time,
  which is honest at render, but "Revision 2 of 2" needs state keyed on the PNR in
  `processed_log.json` — printing a guessed number would be exactly the fabrication §7 forbids. The
  gap it leaves is real: 8JS4ID and 8JVF9L were each reissued this fortnight and the client received
  a second PDF with the same reference, the same "Booked On" date and nothing to say which was
  current. **Built the same day** — see the entry above. Verified on a real Akbar booking (9L6WUH, CAI→RUH) and on the split-carrier fixture,
  where `AAA111 / BBB222` at 34px still clears the reference cells. 230 tests pass.

- **2026-08-25 — Akbar terminals now RENDER, attributed by column position; and
  two passenger types no longer merge into one baggage figure:**
  Real Akbar/Saudia booking AS261379552 (RUH↔CCJ, Business, 3 pax).
  (1) **Terminals.** Blank on Akbar since 2026-07-17 because a stated terminal
  flattens to a bare `Terminal <n>` line and an unstated one to nothing, so the
  token could not be tied to a side (an earlier guess put the fragment `North`
  on the wrong airport). This booking proves the flattened text can *never*
  settle it: the SAME airport (RUH, Terminal 2) is the departure on the outbound
  leg and the arrival on the inbound, rendering identically both times. In the
  PDF it is unambiguous — the token's left edge lines up with its column header
  (`From (Terminal)` x0≈101.7, `To (Terminal)` x0≈378.8). New pure
  **`akbar_terminals_from_words()`** reads pdfplumber's word boxes and returns
  one `{dep, arr}` per flight table; `main.akbar_attachment_text(..., with_words=True)`
  supplies them via `ctx["terminals"]`. A token matching neither column (or both)
  is DROPPED, not guessed. No boxes (Drive fallback, every `.txt` fixture) →
  blank, exactly as before. **The static IATA→terminal table stays rejected** —
  this reads what the document itself states, per segment.
  (2) **Baggage across passenger types.** The fare states
  `Adult - 2 Pieces | 1 BAG UP TO 32KG | Infant - 1 Piece | 1 Piece equals 23KG`;
  `_norm_bag` collected every weight and joined them, so all three travellers
  rendered **`32kg + 23kg`** — 55kg, which nobody on the booking holds (§7 wrong,
  not merely missing). Only the FIRST type's block is kept now → `2 × 32kg`.
  Strings with one type marker or none are untouched, so aJet's genuine
  two-bag `7kg + 3kg` still shows both weights. 203 tests pass; no golden changed.

- **2026-08-20 (later) — an airport named as the carrier, and a sentence
  printed as a baggage allowance:**
  Real Akbar/Saudia round trip AS261349396 (MED↔RUH) shipped a card reading
  `OPERATED BY: Saudi International Airport Airline` and `CABIN: baggage`.
  Two independent causes. (1) The From/To column's **airport name bleeds into
  the `Operated by:` cell** — `Operated by:Saudi International Airport , Fri, 02
  Oct 26 …` / `Airline Saudi Arabia,` — so cutting at the first comma kept the
  airport and the 2026-08-19 continuation re-join then appended `Airline` to it.
  No airline's name contains "Airport", so `_AIRPORT_TAIL` now cuts the value
  there (dropping an `International`/`Domestic`/`Regional` qualifier with it):
  `Saudi International Airport` → `Saudi` → + `Airline` = **`Saudi Airline`**,
  which is what the fare block states. The INBOUND leg of the same booking
  parsed correctly **by luck** (its wrap put the weekday, not the airport, next
  to the carrier) — one good leg is not evidence the cell parsed. (2) The Cabin
  Baggage column carries the fare-rules sentence *"Adult 1 Piece : Short
  conditions regarding carry-on baggage allowance details. - 1pc x 7kg"*.
  `_m` searches **case-insensitively** and the labels had an optional colon and
  no line anchor, so `…regarding carry-on baggage` satisfied `Carry-On` and
  captured the next word. Labels are now **line-anchored and require their
  colon**, which also stops a colon-less column HEADER (`Travel Class Check-In
  Baggage Cabin Baggage`) being read as a value. (3) Per-direction baggage now
  comes from the **ONWARD/RETURN traveller blocks** (`_akbar_direction_bags`)
  instead of the `Airline Ref :` slice — this layout puts both flight tables
  first and both traveller blocks after them, so the slice gave the outbound leg
  nothing and the inbound leg the OUTBOUND block. Layouts without those headings
  fall back to the booking-level values exactly as before. Checked baggage on
  this booking renders `1Pcs`: the source states a piece count and the weight is
  lost to the column bleed — incomplete, not wrong (§7). Three more of the same
  day's bookings (8ZNLAQ, 8ZFNBC, 8XUEGZ) had shipped with `CABIN: baggage` and
  were re-issued. 183 tests pass; regenerating the goldens changed no existing
  value.

- **2026-08-20 — split-carrier bookings: BOTH airline references now reach the
  traveller, and each leg carries its own baggage:**
  Real Akbar booking AS261347760 (Flyadeal EAM→RUH out, Saudia RUH→EAM back)
  sells two airlines under ONE agency reference, and each airline issues its own
  record locator — `B9PS6D` outbound, `8XMVR7` inbound. The PDF showed only the
  first, so the traveller had **nothing to check in with on the return leg**.
  Three defects, all from treating a two-airline booking as if it had one of
  everything: (1) one reference; (2) one baggage allowance applied to both legs —
  the document claimed **32 Kg on a Saudia leg that allows 1 × 23 Kg**, a wrong
  fact rather than a missing one (§7); (3) **no ticket number** — the search
  window ran from the first `Traveler` to the first `Carry-On`, and on this
  layout the first Traveler table has no `Ticket No.` column at all (the number
  sits in the second one, past that cut). Fixes: `extract_akbar` captures the
  per-segment `Airline Ref` onto each flight (`flight["pnr"]`) and reads each
  direction's OWN `Carry-On :` / `Baggage Allowance :` values into a per-leg
  `pax[]` (Akbar's block repeats EMPTY before the populated copy, so
  `_akbar_first_value` takes the first non-blank); the ticket window now spans
  every `Traveler` block. `_finalize` publishes the ordered, de-duplicated
  `pnrs` list for **every** portal, so one-airline bookings simply get a one-item
  list. **Approved design change** (asked and confirmed): both references render
  in the header (`AAA111 / BBB222`, label becomes `PNR References`), a gold
  `PNR <ref>` chip sits on **each segment banner**, the footer lists both, and
  the file is named `B9PS6D-8XMVR7.pdf`. All of it is conditional on there being
  more than one reference — a single-reference booking's HTML was verified
  **byte-identical** across all three layouts (A / B / measure) on four real
  Akbar fixtures. Goldens regenerated: **zero existing values changed**, only
  the new keys added. 167 tests pass.

- **2026-08-19 (later) — "OPERATED BY: Saudi Mon" — a carrier that does not exist:**
  Booking 8CP5SK shipped naming the operator **`Saudi Mon`**. The real Akbar PDF renders
  the cell WRAPPED, with the date column bled onto the first line:
  `Operated by:Saudi Mon, 24 Aug 26 (02h:45m) Egypt, Mon, 24 Aug 26` / `Airline Saudi Arabia,`
  — so the carrier is **`Saudi Airline`**, split over two lines, and the weekday `Mon` glued
  onto it. The 2026-08-02 widening (which correctly fixed `Air` → `Air Sial`) let the weekday
  through, because the cut-at-first-comma happens AFTER it. `_akbar_airline` now strips a
  trailing **weekday** and re-joins a continuation line that STARTS with a carrier suffix
  (`Airline(s)` / `Airways` / `Aviation`); anything else on that line is a different column and
  is left alone. Zero-PII fixture reproduces the wrapped layout. Every previously-working
  shape is asserted unchanged (Air Sial, Flyadeal, Saudi Arabian Airlines, TestAir, no-match).
  152 tests pass; regenerating goldens changed none of the existing ones.

- **2026-08-19 — multi-piece baggage no longer understated (approved design change):**
  Real Akbar/Saudia booking 8CP5SK stated `Adult - 2 Pieces | 1 BAG UP TO 23KG` — two 23kg
  bags — and the card rendered **`23kg`**, which reads as ONE bag. The weight-only rule
  (§6) extracts the weights and discards everything else, so the piece count was dropped and
  the traveller could have left a whole 23kg entitlement unused. `_norm_bag` now prefixes the
  count when the source states **>1 piece for a single weight** → `2 × 23kg`. Deliberately
  narrow: no count when several weights were found (`7kg + 3kg` already enumerates them) and
  never when the count is 1, so **every single-piece booking renders byte-identically** and
  the locked look is unchanged for them. Tests assert both directions. 143 tests pass.

- **2026-08-03 — disruption dedup keyed on FACTS, not the day (+ PNR removed from the public log):**
  The 2026-07-22 day-based key still repeated. Two real causes, both diagnosed
  against the live mailbox: (a) **IndiGo re-sends a byte-identical "Your Revised
  IndiGo Itinerary"** (PNR VHZPNH, `6E-85, 17 Aug, HYD-DMM 0510-0755`) for days —
  a new calendar day meant a new key, so it re-alerted on 27 Jul, 31 Jul, and
  twice on 3 Aug; the same-day double happened because **IndiGo backdates the
  Date header** (a notice that ARRIVED 03 Aug 10:33 was stamped 02 Aug 22:22, so
  `day` differed). (b) The day component also **suppressed genuinely new
  information** — Turkish's 17:14 "the departure time of your flight…" was
  dropped merely for sharing a day with the 13:39 notice. Fix: key is now
  `<sender-domain>:<PNR>:<category>:<facts-fingerprint>` where the fingerprint
  (`disruption_facts`) is the notice's flight number / route / date / times.
  Identical re-sends collapse **permanently**; a real revision alerts even
  minutes later; escalation (delay→cancellation) still alerts. Verified on the
  real Turkish VJG3IZ trio: initial delay alerts, the new-departure-time notice
  alerts, the boarding-gate call is suppressed as a dup of the first.
  **Privacy:** the 07-22 key stored a raw PNR in `disruption_ids.json` in the
  **public** repo (contra §11) — the key is now a truncated SHA-256 hash and the
  6 plaintext entries were scrubbed from the file (they remain in git history).
  80 tests pass.
- **2026-08-02 (later) — client-facing contact switched cs@ → info@:** an audit of every
  address in the repo found that both PDFs a client actually receives — the itinerary's
  T&C page ("Clarifications: …") and the Air Suvidha guide's "Need help?" footer — printed
  **cs@pivot-travels.com**, which is the automation's own monitored inbox (`IMPERSONATE_USER`,
  the address the runner reads and can send as). Clients were being pointed at the robot.
  Both now render the new `COMPANY_EMAIL = "info@pivot-travels.com"` constant, mirrored in
  the guide generator so the two documents can't drift apart; `air_suvidha_guide.pdf` was
  regenerated and re-committed. **Internal plumbing is unchanged** — the runner still READS
  cs@ and still sends its confirmation digests there; only the two client-visible strings moved.
  Verified by extracting text from both freshly rendered PDFs (info@ present, cs@ absent).
- **2026-08-02 — airport names now render on every portal + multi-word airline
  name fixed (both found on real Akbar booking A052SF, Air Sial JED→ISB):**
  1. **Airline truncated to its first word.** The card said the flight was
     "OPERATED BY: Air" — the source says **Air Sial**. `extract_akbar` captured
     `([A-Za-z]+)` after `Operated by:`, so EVERY multi-word carrier was cut
     (Air Sial, Air Arabia, Fly Jinnah, Saudi Arabian Airlines) — a factual
     error on a client document. Naively widening it would have broken Flyadeal,
     whose real pdfplumber line reads `by:Flyadeal Saudi Arabia,` (the From/To
     column's country bleeds in). New `_akbar_airline()` takes the line, cuts at
     the first comma, then strips a trailing **country** — so `Air Sial` survives
     whole, `Flyadeal Saudi Arabia` becomes `Flyadeal`, and `Saudi Arabian
     Airlines` (a carrier whose own name starts with a country word) is left
     intact. The `or "IndiGo"` default was **removed**: it had been stamping a
     real airline's name onto other carriers' tickets. A failed parse now
     returns `""` → renders N/A (incomplete, not wrong) per §7.
  2. **No airport name on 4 of 5 portals.** Only Alhind ever parsed them;
     Akbar/aJet/Pegasus/Turkish hardcoded `dep_airport`/`arr_airport` to `""`,
     so the card showed a bare city under the IATA code. Akbar's PDF *does*
     contain the name, but pdfplumber scrambles the From/To cells so badly that
     a name can't be reliably attributed to the departure vs arrival side (§9's
     linearisation problem — "King Fahd" under the wrong airport is worse than
     nothing). Names now come from a new static **`extractors.AIRPORT_NAMES`**
     IATA→name table, applied as a BACKFILL in `build_html` **after** the
     document-derived pass, so anything the source stated always wins and an
     unlisted IATA still renders nothing.
     **Why this is allowed when the terminal table was rejected (§8, 2026-07-27):**
     an airport's NAME is a stable, single-valued fact (JED is King Abdulaziz on
     every ticket, every airline, every season); a TERMINAL varies by carrier,
     route and season at hubs like IST/DXB/JED. A static terminal map stays
     rejected — a test asserts the name backfill never touches terminal fields.
  **Terminals were then parsed by Alhind ONLY** — correct at the time; Akbar
  joined it on 2026-08-25 via column-position attribution (see the entry above).
  aJet / Pegasus / Turkish genuinely don't carry the data (re-verified 2026-07-27). 114 tests pass;
  verified by re-rendering A052SF (airport names on both ends, `Air Sial` intact).
- **2026-07-30 (later) — brand strapline, footer CR line, OPERATED BY pill restored:**
  Three approved header/footer changes shipped together. (1) `OPERATED BY` is back in the
  flight-card pill row, before `CABIN CLASS`. (2) New `BRAND_STRAPLINE` under the wordmark —
  `CORPORATE TRAVEL | CHAUFFEURS | CURATED ITINERARIES | PREMIUM PILGRIMAGE`, deliberately
  low-contrast so it reads as a hairline label, not a second headline (the header must stay
  quiet: PNR and CONFIRMED are the only things that should draw the eye). The trailing period
  was dropped — a tracked all-caps micro-label reads as a label, and a full stop makes it read
  as a sentence. (3) Footer gained a second line, `CR 7043148696`, from the new `COMPANY_CR`
  constant; the footer became a 2-row column flex. `COMPANY_VAT` shipped EMPTY that day (§7
  forbids inventing a tax identifier for a client-facing document) and was **filled the same
  day** from the registration certificate the owner supplied: `VAT 311788697700003` (15 digits,
  Saudi ZATCA format). It now renders beside the CR on every document; the
  render-only-when-set guard stays, so a future blank can never print a bare `VAT` label.
  100 tests pass; verified on the real R2F3ES round trip and on a re-render after the VAT
  landed (footer reads `CR 7043148696 · VAT 311788697700003`).
- **2026-07-30 — baggage + seat moved to per-leg rows on the FLIGHT card (approved
  design change) + all 5 extractors upgraded:**
  Baggage/seat were booking-level on the passenger card, which could not express
  the real world: a passenger often buys extra baggage on **one segment only**, and
  seats differ per leg. Now each flight card carries one row per passenger
  (`PASSENGER | CABIN | CHECKED | SEAT`); the passenger card slims to
  `NAME | TICKET NO.` (long names stopped wrapping); and the duplicate
  `FLIGHT NO.`/`OPERATED BY` pills were dropped since both already appear on the
  centre connector. Columns are **omitted** (not N/A-padded) when a leg has no
  such value.
  **Cross-checked every portal against REAL emails first** — the finding was that
  Alhind, aJet and Pegasus already carry per-segment data and the extractors were
  *deliberately deduping it away* (aJet by ticket-no, Pegasus by name, Alhind by
  only reading the first row). That repetition WAS the per-leg data. Granularity
  now: **Alhind** per-segment (one table row per segment) · **aJet** per-leg (pax
  block repeats per segment; assigned by match POSITION relative to each segment
  block) · **Pegasus** per-direction (whole block repeats per direction) ·
  **Turkish Airlines** per-direction baggage + PER-LEG seats (the seat block was added to
  their PDF later; parsed since 2026-09-24) ·
  **Akbar** booking-level only → `build_html` backfills from `passengers[]` so it
  still shows the allowance that genuinely applies to every leg.
  **Latent Alhind bug fixed in passing:** continuation rows (2nd+ segment) have
  Name/Image/FFNo rowspan'd away, so every column shifts one earlier — cabin is
  `si+3`, not `si+4`. The old code always used `si+4`; harmless only because
  baggage was assigned once on the name row, but reading per-segment baggage made
  it matter. Verified on a real 4-leg booking. Golden snapshots re-generated and
  machine-checked: **zero** existing values changed, only the new `pax` key added.
  100 tests pass.

- **2026-07-30 — "grey backdrop behind every element" in Apple PDF viewers fixed
  (box-shadow removed, + a dead `@media print` rule retired):**
  Staff saw a hard-edged grey slab behind each card (and a **cream square** around
  the ✈ plane badge) when opening itineraries on iPhone / macOS Preview, though
  Chrome looked fine. Cause: PDF has no `box-shadow` primitive, so Chromium
  rasterises every CSS shadow into an image + soft mask inside a transparency
  group; **Apple's PDFKit drops the alpha falloff and fills the shadow's bounding
  box** with flat tint. The cream square was the gold `.plane-icon` shadow
  (`rgba(201,168,76,0.2)`) flattened. Verified on a real render, not theory —
  removing shadows took the file from **13→7 `/SMask`, 11→5 `/Transparency`,
  60→36 `/Image`, −61 KB**. Removed from `.page`, `.pax-card`, `.seg-header`,
  `.flight-card`, `.plane-icon`; all four cards already had `1px` borders +
  radii so the look is unchanged (visually diffed before/after). The pill-dot
  glow was deliberately kept.
  **Latent bug found in passing:** `@media print { .page … box-shadow: none }`
  had been written to strip the page shadow for output, but `build_pdf()` calls
  `page.emulate_media(media="screen")` (§10) — so that block **never applied** and
  a 40px page shadow had been shipping in every PDF since. Suppression now lives
  in the normal cascade; the dead line is gone and both spots carry comments so
  it can't regress. Also note: a stray single `{` in a CSS comment inside the
  f-string broke `build_html` with `NameError: name 'box' is not defined` — the
  offline suite caught it immediately. 92 tests pass.

- **2026-07-27 — terminal audit + departure-terminal backfill fix:**
  Cross-checked terminal handling across all 5 portals against REAL sources.
  **Finding: mostly not a parsing bug** — 4 of 5 portals genuinely carry no
  terminal data in the source, so `N/A` was correct: aJet (verified on a live
  email — only boilerplate "…at some terminals"), Pegasus, Turkish Airlines
  (verified on both real `TicketDetails.pdf` files — zero terminal fields), and
  Akbar (From/To terminal columns render empty; stray "Terminal X" tokens are
  unattributable — deliberately left blank since 2026-07-17). Alhind is the only
  portal whose source sometimes carries terminals, and it already extracted both
  correctly. Two REAL defects found and fixed:
  1. **`generate_itinerary_v3.build_html` never backfilled the DEPARTURE
     terminal.** Airport names propagated both ways and `arr_terminal` was
     filled, but `terminal` was not — so on a round trip where the airline
     stated a hub's terminal only once (e.g. only on the outbound ARRIVAL into
     IST), the inbound leg departing that same IST silently rendered nothing.
     One line added, mirroring the existing arrival-side backfill.
  2. **`arr_terminal` was missing entirely** from Akbar / aJet / Pegasus (and
     the generic fallback) flight dicts, so those portals structurally could
     never carry an arrival terminal. All portals now emit both keys.
  The backfill only ever copies a terminal the document itself stated for that
  exact IATA — it never invents one (§7) and never copies across airports; both
  guards are asserted in `tests/test_terminal_backfill.py`. 92 tests pass.
  **Deliberately NOT done:** a static IATA→terminal lookup table. Terminals vary
  by airline, route and season at hubs like IST/DXB, so a static map would print
  confidently WRONG terminals on client documents — worse than N/A.

- **2026-07-27 — 5th portal added: Turkish Airlines** (`extract_turkish_airlines`):
  Built from 2 real bookings (TDYWK8, WENFE5), both Gulf↔small-Turkish-city
  connections via Istanbul. **Source is the `TicketDetails.pdf` email
  attachment, not the body** — the body only shows a scrambled aggregate
  summary with no per-leg times; registered with `"source": "drive_pdf"`,
  reusing `main.akbar_attachment_text()` (genuinely generic — grabs the
  first PDF attachment regardless of filename, not Akbar-specific).
  Confirmed pdfplumber quirks on real files (see extractors.py comments for
  detail): (1) the header summary block is column-scrambled — only the
  detailed "Flight details" listing below it is reliable; (2) stops come in
  **departure/arrival PAIRS per leg**, not a continuous chain — zipping
  consecutive stops would fabricate a phantom 3rd leg out of the
  IST-arrival→IST-departure layover gap; (3) the 3-column Fare-Rules table
  interleaves by row, so "Check-in Baggage : ... 23" and its "kg" unit can
  land on different lines with an unrelated cell between them; (4) "Aircraft
  type" can render as a broken template placeholder
  (`planetypelookup.D21 - planemodellookup.D21`) — a real bug in Turkish
  Airlines' own PDF, confirmed on two different bookings (not extracted;
  aircraft type isn't part of this project's data model anyway). A **flat**
  list of legs (outbound then inbound) is handed to the existing
  `_finalize()` → `group_segments()` / `_layovers_for()` / `_mark_next_day()`
  machinery, which correctly finds the Outbound/Inbound split on its own —
  the week(s)-long gap between the last outbound leg and first inbound leg
  is always the largest connection gap. Verified end-to-end (extract →
  `qc_check` → `build_pdf`) against both real bookings before committing;
  synthetic zero-PII fixtures added to `tests/`.
- **2026-07-22 — disruption alert repeating (airline re-sends) fixed:**
  Staff saw the ⚠️ ACTION REQUIRED digest repeat every poll. Cause (diagnosed
  against the live cs@ mailbox): airlines **re-send the same disruption for a
  booking repeatedly** — Turkish Airlines sent "Flight Delay Information" for
  reservation UCHMPF (and WB2WKB) twice, ~30 min apart, each a **new
  message_id** — and the watch de-duped only by message_id, so every re-send read
  as brand-new. Fix: **booking-level dedup** — new pure `extractors.disruption_dedup_key`
  keys on `<sender-domain>:<PNR>:<category>:<day>` (PNR pulled from a strong label
  like "Reservation code", uppercase-only capture + stopword guard so "PNR CHANGED"
  can't become a bogus code). `scan_disruptions` skips a candidate whose key was
  already alerted (persisted in `disruption_ids.json` as `{"message_id","key"}`)
  and collapses re-sends within a single scan too. No reliable PNR → key "" →
  falls back to per-message alerting, so a warning is **never silently dropped**
  (§7). Re-alerts still fire for a new booking, a new day, or a worse disruption
  type (cancellation after delay). 78 tests pass.
- **2026-07-21 — self-healing "medic" loop (flag → diagnosed PR, human merges):**
  A scheduled Claude session turns a manual-review flag into a reviewed pull
  request so the diagnose→fix→test toil runs on its own while a human keeps the
  final gate before anything touches a client document. Flow (full runbook in
  **`MEDIC.md`**): the medic computes the *unresolved* flag set (in
  `flagged_ids.json`, not in `processed_ids.json`, not in `medic_ids.json`) →
  dispatches **`medic-diagnose.yml`** per flag (redacted, any-portal diagnosis via
  `tools/medic_diagnose.py`, so the real PDF/body never leaves CI) → reads the
  `VERDICT:` → classifies **resolved** (record & skip) / **needs-human** (open a
  short issue, no code change) / **parser-bug** (patch the matching `extract_*` +
  add a zero-PII fixture, verify tests, open a PR). Deliberately **never
  auto-merges** — an AI-written regex could ship a factually wrong document (§7),
  so `main` only changes on a human merge. `medic_ids.json` (message_id only,
  public-safe) dedupes so each flag is worked once; poll.yml persists it beside
  the other logs. `_IATA_DESIG` and the §9 diagnosis method are what the medic
  reuses to fix parser misses.
- **2026-07-21 — Akbar Flyadeal (F3) missing-flight-number flag fixed:**
  A real Akbar "Booking Success" (Flyadeal DMM→JED) kept failing `qc_check`
  ("A segment is missing flight number / airport / time") and re-flagging every
  poll. Diagnosed per §9 against the *actual* PDF's pdfplumber text (redacted
  debug run in CI, not the HTML body): everything parsed except `flight_no`,
  which came back `""`. Root cause — every flight-code pattern in
  `extract_akbar._flight_no_for` used `[0-9]?[A-Z]{1,2}`, which matches LL (SV)
  and DL (9P) designators but **not the LD (letter-then-digit) shape** like
  Flyadeal **`F3`** / Air Arabia `G9` / easyJet `U2` when the code appears
  singly (`F3 310`, not the doubled `G9 G9148` the earlier fix handled). Fix:
  new module constant **`_IATA_DESIG`** = `(?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z])`
  used in all four `_flight_no_for` patterns. Also fixed the **operating
  carrier** for this layout: pdfplumber splits the cell as `Operated …\nby:Flyadeal`,
  so the contiguous `Operated by:` match missed it and the airline silently fell
  back to the "IndiGo" default (a Flyadeal booking labelled IndiGo — a factual
  error on a client doc); the pattern now tolerates up to a line of junk between
  `Operated` and `by:`. New zero-PII regression fixture `akbar_flyadeal_f3.txt`
  (74 tests pass). Cleared the `flagged_ids.json` seed so the now-fixed booking
  processes normally next poll and any genuine future failure still surfaces.
- **2026-07-19 — Pivot OS sync (Producer) + scenario status pill:**
  - **Pivot OS sync:** each produced itinerary is pushed to Pivot OS's "Entries
    to Be Done" via a best-effort webhook (`main.notify_pivot_os` → `POST
    /api/itinerary-sync`, Bearer auth). Payload built by
    `extractors.pivot_os_payload` (contract in `PIVOT_OS_INTEGRATION.md`, v1.0):
    ISO dates, `idempotency_key` = `<pnr>:<status>:<source_ref>`, composite
    `match_key` = `<pnr>:<portal>`, `financials: null`. Fires
    `itinerary.created` on new bookings and `itinerary.revised` on revised
    drafts. INERT until `PIVOT_OS_SYNC_URL` + `PIVOT_OS_SYNC_SECRET` GitHub
    Secrets are set; PII only over TLS, never in the public Action log. Summary
    gains `pivot_os_sync` tallies.
  - **Scenario status pill:** revised itineraries show a coloured pill matching
    the disruption (`rebooked`=red / `rescheduled`=orange / `delayed`=amber /
    `revised`=gold) via `data["doc_status"]`; default `confirmed` (green) is
    byte-identical to the locked original.
- **2026-07-19 — auto-draft REVISED itinerary on aJet schedule change:**
  - When the disruption watch flags an **aJet** change/cancel/delay, the runner
    now rebuilds the affected booking and attaches a **revised branded PDF** to
    the alert for staff to verify + forward. Flow: `extractors.extract_ajet_change`
    parses the blue "New Flight Information" panel (reuses the ticket segment
    shape) → `main._find_original_ajet_booking` finds the original ticket email in
    cs@ by PNR and re-extracts the full booking → `extractors.apply_flight_change`
    patches ONLY the affected leg (match by old flight-no, else route) →
    `main.build_revised_itinerary` renders `REVISED-<PNR>.pdf` (QC-gated; India
    guide re-appended). **Safe-by-default:** can't parse / can't find original /
    no leg matches / QC fails → returns None and the alert ships with no draft.
    The draft is a convenience for the human who already reviews every alert —
    never auto-sent to a client. Summary gains `revised_drafts`. aJet only for
    now (dominant disruption source); other airlines follow the same pattern.
- **2026-07-19 — disruption watch + brand-matched alert + wordmark case:**
  - **Disruption watch:** cloud runner now also raises ONE private, colour-coded
    ⚠️ ACTION-REQUIRED digest to cs@ for NEW cancellation / schedule-change /
    delay emails (whole-mailbox subject-keyword scan; de-duped via
    `disruption_ids.json`). Keyword rule + `disruption_category()` live in
    `extractors.py`, cross-checked against real airline/B2B templates. Alert is
    skinned to the itinerary brand (Model B charcoal/gold, feather logo).
  - **Wordmark → Title Case:** the "Pivot Travel Management" wordmark is now
    Title Case (was CSS-uppercased) with tighter 0.04em tracking, applied
    everywhere the brand header lives — itinerary (`.company-name`/
    `.logo-text-main`), Air Suvidha guide (`.company-name`), and the alert email.
    Other uppercase elements (CONFIRMED, PNR REFERENCE, footer tags) unchanged.
  - **Air Suvidha generator** `OUT_PDF` now points straight at the runtime asset
    `air_suvidha_guide.pdf` (was a "pretty" name that needed manual renaming);
    the committed guide was regenerated with the Title Case wordmark.
- **2026-07-18 — Air Suvidha guide auto-attach (India arrivals):**
  - New static guide `air_suvidha/air_suvidha_guide.pdf` (generated by
    `air_suvidha/generate_air_suvidha_guide.py` — WeasyPrint; Model B header
    matching the itinerary; QR to the official portal). Self-contained (fonts +
    logo embedded), committed as a runtime asset — the cloud runner never runs
    WeasyPrint.
  - `extractors.india_arrival(data)` returns True when a booking has an
    INTERNATIONAL flight arriving in India (arr in `INDIA_IATA`, dep outside).
    Purely domestic Indian hops do NOT trigger it. Covered by offline tests.
  - **2026-07-18 (later) — merged into a SINGLE PDF, not a second attachment:**
    `main._append_air_suvidha()` uses `pypdf` to append the guide's page(s)
    directly onto the itinerary PDF right after `build_pdf()` (before Drive
    upload), so Drive and the email both get one file — itinerary + T&C +
    guide as trailing pages. `email_pdf` sends that single file; the body note
    says the guide is "included as extra page(s)". Fails safe (no-op, itinerary
    ships alone) if the guide asset is missing. Verified end-to-end with a real
    Playwright-rendered PDF (3 pages: itinerary, T&C, guide).
- **2026-07-18 — reliability pass (tests + notifications + idempotency + retries):**
  - **Offline test suite (`tests/`)** — synthetic, zero-PII fixtures for all four
    portals + 2 negative cases, run through the real extractors + `qc_check()`:
    QC assertions plus a golden-snapshot comparison (regenerate with
    `UPDATE_GOLDEN=1`). New `.github/workflows/test.yml` runs pytest on every
    push/PR (pure-stdlib; no Google/Playwright). Locks in every parser fix.
  - **Manual-review notifications (`email_flags`)** — a booking that fails
    `qc_check` (or whose email send fails) now triggers ONE private digest email
    to cs@ (portal, reason, subject, Source Ref) instead of vanishing into a
    public count. Inbox-only, so it can name the message id.
  - **Idempotency** — a booking is marked processed + the log checkpointed to
    disk right after the PDF lands on Drive, BEFORE emailing; the send is
    best-effort. A failed send (or a mid-run crash) can no longer cause a
    duplicate PDF/email next run — it surfaces as a manual-review flag instead.
  - **Retries** — every Google API call passes `num_retries=API_RETRIES` (4) so
    transient 5xx / rate-limit responses back off and retry instead of flagging.
- **2026-07-18 — privacy + internal email upgrade (`main.py`):**
  - `processed_ids.json` (committed to the **public** repo) now stores **only** the opaque Gmail
    `message_id` per booking — no PNR / portal / Drive link. The 126 existing entries were scrubbed.
    De-dup is unchanged (it only ever read `message_id`).
  - The confirmation email to cs@ now carries the **full booking at a glance**: journey type,
    booking/CRS ref (only when ≠ PNR), per-passenger ticket + seat, full per-leg itinerary, and a
    **Source Ref** line (the `message_id`) so a public log entry can be traced back privately by
    searching the inbox. Missing fields render `N/A`.
  - Email footer corrected `PIVOT AI AUTOMATED ITINERARY` → `PIVOT AUTOMATED ITINERARY` (§11).
- **2026-07-16 — full redesign + rename** to Pivot Travel Management; navy → dark charcoal/gold;
  rounded CRED-style cards, plane connector, emerald pill; T&C + pagination preserved.
- **2026-07-17 — Model B header** adopted (centred wordmark, no "Booking Confirmation" text, pill
  left, PNR right with label below).
- **extractors.py fixes:**
  - **Air Arabia G9** connecting bookings (PNR <ref>) — doubled flight code "G9 G9148" now parsed
    (widened the IATA-designator group to cover letter+digit codes). Was flagging "missing flight number".
  - **aJet PREMIUM** fare → cabin "Premium Economy" (previously only ECOJET→Economy, BIZJET→Business).
  - **Terminals** — Alhind now extracts BOTH departure and arrival terminal (they live inside the
    Origin/Destination table cells). Akbar terminals left blank on purpose (the PDF's From/To terminal
    columns are empty and stray "Terminal X" tokens can't be reliably attributed — better blank than
    wrong). aJet/Pegasus tickets carry no terminal data.
- Verified against ~30 real emails across all four portals; Alhind/Pegasus/aJet and the Akbar
  Saudia/Air-India/Air-Arabia PDFs all extract clean.

## 9. Known Akbar fragility (check before re-diagnosing a flag)

`extract_akbar()` reads a multi-column PDF table that **pdfplumber linearizes non-deterministically**
— flight code, airport name, and terminal can land fused on one line. It has been patched several
times for Saudia (SV) business-class layouts and once for Air Arabia (G9). If an Akbar booking flags
"missing flight number / airport / time", pull the **real PDF attachment** and run the live
`extract_akbar()` against it directly — do NOT diagnose from the email HTML body (not equivalent to
the PDF's pdfplumber text). Airline IATA codes come in three shapes: LL (SV, TK, XY), LD (F3, G9, U2),
DL (9P, 6E) — any flight-no regex must handle all three. Use the `_IATA_DESIG` constant
(`(?:[A-Z]{2}|[A-Z][0-9]|[0-9][A-Z])`); the old `[0-9]?[A-Z]{1,2}` silently drops the LD
(letter-then-digit) shape (Flyadeal F3 flag, 2026-07-21).

**Regression net (2026-12-02) — a fix for one ticket must not change another.** Every real Akbar ticket that flagged or needed a
parser fix is kept in `tests/fixtures/real_akbar/` as a scrubbed JSON fixture (the PDF's text AND word boxes; names, ticket numbers and
references replaced) with its verified output pinned; `tests/test_akbar_real_layouts.py` replays all of them on every change (9 tickets
today: Riyadh Air London, UL+TG Manila, 2 x Air Sial, 3 x Fly Jinnah, flynas, Gulf Air 6-leg). **When a new real ticket flags:** (1) pull
the PDF from cs@ by message id, (2) run it through the old code AND the fixed code, (3) add it as a fixture (scrub identifiers; check
`grep` for the passenger name / PNR / ticket no. finds nothing), (4) pin its output, (5) only then fix the parser. Before pushing a
parser change, replay the previous real tickets old-vs-new and confirm **zero fields changed** on every ticket that already worked.

## 10. Rendering

Self-contained single HTML → PDF via **Playwright/Chromium**. A4, `print_background=True`,
`emulate_media("screen")`, zero PDF margins (CSS `@page` controls margins), no external network at
render time (logo embedded base64). On a normal machine: `pip install playwright && playwright
install chromium` and it works. (The old Cowork sandbox needed a libXdamage stub — not needed on a
real Mac / normal CI.)

## 11. Repo / deployment notes

- Keep `generate_itinerary_v3.py` and `extractors.py` identical between local and the repo — the
  cloud runner uses the repo versions. After changing either, commit both to `main` (repo root).
- `processed_log.json` de-dupes by Gmail `message_id`; manual `\process` uses `"message_id":"manual-upload"`.
- Do not add any AI/vendor references anywhere except the footer tag `PIVOT AUTOMATED ITINERARY`.
