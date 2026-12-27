Static instances of Inter (SIL Open Font License, same as the masters in `assets/fonts/`), cut from those
variable masters at the exact weight and optical size each piece of itinerary text uses.

Chromium's PDF writer cannot embed a variable font: it drew every glyph as a vector path, ~280 KB of a
~360 KB itinerary. These static faces embed as normal subset fonts, so the PDF is ~150 KB with the same
look. Regenerate with `python tools/build_static_fonts.py` (needs `fonttools brotli`) after changing the
masters or `generate_itinerary_v3.STATIC_FONT_PAIRS`. Missing files only make the PDF larger, never wrong.
