"""The collapsible right-hand drawer of the Bento chat screen.

It holds whatever the caller wants graphed — GPUs, remote sparks, tokens — and stays
inside a sane band: 33% of the width by default, never under 20% nor over 50%.

Its chords are chords on purpose: `ctrl+d` opens and closes it, `alt+←`/`alt+→` narrow and
widen it. Plain `+`/`-` would be typed into the prompt before any screen saw them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = [
    "DRAWER_DEFAULT_RATIO",
    "DRAWER_MAX_RATIO",
    "DRAWER_MIN_COLUMNS",
    "DRAWER_MIN_RATIO",
    "DRAWER_NARROW_KEY",
    "DRAWER_NARROW_KEYS",
    "DRAWER_STEP",
    "DRAWER_TOGGLE_KEY",
    "DRAWER_WIDEN_KEY",
    "DRAWER_WIDEN_KEYS",
    "Drawer",
    "clamp_ratio",
    "drawer_key",
    "key_label",
]

DRAWER_DEFAULT_RATIO = 0.33
DRAWER_MIN_RATIO = 0.20
DRAWER_MAX_RATIO = 0.50
DRAWER_STEP = 0.05
DRAWER_MIN_COLUMNS = 12
"""Narrowest the drawer may get, so a graph still has room to be a graph."""

DRAWER_TOGGLE_KEY = "ctrl-d"
DRAWER_WIDEN_KEYS: tuple[str, ...] = ("alt-left", "alt-,")
DRAWER_NARROW_KEYS: tuple[str, ...] = ("alt-right", "alt-.")
"""The drawer sits on the right, so moving the divider left (`alt+←`) gives it more room.

`alt+←`/`alt+→` where the terminal reports modified arrows, `alt+,`/`alt+.` where it does not —
the comma is left of the full stop, so the pair reads the same way on a keyboard.
"""

DRAWER_WIDEN_KEY = DRAWER_WIDEN_KEYS[0]
DRAWER_NARROW_KEY = DRAWER_NARROW_KEYS[0]

_KEY_LABELS: dict[str, str] = {DRAWER_WIDEN_KEY: "alt←", DRAWER_NARROW_KEY: "alt→"}
"""Arrows have a glyph; every other chord is its key name with a `+` in place of the dash."""


def key_label(key: str) -> str:
    """A key name spelled the way the drawer writes it: `ctrl-d` → `ctrl+d`, `alt-left` → `alt←`."""
    return _KEY_LABELS.get(key, key.replace("-", "+"))

_TAB_CLOSED = "◧"
_TAB_OPEN = "◨"


def clamp_ratio(ratio: float) -> float:
    """Hold a width ratio inside the drawer's band."""
    return round(min(DRAWER_MAX_RATIO, max(DRAWER_MIN_RATIO, float(ratio))), 4)


@dataclass
class Drawer:
    """Width and visibility of the right-hand drawer."""

    ratio: float = DRAWER_DEFAULT_RATIO
    visible: bool = True

    def __post_init__(self) -> None:
        self.ratio = clamp_ratio(self.ratio)

    # -- state ---------------------------------------------------------------

    def toggle(self) -> bool:
        """Flip the drawer open/closed and report the new visibility."""
        self.visible = not self.visible
        return self.visible

    def open(self) -> None:
        self.visible = True

    def close(self) -> None:
        self.visible = False

    def widen(self) -> float:
        """Grow by one step, capped at 50%; opening it if it was closed."""
        self.visible = True
        self.ratio = clamp_ratio(self.ratio + DRAWER_STEP)
        return self.ratio

    def narrow(self) -> float:
        """Shrink by one step, floored at 20%; opening it if it was closed."""
        self.visible = True
        self.ratio = clamp_ratio(self.ratio - DRAWER_STEP)
        return self.ratio

    # -- geometry ------------------------------------------------------------

    def columns(self, total_width: int) -> int:
        """Columns the drawer takes at `total_width`, or 0 while it is closed."""
        if not self.visible:
            return 0
        total = max(1, int(total_width))
        narrowest = max(DRAWER_MIN_COLUMNS, math.ceil(total * DRAWER_MIN_RATIO))
        widest = max(narrowest, math.floor(total * DRAWER_MAX_RATIO))
        wanted = round(total * self.ratio)
        return max(narrowest, min(widest, wanted))

    @property
    def percent(self) -> int:
        """The ratio as a whole percentage, for the footer hint."""
        return int(round(self.ratio * 100))

    @property
    def tab(self) -> str:
        """The little tab that pokes out of the right edge."""
        return _TAB_OPEN if self.visible else _TAB_CLOSED

    def hint(self) -> str:
        """Status-row wording: the chord that opens it, then the drawer's state."""
        state = f"{self.percent}%" if self.visible else "closed"
        return f"{key_label(DRAWER_TOGGLE_KEY)} drawer {state}"

    def key_parts(self) -> tuple[str, ...]:
        """The drawer's own chords, one per part, so a narrow column can shed whole items."""
        return (f"{key_label(DRAWER_TOGGLE_KEY)} drawer", "alt←/→ width")

    def key_hint(self) -> str:
        """The chord list the drawer shows along its own bottom row."""
        return " · ".join(self.key_parts())


def drawer_key(drawer: Drawer, key: str) -> bool:
    """Apply a drawer chord; report whether `key` was one."""
    if key == DRAWER_TOGGLE_KEY:
        drawer.toggle()
        return True
    if key in DRAWER_WIDEN_KEYS:
        drawer.widen()
        return True
    if key in DRAWER_NARROW_KEYS:
        drawer.narrow()
        return True
    return False
