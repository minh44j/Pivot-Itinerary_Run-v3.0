# Airline logos (itinerary flight card, centre)

One transparent PNG per airline, named by its 2-character IATA designator (`SV.png`, `3L.png`, ...),
margins trimmed. `generate_itinerary_v3.py` inlines the file as base64, so a render needs no network.
An airline with no file here shows its bold code instead - never a wrong logo.

**Rules**
- Add a logo only after checking, by eye, that it is that airline's current logo. The bulk download source
  (`pics.avs.io`) returned the WRONG airline for `RX` (Riyadh Air -> Regent Airways), `9P` (Fly Jinnah -> Air Arabia)
  and `PF` (Air Sial -> the defunct Primera Air), and `IG` is a defunct carrier there, so those were NOT taken from it:
  - `RX.png` - the Riyadh Air logo supplied by the owner (2026-12-01), white background removed.
  - `PF.png` (Air Sial) and `9P.png` (Fly Jinnah, the "FJ" roundel) - taken from the logos printed inside our own Akbar
    ticket PDFs for genuine Air Sial / Fly Jinnah bookings (low resolution, ~100 px, fine at card size).
  An airline with no file here shows its bold code, never a wrong logo.
- The logos are trademarks of their owners, shown only to identify the carrier of that flight.
- 3L (Air Arabia Abu Dhabi) uses the Air Arabia brand, so `3L.png` and `G9.png` are the same image.
