"""Generate the STATIC Inter instances the PDF embeds (assets/fonts/static/).

Why (2026-12-27): Chromium's PDF writer cannot embed a VARIABLE font. It drew every Inter glyph as a vector
path (Type 3 fonts) - 412 glyph drawings in 37 font copies, about 280 KB of a 360 KB itinerary. A fixed
(static) instance embeds as a normal subset font. The instances are cut from the SAME variable masters in
assets/fonts/ at the exact weight and optical size each piece of text uses, so the page looks the same.

Run after changing the masters or generate_itinerary_v3.STATIC_FONT_PAIRS:
    python tools/build_static_fonts.py
Needs: pip install fonttools brotli
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fontTools.ttLib import TTFont          # noqa: E402
from fontTools.varLib import instancer       # noqa: E402

import generate_itinerary_v3 as G            # noqa: E402


def main():
    out = G._STATIC_FONT_DIR
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.woff2"):
        old.unlink()
    for sub in ("latin", "latin-ext"):
        for w, o in sorted(G.STATIC_FONT_PAIRS):
            master = TTFont(G._FONT_DIR / f"inter-var-{sub}.woff2")
            inst = instancer.instantiateVariableFont(master, {"wght": w, "opsz": o}, inplace=False)
            inst.flavor = "woff2"
            inst.save(out / G._static_font_name(sub, w, o))
    print(f"{len(list(out.glob('*.woff2')))} static instances written to {out}")


if __name__ == "__main__":
    main()
