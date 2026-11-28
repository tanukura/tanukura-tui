"""Terminal capability detection, color down-conversion & ASCII border fallbacks (`tanukura-tui`).

Zero runtime dependencies (`dependencies = []`). Resolves color depth (`truecolor`, `ansi256`,
`ansi16`, `mono`), chart/sparkline glyph tier (`braille`, `block`, `ascii`), Unicode vs. ASCII
box-drawing borders, and DEC `?2026` synchronized-output support.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from tanukura_tui.styles import LookStyleSpec

ColorMode = Literal["truecolor", "ansi256", "ansi16", "mono"]
GlyphMode = Literal["braille", "block", "ascii"]

_CUBE_LEVELS: tuple[int, ...] = (0, 95, 135, 175, 215, 255)

# Standard 16-color ANSI foreground SGR codes + approximate RGB centroids
_ANSI16_PALETTE: tuple[tuple[int, int, int, int], ...] = (
    (30, 12, 12, 16),      # Black
    (31, 205, 49, 49),     # Red
    (32, 13, 188, 121),    # Green
    (33, 229, 229, 16),    # Yellow
    (34, 36, 114, 200),    # Blue
    (35, 188, 63, 188),    # Magenta
    (36, 17, 168, 205),    # Cyan
    (37, 229, 229, 229),   # White
    (90, 102, 102, 102),   # Bright Black (Grey)
    (91, 241, 76, 76),     # Bright Red
    (92, 35, 209, 139),    # Bright Green
    (93, 245, 245, 67),    # Bright Yellow
    (94, 59, 142, 234),    # Bright Blue
    (95, 214, 112, 214),   # Bright Magenta
    (96, 41, 184, 219),    # Bright Cyan
    (97, 255, 255, 255),   # Bright White
)


@dataclass(frozen=True)
class TerminalCapabilities:
    """Resolved terminal rendering capabilities & degradation profile."""

    color_mode: ColorMode = "truecolor"
    glyph_mode: GlyphMode = "braille"
    unicode_borders: bool = True
    sync_output: bool = True


_ACTIVE_CAPABILITIES = TerminalCapabilities()


def get_active_capabilities() -> TerminalCapabilities:
    """Return the active `TerminalCapabilities` profile."""
    return _ACTIVE_CAPABILITIES


def set_active_capabilities(caps: TerminalCapabilities) -> TerminalCapabilities:
    """Set the active `TerminalCapabilities` profile and return it."""
    global _ACTIVE_CAPABILITIES
    _ACTIVE_CAPABILITIES = caps
    return _ACTIVE_CAPABILITIES


def detect_terminal_capabilities(env: Mapping[str, str] | None = None) -> TerminalCapabilities:
    """Detect terminal capabilities from environment variables (`NO_COLOR`, `COLORTERM`, `TERM`, `LANG`)."""
    environ = os.environ if env is None else env
    term = (environ.get("TERM") or "").strip().lower()
    colorterm = (environ.get("COLORTERM") or "").strip().lower()
    lang = (environ.get("LC_ALL") or environ.get("LC_CTYPE") or environ.get("LANG") or "").strip().lower()

    if term == "dumb":
        base = TerminalCapabilities(
            color_mode="mono",
            glyph_mode="ascii",
            unicode_borders=False,
            sync_output=False,
        )
    else:
        has_utf8 = ("utf-8" in lang or "utf8" in lang) or (os.name == "nt" and not lang)
        if environ.get("NO_COLOR"):
            c_mode: ColorMode = "mono"
        elif colorterm in ("truecolor", "24bit") or environ.get("WT_SESSION") or (
            (environ.get("TERM_PROGRAM") or "").lower() in ("wezterm", "iterm.app", "vscode", "ghostty", "kitty")
        ):
            c_mode = "truecolor"
        elif "256color" in term:
            c_mode = "ansi256"
        elif term and term not in ("unknown",):
            c_mode = "ansi16"
        else:
            c_mode = "truecolor"

        g_mode: GlyphMode = "braille" if has_utf8 else "ascii"
        base = TerminalCapabilities(
            color_mode=c_mode,
            glyph_mode=g_mode,
            unicode_borders=has_utf8,
            sync_output=True,
        )

    # Explicit `TANUKURA_*` overrides win cleanly
    color_ovr = (environ.get("TANUKURA_COLOR_MODE") or "").strip().lower()
    if color_ovr in ("truecolor", "24bit"):
        base = replace(base, color_mode="truecolor")
    elif color_ovr in ("ansi256", "256"):
        base = replace(base, color_mode="ansi256")
    elif color_ovr in ("ansi16", "16"):
        base = replace(base, color_mode="ansi16")
    elif color_ovr in ("mono", "none", "0"):
        base = replace(base, color_mode="mono")

    glyph_ovr = (environ.get("TANUKURA_GLYPH_MODE") or "").strip().lower()
    if glyph_ovr in ("braille", "block", "ascii"):
        base = replace(base, glyph_mode=glyph_ovr)  # type: ignore[arg-type]

    ascii_ovr = (environ.get("TANUKURA_ASCII_BORDERS") or "").strip().lower()
    if ascii_ovr in ("1", "true", "yes", "on"):
        base = replace(base, unicode_borders=False)
    elif ascii_ovr in ("0", "false", "no", "off"):
        base = replace(base, unicode_borders=True)

    return base


def rgb_to_ansi256(r: int, g: int, b: int) -> int:
    """Map 24-bit `(r, g, b)` to the closest xterm-256 palette index (`16..255`)."""
    ri = min(range(6), key=lambda idx: abs(r - _CUBE_LEVELS[idx]))
    gi = min(range(6), key=lambda idx: abs(g - _CUBE_LEVELS[idx]))
    bi = min(range(6), key=lambda idx: abs(b - _CUBE_LEVELS[idx]))
    cr, cg, cb = _CUBE_LEVELS[ri], _CUBE_LEVELS[gi], _CUBE_LEVELS[bi]
    cube_dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
    cube_idx = 16 + 36 * ri + 6 * gi + bi

    avg = (r + g + b) // 3
    if avg < 8:
        gray_step = 0
    elif avg > 238:
        gray_step = 23
    else:
        gray_step = max(0, min(23, int(round((avg - 8) / 10.0))))
    gv = 8 + 10 * gray_step
    gray_dist = (r - gv) ** 2 + (g - gv) ** 2 + (b - gv) ** 2
    if gray_dist < cube_dist:
        return 232 + gray_step
    return cube_idx


def rgb_to_ansi16_sgr(r: int, g: int, b: int) -> int:
    """Map 24-bit `(r, g, b)` to the closest standard 16-color foreground SGR code (`30..37`, `90..97`)."""
    best_sgr = 37
    best_dist = 10**9
    for sgr, pr, pg, pb in _ANSI16_PALETTE:
        d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if d < best_dist:
            best_dist = d
            best_sgr = sgr
    return best_sgr


def sgr_fg_for_hex(hex_color: str, caps: TerminalCapabilities | None = None) -> str:
    """Convert `#RRGGBB` to the appropriate ANSI SGR foreground sequence for `caps`."""
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        return ""
    profile = _ACTIVE_CAPABILITIES if caps is None else caps
    mode = profile.color_mode
    if mode == "mono":
        return ""
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    if mode == "truecolor":
        return f"\x1b[38;2;{r};{g};{b}m"
    if mode == "ansi256":
        return f"\x1b[38;5;{rgb_to_ansi256(r, g, b)}m"
    return f"\x1b[{rgb_to_ansi16_sgr(r, g, b)}m"


def resolve_look_for_capabilities(
    look: LookStyleSpec,
    caps: TerminalCapabilities | None = None,
) -> LookStyleSpec:
    """Return `look` unchanged on Unicode terminals, or an ASCII-border equivalent when `unicode_borders=False`."""
    profile = _ACTIVE_CAPABILITIES if caps is None else caps
    if profile.unicode_borders:
        return look
    return LookStyleSpec(
        id=look.id,
        name=look.name,
        kanji=look.kanji if profile.glyph_mode != "ascii" else "##",
        subtitle=look.subtitle,
        tl="+",
        tr="+",
        bl="+",
        br="+",
        horiz="-" if look.id in ("bento", "shoji") else "=",
        vert="|",
        mid_l="+",
        mid_r="+",
        inactive_tl="+",
        inactive_tr="+",
        inactive_bl="+",
        inactive_br="+",
        inactive_horiz="-",
        inactive_vert="|",
        rule_horiz="-" if look.id in ("bento", "shoji") else "=",
        rule_top_t="+",
        rule_bot_t="+",
        rule_divider="|",
        pill_open="[",
        pill_close="]",
        pointer="> ",
    )
