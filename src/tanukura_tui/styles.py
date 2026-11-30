"""Architectural Look / Frame Styles (`bento`, `urushi`, `wagara`, `shoji`) for `tanukura-tui`.

Look Styles control *structural geometry & joinery* independently of:
1. Color Themes (`urushi-vermilion`, `kinpaku-gold`, `aizome-indigo`, ...)
2. Background Braille Patterns (`seigaiha`, `asanoha`, `shippo`, `kikko`, `kagome`, `muji`)
3. Procedural Canvas Animations & Intensities
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LookStyleSpec:
    """Structural box-drawing, divider, and toggle-pill geometry for a TUI Look Mode."""

    id: str
    name: str
    kanji: str
    subtitle: str
    # Active container / showcase card corners & edges
    tl: str
    tr: str
    bl: str
    br: str
    horiz: str
    vert: str
    mid_l: str
    mid_r: str
    # Inactive left-pane container corners & edges
    inactive_tl: str
    inactive_tr: str
    inactive_bl: str
    inactive_br: str
    inactive_horiz: str
    inactive_vert: str
    # Full-screen structural T-junction frame (`───┬───`, `│`, `───┴───`)
    rule_horiz: str
    rule_top_t: str
    rule_bot_t: str
    rule_divider: str
    # Toggle pill brackets (`[● ON ]`, `▐● ON ▌`, `{● ON }`, `(● ON )`) & active row pointer
    pill_open: str
    pill_close: str
    pointer: str


DEFAULT_LOOK_STYLE_ID = "bento"

LOOK_STYLES: dict[str, LookStyleSpec] = {
    "bento": LookStyleSpec(
        id="bento",
        name="Bento · Modern Compartments",
        kanji="弁当",
        subtitle="Rounded Bento compartments & connected single-line T-rules (Default)",
        tl="╭",
        tr="╮",
        bl="╰",
        br="╯",
        horiz="─",
        vert="│",
        mid_l="├",
        mid_r="┤",
        inactive_tl="╭",
        inactive_tr="╮",
        inactive_bl="╰",
        inactive_br="╯",
        inactive_horiz="─",
        inactive_vert="│",
        rule_horiz="─",
        rule_top_t="┬",
        rule_bot_t="┴",
        rule_divider="│",
        pill_open="[",
        pill_close="]",
        pointer="> ",
    ),
    "urushi": LookStyleSpec(
        id="urushi",
        name="Urushi · Heavy Lacquerware",
        kanji="漆器",
        subtitle="Bold heavy-bevel lacquer borders, thick structural beams & seal blocks",
        tl="┏",
        tr="┓",
        bl="┗",
        br="┛",
        horiz="━",
        vert="┃",
        mid_l="┣",
        mid_r="┫",
        inactive_tl="┌",
        inactive_tr="┐",
        inactive_bl="└",
        inactive_br="┘",
        inactive_horiz="─",
        inactive_vert="│",
        rule_horiz="━",
        rule_top_t="┳",
        rule_bot_t="┻",
        rule_divider="┃",
        pill_open="▐",
        pill_close="▌",
        pointer="▸ ",
    ),
    "wagara": LookStyleSpec(
        id="wagara",
        name="Wagara · Kumiko Double-Rail",
        kanji="組子",
        subtitle="Ornate double-lined kumiko woodwork joinery & lattice rails",
        tl="╔",
        tr="╗",
        bl="╚",
        br="╝",
        horiz="═",
        vert="║",
        mid_l="╠",
        mid_r="╣",
        inactive_tl="┌",
        inactive_tr="┐",
        inactive_bl="└",
        inactive_br="┘",
        inactive_horiz="─",
        inactive_vert="│",
        rule_horiz="═",
        rule_top_t="╦",
        rule_bot_t="╩",
        rule_divider="║",
        pill_open="{",
        pill_close="}",
        pointer="◆ ",
    ),
    "shoji": LookStyleSpec(
        id="shoji",
        name="Shōji · Hairline Screen",
        kanji="障子",
        subtitle="Airy mitered shōji paper-screen hairlines & dashed structural rails",
        tl="┌",
        tr="┐",
        bl="└",
        br="┘",
        horiz="─",
        vert="│",
        mid_l="├",
        mid_r="┤",
        inactive_tl="┌",
        inactive_tr="┐",
        inactive_bl="└",
        inactive_br="┘",
        inactive_horiz="┄",
        inactive_vert="┆",
        rule_horiz="┄",
        rule_top_t="┬",
        rule_bot_t="┴",
        rule_divider="┆",
        pill_open="(",
        pill_close=")",
        pointer="› ",
    ),
}

LOOK_STYLE_ORDER: tuple[str, ...] = ("bento", "urushi", "wagara", "shoji")

#: Accepted `look_style` spellings that resolve to a canonical look style. `seigaiha` (wave pattern)
#: is a traditional pattern, so it rides the `wagara` rule set rather than introducing a fifth style.
LOOK_STYLE_ALIASES: dict[str, str] = {"seigaiha": "wagara"}


def resolve_look_style(value: str) -> str:
    """Canonicalise a `look_style` value (aliases included); returns the input when unknown."""
    val = value.strip().lower()
    return LOOK_STYLE_ALIASES.get(val, val)
