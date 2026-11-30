"""Japanese loading motifs for the Bento chat footer: shuriken, katana, sakura.

Every spinner is a pure function of `tick`, so a frame can be rendered, tested and
compared without a terminal. Ticks are counted on the wall clock (`tick_at`) rather
than per repaint, so a motif spins at the same speed however often the screen paints.
`shuriken` (手裏剣) is the default a fresh install gets.
"""

from __future__ import annotations

from dataclasses import dataclass

from tanukura_tui.ui import ANSI_RESET, fg_hex, get_active_theme

__all__ = [
    "ALIASES",
    "DEFAULT_SPINNER",
    "KATANA",
    "SAKURA",
    "SHURIKEN",
    "SPINNERS",
    "SPINNER_FPS",
    "SpinnerSpec",
    "resolve_spinner",
    "spinner_frame",
    "spinner_frame_at",
    "spinner_names",
]

DEFAULT_SPINNER = "shuriken"

SPINNER_FPS = 30.0
"""Ticks per second — one tick per frame at the 30 fps the Bento screens paint at."""


@dataclass(frozen=True)
class SpinnerSpec:
    """One animated motif: a cycle of frames, each held for `ticks_per_frame` ticks."""

    name: str
    label: str
    frames: tuple[str, ...]
    ticks_per_frame: int = 4
    role: str = "focus"
    """Theme role used for the motif's colour: `focus`, `primary`, `secondary`, `action`."""

    @property
    def cycle_ticks(self) -> int:
        """Ticks for one full revolution, so callers can tell how fast it spins."""
        return max(1, self.ticks_per_frame) * len(self.frames)

    def frame_at(self, tick: int) -> str:
        """The bare glyph for `tick` (no colour, no padding)."""
        step = tick // max(1, self.ticks_per_frame)
        return self.frames[step % len(self.frames)]

    def tick_at(self, ts: float, epoch: float = 0.0) -> int:
        """The tick index for a wall-clock `ts`, counted from `epoch`.

        Counting ticks on the clock keeps the motif spinning at `SPINNER_FPS` no matter how
        often the screen repaints; counting repaints makes it crawl whenever frames are rare.
        """
        return int(max(0.0, ts - epoch) * SPINNER_FPS)


SHURIKEN = SpinnerSpec(
    name="shuriken",
    label="手裏剣",
    frames=("─✦─", "╱✦╲", "│✦│", "╲✦╱"),
    ticks_per_frame=5,
    role="focus",
)

KATANA = SpinnerSpec(
    name="katana",
    label="刀",
    frames=("╪", "╪━", "╪━━", "╪━━━", "╪━━━━", "╪━━━", "╪━━", "╪━"),
    ticks_per_frame=2,
    role="primary",
)

SAKURA = SpinnerSpec(
    name="sakura",
    label="桜",
    frames=("❀", "✿", "❁", "✾", "✽", "✺", "✻", "✼"),
    ticks_per_frame=3,
    role="secondary",
)

SPINNERS: dict[str, SpinnerSpec] = {spec.name: spec for spec in (SHURIKEN, KATANA, SAKURA)}

ALIASES: dict[str, str] = {
    "手裏剣": "shuriken",
    "ninja": "shuriken",
    "star": "shuriken",
    "stars": "shuriken",
    "刀": "katana",
    "sword": "katana",
    "blade": "katana",
    "桜": "sakura",
    "cherry": "sakura",
    "blossom": "sakura",
    "petals": "sakura",
}


def spinner_names() -> tuple[str, ...]:
    """The spinner names a config can pick from, default first."""
    return tuple(SPINNERS)


def resolve_spinner(name: str | None) -> SpinnerSpec:
    """Look up a spinner by name, Japanese label or English alias; unknown names fall back."""
    key = (name or DEFAULT_SPINNER).strip().lower()
    return SPINNERS.get(key) or SPINNERS[ALIASES.get(key, DEFAULT_SPINNER)]


def spinner_frame(spec: SpinnerSpec | str | None, tick: int) -> str:
    """The coloured glyph for `tick`, sized to the motif's own width (1–5 cells)."""
    resolved = spec if isinstance(spec, SpinnerSpec) else resolve_spinner(spec)
    theme = get_active_theme()
    colour = fg_hex(getattr(theme, resolved.role, theme.primary))
    return f"{colour}{resolved.frame_at(tick)}{ANSI_RESET}"


def spinner_frame_at(spec: SpinnerSpec | str | None, ts: float, epoch: float = 0.0) -> str:
    """The coloured glyph for a wall-clock `ts`, counted from `epoch`."""
    resolved = spec if isinstance(spec, SpinnerSpec) else resolve_spinner(spec)
    return spinner_frame(resolved, resolved.tick_at(ts, epoch))
