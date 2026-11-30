"""The wagara is pinned to the terminal's top-right corner, not to the canvas it is drawn in."""

from __future__ import annotations

import re

from tanukura_tui.ui import apply_canvas_circle_pattern, get_active_capabilities, top_right_origin

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _cells(lines: list[str]) -> list[str]:
    return [ANSI.sub("", ln) for ln in lines]


def test_a_cell_at_a_fixed_offset_from_the_top_right_keeps_its_glyph() -> None:
    if get_active_capabilities().glyph_mode != "braille":
        return  # no pattern to pin on a plain terminal
    seen = set()
    for term_w in (100, 140, 211):
        for canvas_w, top in ((30, 1), (55, 1), (80, 4)):
            left = term_w - canvas_w
            rows = _cells(apply_canvas_circle_pattern([""] * 40, canvas_w, animate_wave=False,
                                                      origin=top_right_origin(left, top, term_w)))
            # terminal row 20: the six cells ending 12 columns in from the right edge
            seen.add(rows[20 - top][term_w - 18 - left : term_w - 12 - left])
    assert len(seen) == 1 and seen != {" "}


def test_without_an_origin_the_pattern_starts_at_the_canvas_corner_as_before() -> None:
    a = _cells(apply_canvas_circle_pattern([""] * 20, 50, animate_wave=False))
    b = _cells(apply_canvas_circle_pattern([""] * 20, 50, animate_wave=False, origin=(0, 0)))
    assert a == b
