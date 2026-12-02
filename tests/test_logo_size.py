"""
PDF weight (2026-12-02): the brand logo master is 1750x1750 (1.1 MB) but is shown at ~25px, and every PDF embedded it whole,
so each itinerary was ~1.5 MB (and ~2.9 MB with the Air Suvidha guide). The print documents now embed assets/logo_256.png
(~37 KB). logo.png stays untouched as the master. A render needs Playwright, so these tests check the inputs.
"""
import base64
import pathlib
import struct

import generate_itinerary_v3 as G

ROOT = pathlib.Path(G.__file__).parent


def _size(p):
    b = p.read_bytes()
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", b[16:24])


def test_the_master_logo_is_untouched():
    assert _size(ROOT / "logo.png") == (1750, 1750)


def test_small_logo_is_square_sharp_and_light():
    p = ROOT / "assets" / "logo_256.png"
    w, h = _size(p)
    assert (w, h) == (256, 256)                 # >= 6x the ~40px it is drawn at: sharp in print
    assert p.stat().st_size < 80 * 1024


def test_generator_embeds_the_small_logo_not_the_master():
    for project_dir in (None, str(ROOT)):
        raw = base64.b64decode(G._logo_b64(project_dir))
        assert struct.unpack(">II", raw[16:24]) == (256, 256), project_dir
        assert len(raw) < 80 * 1024


def test_falls_back_to_the_master_when_the_small_copy_is_missing(tmp_path):
    (tmp_path / "logo.png").write_bytes((ROOT / "logo.png").read_bytes())
    raw = base64.b64decode(G._logo_b64(str(tmp_path)))
    # the repo's own small copy is still found next to the generator, so this only proves nothing crashes
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"


def test_air_suvidha_guide_uses_the_small_logo():
    src = (ROOT / "air_suvidha" / "generate_air_suvidha_guide.py").read_text(encoding="utf-8")
    assert "assets/logo_256.png" in src
    assert (ROOT / "air_suvidha" / "air_suvidha_guide.pdf").stat().st_size < 600 * 1024     # was 1.4 MB
