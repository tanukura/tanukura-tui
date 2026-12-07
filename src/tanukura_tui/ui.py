"""Canonical Tanukura · Bento TUI visual standard: dynamic themes, Wagara canvas, structural rules & WCWidth boxes."""

from __future__ import annotations

import math
import random
import re
import textwrap
import time
import unicodedata
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache
from typing import Any

from tanukura_tui.capabilities import (
    get_active_capabilities,
    resolve_look_for_capabilities,
    sgr_fg_for_hex,
)
from tanukura_tui.styles import (
    DEFAULT_LOOK_STYLE_ID,
    LOOK_STYLE_ORDER,
    LOOK_STYLES,
    LookStyleSpec,
)
from tanukura_tui.themes import (
    BUILTIN_THEMES,
    DEFAULT_BACKGROUND_ID,
    DEFAULT_THEME_ID,
    WAGARA_BACKGROUNDS,
    BentoTheme,
    WagaraBackgroundSpec,
    asanoha_cell_facet_meta,
    kikko_cell_hex_meta,
    seigaiha_cell_horizon_meta,
    wagara_glyph_for_style,
    wcag_contrast_on_black,
)
from tanukura_tui.version import TANUKURA_TUI_FOOTER_LABEL

# ---------------------------------------------------------------------------
# Default Brand Constants (preserved for backwards-compatibility & default theme)
# ---------------------------------------------------------------------------

TANUKURA_RED = "#E03E26"             # Default Hanko seal vermilion (`urushi-vermilion`)
TANUKURA_CREAM = "#F4E3C1"           # Default warm torinoko washi cream
STATUS_GREEN = "#34D399"             # Emerald 400 — ON & healthy
STATUS_YELLOW = "#FBBF24"            # Amber 400 — ON with sync/config warnings
STATUS_RED = "#EF4444"               # Red 500 — ON & broken / failing
STATUS_GREY = "#71717A"              # Zinc 500 — OFF / standby
SLOT_DISABLED = "#3A3A42"            # Dark zinc — unselected container outline & unavailable footer slot
SLOT_SEPARATOR = "#3F3F46"           # Fixed separator dot between footer slots

ICON_BLUE = "#60A5FA"                # Default action blue
ICON_ORANGE = "#FB923C"              # Default persimmon preset accent
ICON_PURPLE = "#A78BFA"              # Violet 400 — secondary accent
ICON_CYAN = "#22D3EE"                # Default focus cyan
BORDER_ZINC = "#52525B"              # Card border neutral zinc
TEXT_SECONDARY = "#A1A1AA"           # Secondary label copy
KEYCAP_COLOR = "#F4E3C1"             # Default keycap cream

CANVAS_CIRCLE_GREY = "#23232A"       # Default open-space Wagara shade
CANVAS_CIRCLE_MID = "#19191F"        # Default 2-cell transition shade
CANVAS_CIRCLE_NEAR_BLACK = "#111115" # Default 1-char near-black halo

LEFT_BENTO_MARGIN = 4                # Default symmetric left/right column margin around Bentos
CONTAINER_INNER_CELLS = 24           # Exact width of "Cartridge · Mesh Marshal" (24 cells)
MARQUEE_GAP = "   "                  # Seamless 3-space separator for continuous wraparound scroll
MARQUEE_STEP_SEC = 0.18              # Smooth 180ms per-character continuous ticker cadence

# Active runtime appearance state (defaults to `bento` + `urushi-vermilion` + `seigaiha`)
_ACTIVE_LOOK_ID: str = DEFAULT_LOOK_STYLE_ID
_ACTIVE_THEME: BentoTheme = BUILTIN_THEMES[DEFAULT_THEME_ID]
_ACTIVE_BACKGROUND_ID: str = DEFAULT_BACKGROUND_ID
_FOOTER_VERSION_TEXT: str = TANUKURA_TUI_FOOTER_LABEL
_REFLECTIVE_SURFACE_ENABLED: bool = False
_EXTENDED_EDGE_FADE_ENABLED: bool = False
_ACRYLIC_MATERIAL_ENABLED: bool = False
DEFAULT_ACRYLIC_OPACITY: int = 85
ACRYLIC_OPACITY_ORDER: tuple[int, ...] = (50, 65, 75, 85, 95)
_ACRYLIC_OPACITY: int = DEFAULT_ACRYLIC_OPACITY

DEFAULT_BENTO_SPACING: str = "normal"
BENTO_SPACING_ORDER: tuple[str, ...] = ("compact", "normal", "relaxed", "airy")
BENTO_SPACING_SPECS: dict[str, dict[str, Any]] = {
    "compact": {"label": "Compact", "h_gap": 1, "v_gap": 1, "hint": "tight 1-col / 1-row Bento gap"},
    "normal": {"label": "Normal", "h_gap": 2, "v_gap": 0, "hint": "standard 2-col Bento spacing (Default)"},
    "relaxed": {"label": "Relaxed", "h_gap": 4, "v_gap": 3, "hint": "roomy 4-col / 3-row Bento gap"},
    "airy": {"label": "Airy", "h_gap": 6, "v_gap": 4, "hint": "wide 6-col / 4-row gallery gap"},
}
_BENTO_SPACING: str = DEFAULT_BENTO_SPACING

DEFAULT_TENSOR_BENTO_ORDER: tuple[str, ...] = (
    "devices",
    "cart_throughput",
    "utilization",
    "latency",
    "power_health",
    "system_storage",
    "usage_cost",
)
TENSOR_BENTO_SPECS: dict[str, tuple[str, str]] = {
    "devices": ("器", "DEVICES & GPUS"),
    "cart_throughput": ("流", "CART THROUGHPUT"),
    "utilization": ("波", "UTILIZATION"),
    "latency": ("速", "LATENCY & QUEUE"),
    "power_health": ("熱", "POWER & HEALTH"),
    "system_storage": ("盤", "SYSTEM & STORAGE"),
    "usage_cost": ("金", "USAGE & COST"),
}
_TENSOR_BENTO_ORDER: list[str] = list(DEFAULT_TENSOR_BENTO_ORDER)
_TENSOR_BENTO_ENABLED: dict[str, bool] = {bid: True for bid in DEFAULT_TENSOR_BENTO_ORDER}
_TENSOR_LEGEND_ENABLED: bool = True
_TENSOR_LEGEND_VISIBLE: bool = True


def _build_braille_vflip_lut() -> tuple[str, ...]:
    """Precompute O(1) vertical dot-mirror lookup table for Unicode Braille (`U+2800..U+28FF`)."""
    out: list[str] = []
    for mask in range(256):
        flipped = 0
        if mask & 0x01:
            flipped |= 0x40
        if mask & 0x02:
            flipped |= 0x04
        if mask & 0x04:
            flipped |= 0x02
        if mask & 0x40:
            flipped |= 0x01
        if mask & 0x08:
            flipped |= 0x80
        if mask & 0x10:
            flipped |= 0x20
        if mask & 0x20:
            flipped |= 0x10
        if mask & 0x80:
            flipped |= 0x08
        out.append(chr(0x2800 + flipped))
    return tuple(out)


_BRAILLE_VFLIP_LUT: tuple[str, ...] = _build_braille_vflip_lut()


def flip_braille_vertical(ch: str) -> str:
    """Vertically mirror a 2x4 Unicode Braille glyph across the horizontal axis."""
    if len(ch) == 1:
        code = ord(ch)
        if 0x2800 <= code <= 0x28FF:
            return _BRAILLE_VFLIP_LUT[code - 0x2800]
    return ch


def compute_pane_gutter(usable_cols: int) -> int:
    """Return symmetric horizontal column margin used on left edge, before `│`, and after `│`."""
    if usable_cols >= 145:
        return 5
    if usable_cols >= 105:
        return 4
    if usable_cols >= 80:
        return 3
    return 0


def pane_divider(usable_cols: int, *, gutter: int | None = None) -> str:
    """The vertical rule between two panes, `gutter` blank cells on either side of it.

    `join_two_columns` and the Code Puppy takeover both draw that seam, so the glyph, its
    colour and the margin around it are decided here once.
    """
    look = get_active_look_style()
    thm = get_active_theme()
    g = compute_pane_gutter(usable_cols) if gutter is None else max(1, gutter)
    return f"{' ' * g}{fg_hex(thm.primary)}{look.rule_divider}{ANSI_RESET}{' ' * g}"


# ---------------------------------------------------------------------------
# Seigaiha Single-Horizon Ocean Wave & Selection Red-Pulse Animator
# ---------------------------------------------------------------------------

# 4-ring Ocean Blue palette (inner ring 0 -> outer crest ring 3)
_OCEAN_WAVE_BLUE_RINGS: tuple[tuple[int, int, int], ...] = (
    (29, 78, 216),    # Ring 0 (inner): Deep Ai-Umi Indigo (#1D4ED8)
    (37, 99, 235),    # Ring 1: Pacific Royal Blue (#2563EB)
    (14, 165, 233),   # Ring 2: Cerulean Swell (#0EA5E9)
    (56, 189, 248),   # Ring 3 (outer arch): Sky Foam Crest (#38BDF8)
)

# 4-ring Selection Pulse Vermilion Red palette (inner ring 0 -> outer crest ring 3)
_SELECTION_RED_RINGS: tuple[tuple[int, int, int], ...] = (
    (153, 27, 27),    # Ring 0 (inner): Deep Urushi Crimson (#991B1B)
    (220, 38, 38),    # Ring 1: Hanko Vermilion (#DC2626)
    (239, 68, 68),    # Ring 2: Bright Shu-Aka Red (#EF4444)
    (248, 113, 113),  # Ring 3 (outer arch): Warm Coral Crest (#F87171)
)


# Prismatic Diamond Dispersion palette for Asanoha (looking through a cut diamond!)
_DIAMOND_PRISM_SPECTRUM: tuple[tuple[int, int, int], ...] = (
    (241, 245, 249),  # Brilliant Diamond White Flash (#F1F5F9)
    (125, 211, 252),  # Ice Sapphire Dispersion (#7DD3FC)
    (45, 212, 191),   # Aquamarine Caustic (#2DD4BF)
    (253, 224, 71),   # Champagne Canary Fire (#FDE047)
    (196, 181, 253),  # Violet Prism Edge (#C4B5FD)
    (249, 168, 212),  # Rose Quartz Spark (#F9A8D4)
)

# Zen Pond Raindrop Ripple & Wave-Interference palettes for Shippō
DEFAULT_WAVE_COUNT = 2
WAVE_COUNT_ORDER: tuple[int, ...] = (1, 2, 3, 4)

DEFAULT_RAIN_INTENSITY = "sprinkles"
RAIN_INTENSITY_ORDER: tuple[str, ...] = ("mist", "sprinkles", "shower", "storm", "downpour")

SHIPPO_RAIN_LEVELS: dict[str, dict[str, Any]] = {
    "mist": {
        "id": "mist",
        "kanji": "霧雨",
        "label": "Fine Mist",
        "spawn_per_sec": 0.9,
        "initial_drops": 2,
        "max_drops": 5,
        "heat": 0.0,
    },
    "sprinkles": {
        "id": "sprinkles",
        "kanji": "小雨",
        "label": "Light Sprinkles",
        "spawn_per_sec": 2.3,
        "initial_drops": 5,
        "max_drops": 10,
        "heat": 0.0,
    },
    "shower": {
        "id": "shower",
        "kanji": "時雨",
        "label": "Steady Shower",
        "spawn_per_sec": 5.2,
        "initial_drops": 9,
        "max_drops": 17,
        "heat": 0.16,
    },
    "storm": {
        "id": "storm",
        "kanji": "夕立",
        "label": "Heavy Storm",
        "spawn_per_sec": 10.0,
        "initial_drops": 15,
        "max_drops": 26,
        "heat": 0.55,
    },
    "downpour": {
        "id": "downpour",
        "kanji": "豪雨",
        "label": "Downpour",
        "spawn_per_sec": 18.5,
        "initial_drops": 24,
        "max_drops": 38,
        "heat": 1.0,
    },
}

_SHIPPO_RAINDROP_RINGS: tuple[tuple[int, int, int], ...] = (
    (224, 242, 254),  # Calm droplet splash glint (#E0F2FE)
    (56, 189, 248),   # Primary ripple crest (#38BDF8)
    (45, 212, 191),   # Secondary jade harmonic (#2DD4BF)
    (37, 99, 235),    # Deep pond trough edge (#2563EB)
    (186, 230, 253),  # Constructive wave-collision foam (#BAE6FD)
)
_DOWNPOUR_DROP_CORE = (254, 202, 202)  # White-hot crimson droplet core (#FECACA)
_DOWNPOUR_DROP_RED = (239, 68, 68)     # Intense downpour droplet red (#EF4444)
_DOWNPOUR_WAVE_RED = (224, 62, 38)     # Intense downpour colliding crest (#E03E26)

# 16×16 calligraphy bitmap of `狸` (犭 + 里) projected as an expanding water-pattern crest on Shippō raindrops.
_TANUKI_KANJI_MASK: tuple[str, ...] = (
    "................",
    "....#...#######.",
    "..#.#...#..#..#.",
    ".#..#...#..#..#.",
    "#...#...#######.",
    "....#...#..#..#.",
    "....#...#..#..#.",
    "...##...#..#..#.",
    "..#.#...#######.",
    ".#..#......#....",
    "#...#......#....",
    "....#...#######.",
    "....#......#....",
    "....#......#....",
    "..###.##########",
    "................",
)
_TANUKI_MASK_SIZE: int = len(_TANUKI_KANJI_MASK)
_TANUKI_PRINT_PROB: float = 0.16
_TANUKI_MAX_CONCURRENT: int = 2
_TANUKI_WATER_CREST_CALM: tuple[int, int, int] = (186, 230, 253)  # #BAE6FD pearlescent water crest
_TANUKI_WATER_CREST_WARM: tuple[int, int, int] = (248, 113, 113)  # #F87171 Tanukura vermilion crest tint

# Kintsugi Molten Gold palette for Kikkō hexagonal armor
_KIKKO_KINTSUGI_GOLD: tuple[tuple[int, int, int], tuple[int, int, int]] = (
    (253, 224, 71),   # Inner hex core: Bright Kintsugi Gold (#FDE047)
    (245, 158, 11),   # Outer hex plate: Warm Urushi Amber (#F59E0B)
)

# Hotaru Firefly & Moonlight Bamboo palette for Kagome
_KAGOME_FIREFLY_GLOW: tuple[tuple[int, int, int], tuple[int, int, int]] = (
    (163, 230, 53),   # Firefly bamboo glow (#A3E635)
    (103, 232, 249),  # Moonlight star vertex (#67E8F9)
)


def _hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        return 35, 35, 42
    return int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    clamped = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else t)
    return (
        int(round(a[0] + (b[0] - a[0]) * clamped)),
        int(round(a[1] + (b[1] - a[1]) * clamped)),
        int(round(a[2] + (b[2] - a[2]) * clamped)),
    )


class SeigaihaWaveAnimator:
    """Animates `1..4` concurrent horizontal rows (default `2`) of 4-ring Seigaiha arches left-to-right.

    Physics:
    - Each wave slot (`1..4`, default `2`) starts at a random timing offset and sweeps left-to-right across
      a randomly chosen horizon `k`, smoothly ramping in/out between base Wagara grey and 4-ring Ocean Blue.
    - **Never** assigns two waves to the same unfinished row (`horizon_k` is locked until the wave completely
      fades off the right edge).
    - Whenever a wave finishes fading out on the right edge, that slot waits an independent random interval
      in **`0.5s .. 8.0s`** (`PAUSE_MIN_SEC = 0.5`, `PAUSE_MAX_SEC = 8.0`) before launching on a fresh row.
    - Pressing `Enter` or `Space` while animation is active triggers a ~1-second Vermilion Red selection pulse.
    """

    PAUSE_MIN_SEC: float = 0.5
    PAUSE_MAX_SEC: float = 8.0
    SPEED_COLS_PER_SEC: float = 36.0
    RAMP_IN_COLS: float = 8.0
    FULL_ARCH_COLS: float = 22.0
    RAMP_OUT_COLS: float = 18.0
    TOTAL_SPAN_COLS: float = RAMP_IN_COLS + FULL_ARCH_COLS + RAMP_OUT_COLS

    PULSE_RAMP_UP_SEC: float = 0.16
    PULSE_HOLD_END_SEC: float = 0.46
    PULSE_TOTAL_SEC: float = 1.05

    def __init__(self, *, seed: int | None = None, wave_count: int = DEFAULT_WAVE_COUNT) -> None:
        self.enabled: bool = True
        self.wave_count: int = max(1, min(4, int(wave_count)))
        self._rng = random.Random(seed)
        self._style_id: str = DEFAULT_BACKGROUND_ID
        # Each Seigaiha slot: `{"horizon": int | None, "front_x": float, "next_start_ts": float, "prev_horizon": int | None}`
        self._seigaiha_slots: list[dict[str, Any]] = []
        self._last_ts: float | None = None
        self._pause_until_ts: float | None = None
        self._pulse_start_ts: float | None = None
        # Asanoha vertical diamond column cascade state
        self._asanoha_col_band: int = 2
        self._asanoha_front_y: float = 0.0
        self._asanoha_hue_seed: int = 0
        # Shippō continuous multi-raindrop wave-superposition state
        self.rain_intensity: str = DEFAULT_RAIN_INTENSITY
        # Each drop: `[cx, cy, age_sec, lifetime_sec, speed_cols_s, amp, red_jitter, tanuki_flag]`
        self._shippo_drops: list[list[float]] = []
        self._shippo_spawn_acc: float = 0.0
        self._shippo_field_w: int = 0
        self._shippo_field_h: int = 0
        self._shippo_wave_sum: list[float] = []
        self._shippo_collision: list[float] = []
        self._shippo_splash: list[float] = []
        self._shippo_tanuki: list[float] = []
        self._shippo_tanuki_seeds: dict[tuple[int, int], float] = {}
        # Kikkō continuous 1..4 concurrent kintsugi hex trails `[chain_map, pos, speed, chain_len]`
        self._kikko_streams: list[list[Any]] = []
        self._kikko_target_count: int = 2
        # Kagome continuous 1..4 concurrent bamboo firefly beams `[x0_top, dir_sign, front_y, speed]`
        self._kagome_beams: list[list[float]] = []
        self._kagome_target_count: int = 2

    def reset(self, *, seed: int | None = None) -> None:
        if seed is not None:
            self._rng = random.Random(seed)
        self._seigaiha_slots = []
        self._last_ts = None
        self._pause_until_ts = None
        self._pulse_start_ts = None
        self._shippo_drops = []
        self._shippo_spawn_acc = 0.0
        self._shippo_field_w = 0
        self._shippo_field_h = 0
        self._shippo_wave_sum = []
        self._shippo_collision = []
        self._shippo_splash = []
        self._shippo_tanuki = []
        self._shippo_tanuki_seeds = {}
        self._kikko_streams = []
        self._kagome_beams = []

    def set_wave_count(self, count: int, *, now: float | None = None) -> int:
        """Adjust concurrent Seigaiha wave row slots (`1..4`) live without resetting in-flight waves."""
        clamped = max(1, min(4, int(count)))
        self.wave_count = clamped
        if not self._seigaiha_slots:
            return clamped
        ts = (time.monotonic() if self._last_ts is None else self._last_ts) if now is None else now
        if len(self._seigaiha_slots) < clamped:
            while len(self._seigaiha_slots) < clamped:
                self._seigaiha_slots.append(
                    {
                        "horizon": None,
                        "front_x": 4.0,
                        "next_start_ts": ts + self._rng.uniform(self.PAUSE_MIN_SEC, self.PAUSE_MAX_SEC),
                        "prev_horizon": None,
                    }
                )
        elif len(self._seigaiha_slots) > clamped:
            # Prefer keeping currently visible waves when trimming down
            active = [s for s in self._seigaiha_slots if s["horizon"] is not None]
            waiting = [s for s in self._seigaiha_slots if s["horizon"] is None]
            self._seigaiha_slots = (active + waiting)[:clamped]
        return clamped

    @property
    def active_horizons(self) -> tuple[int, ...]:
        """All currently active (unfinished) Seigaiha wave horizon rows — guaranteed disjoint."""
        return tuple(int(s["horizon"]) for s in self._seigaiha_slots if s["horizon"] is not None)

    @property
    def active_horizon(self) -> int | None:
        horizons = self.active_horizons
        return horizons[0] if horizons else None

    @property
    def is_paused(self) -> bool:
        if self._style_id == "seigaiha":
            return bool(self._seigaiha_slots) and all(s["horizon"] is None for s in self._seigaiha_slots)
        return self._pause_until_ts is not None

    @property
    def pause_until_ts(self) -> float | None:
        if self._style_id == "seigaiha":
            waiting = [float(s["next_start_ts"]) for s in self._seigaiha_slots if s["horizon"] is None]
            return min(waiting) if waiting else None
        return self._pause_until_ts

    @property
    def front_x(self) -> float:
        for s in self._seigaiha_slots:
            if s["horizon"] is not None:
                return float(s["front_x"])
        return 0.0

    def trigger_selection_pulse(self, now: float | None = None) -> None:
        """Trigger quick ~1s Red wave flash on `Enter` / `Space` selection when animation is active."""
        if not self.enabled or _ACTIVE_BACKGROUND_ID == "muji":
            return
        ts = time.monotonic() if now is None else now
        self._pulse_start_ts = ts

    def red_pulse_mix(self, now: float) -> float:
        """Return `0.0..1.0` red blend factor (`0 -> 1` in 0.16s, holds to 0.46s, `1 -> 0` by 1.05s)."""
        if self._pulse_start_ts is None:
            return 0.0
        dt = now - self._pulse_start_ts
        if dt < 0.0:
            return 0.0
        if dt >= self.PULSE_TOTAL_SEC:
            self._pulse_start_ts = None
            return 0.0
        if dt < self.PULSE_RAMP_UP_SEC:
            u = dt / self.PULSE_RAMP_UP_SEC
            return 0.5 - 0.5 * math.cos(math.pi * u)
        if dt <= self.PULSE_HOLD_END_SEC:
            return 1.0
        u_down = (dt - self.PULSE_HOLD_END_SEC) / (self.PULSE_TOTAL_SEC - self.PULSE_HOLD_END_SEC)
        return 0.5 + 0.5 * math.cos(math.pi * u_down)

    def _pick_available_horizon(
        self,
        body_height: int,
        exclude_active: set[int],
        prev_horizon: int | None = None,
    ) -> int | None:
        """Pick a random horizon `k` not currently occupied by any unfinished wave."""
        max_k = max(1, body_height // 3)
        base_pool = list(range(1, max_k)) if max_k >= 3 else list(range(0, max_k + 1))
        available = [k for k in base_pool if k not in exclude_active]
        if not available:
            return None
        if len(available) > 1 and prev_horizon in available:
            available = [k for k in available if k != prev_horizon]
        return self._rng.choice(available)

    def _spawn_shippo_drop(
        self,
        width: int,
        height: int,
        *,
        initial_age: float = 0.0,
        force_tanuki: bool = False,
    ) -> list[float]:
        """Create one random raindrop `[cx, cy, age, lifetime, speed, amp, red_jitter, tanuki_flag]`."""
        active_tanuki = sum(1 for d in self._shippo_drops if len(d) >= 8 and d[7] > 0.5)
        is_tanuki = force_tanuki or (
            width >= 20
            and height >= 10
            and active_tanuki < _TANUKI_MAX_CONCURRENT
            and self._rng.random() < _TANUKI_PRINT_PROB
        )
        if is_tanuki:
            x_pad = min(8.0, max(3.0, width * 0.16))
            y_pad = min(4.0, max(1.5, height * 0.18))
            cx = self._rng.uniform(x_pad, max(x_pad + 1.0, float(width) - x_pad - 1.0))
            cy = self._rng.uniform(y_pad, max(y_pad + 1.0, float(height) - y_pad - 1.0))
            lifetime = self._rng.uniform(2.6, 3.4)
            speed = self._rng.uniform(8.8, 11.2)
            amp = self._rng.uniform(0.92, 1.15)
            red_jitter = self._rng.uniform(0.0, 1.0)
            return [cx, cy, initial_age, lifetime, speed, amp, red_jitter, 1.0]

        cx = self._rng.uniform(3.0, max(4.0, float(width - 4)))
        cy = self._rng.uniform(1.5, max(2.5, float(height - 2)))
        lifetime = self._rng.uniform(1.85, 2.85)
        speed = self._rng.uniform(11.5, 15.0)
        amp = self._rng.uniform(0.78, 1.08)
        red_jitter = self._rng.uniform(0.0, 1.0)
        return [cx, cy, initial_age, lifetime, speed, amp, red_jitter, 0.0]

    def _rebuild_shippo_wave_field(self, width: int, height: int) -> None:
        """Compute 2D capillary water-wave superposition, interference & occasional expanding `狸` water prints."""
        n = width * height
        wave_sum = [0.0] * n
        pos_sum = [0.0] * n
        pos_max = [0.0] * n
        splash = [0.0] * n
        tanuki_field = [0.0] * n
        tanuki_seeds: dict[tuple[int, int], float] = {}

        packet_len = 10.5
        lead_pad = 1.3

        for d_item in self._shippo_drops:
            cx, cy, age, lifetime, speed, amp = d_item[0], d_item[1], d_item[2], d_item[3], d_item[4], d_item[5]
            tanuki_flag = d_item[7] if len(d_item) >= 8 else 0.0
            r_front = age * speed
            # Droplet center impact splash (`age < 0.30s`)
            if age < 0.30:
                sp_fade = 1.0 - (age / 0.30)
                sx0 = max(0, int(cx - 3.0))
                sx1 = min(width - 1, int(cx + 3.0))
                sy0 = max(0, int(cy - 1.6))
                sy1 = min(height - 1, int(cy + 1.6))
                for ry in range(sy0, sy1 + 1):
                    dy2 = (float(ry) - cy) * 2.0
                    row_off = ry * width
                    for rx in range(sx0, sx1 + 1):
                        d = math.hypot(float(rx) - cx, dy2)
                        if d <= 2.6:
                            sv = sp_fade * (1.0 - d / 2.6)
                            if sv > splash[row_off + rx]:
                                splash[row_off + rx] = sv

            # Occasional `狸` crest droplet: brief shimmering `狸` seed on impact + expanding `狸` pattern print!
            if tanuki_flag > 0.5:
                if age < 0.55:
                    seed_fade = max(0.0, 1.0 - (age / 0.55))
                    sc = max(0, min(width - 2, int(round(cx))))
                    sr = max(0, min(height - 1, int(round(cy))))
                    if seed_fade > tanuki_seeds.get((sc, sr), 0.0):
                        tanuki_seeds[(sc, sr)] = seed_fade

                if 0.08 <= age < lifetime:
                    prog = age / max(0.1, lifetime)
                    fade_in = min(1.0, (age - 0.08) / 0.27)
                    fade_out = 1.0 if prog < 0.55 else max(0.0, 1.0 - (prog - 0.55) / 0.45)
                    print_env = amp * fade_in * fade_out
                    if print_env > 0.04:
                        half_r = 2.4 + age * speed * 0.58
                        tx0 = max(0, int(cx - half_r))
                        tx1 = min(width - 1, int(cx + half_r))
                        ty0 = max(0, int(cy - half_r * 0.5))
                        ty1 = min(height - 1, int(cy + half_r * 0.5))
                        inv_span = 0.5 / half_r
                        for ry in range(ty0, ty1 + 1):
                            dy2 = (float(ry) - cy) * 2.0
                            v = dy2 * inv_span + 0.5
                            if v < 0.0 or v >= 1.0:
                                continue
                            mv = int(v * _TANUKI_MASK_SIZE)
                            mask_row = _TANUKI_KANJI_MASK[mv]
                            row_off = ry * width
                            for rx in range(tx0, tx1 + 1):
                                dx = float(rx) - cx
                                u = dx * inv_span + 0.5
                                if u < 0.0 or u >= 1.0:
                                    continue
                                if mask_row[int(u * _TANUKI_MASK_SIZE)] == "#":
                                    d_c = math.hypot(dx, dy2)
                                    shimmer = 0.82 + 0.18 * math.cos(d_c * 0.85 - age * 5.5)
                                    val = min(1.0, print_env * shimmer)
                                    if val > tanuki_field[row_off + rx]:
                                        tanuki_field[row_off + rx] = val

            r_outer = r_front + lead_pad
            r_inner = max(0.0, r_front - packet_len)
            r_outer_sq = r_outer * r_outer
            r_inner_sq = r_inner * r_inner

            x0 = max(0, int(cx - r_outer - 1))
            x1 = min(width - 1, int(cx + r_outer + 1))
            y0 = max(0, int(cy - r_outer * 0.5 - 1))
            y1 = min(height - 1, int(cy + r_outer * 0.5 + 1))

            age_decay = max(0.0, 1.0 - 0.75 * (age / lifetime))
            if age_decay <= 0.02:
                continue

            for ry in range(y0, y1 + 1):
                dy_scaled = (float(ry) - cy) * 2.0
                dy_sq = dy_scaled * dy_scaled
                if dy_sq > r_outer_sq:
                    continue
                row_off = ry * width
                for rx in range(x0, x1 + 1):
                    dx = float(rx) - cx
                    d_sq = dx * dx + dy_sq
                    if d_sq > r_outer_sq or d_sq < r_inner_sq:
                        continue
                    d = math.sqrt(d_sq)
                    lag = r_front - d  # in `[-lead_pad .. +packet_len]`
                    # Smooth packet window * 2.2-cycle capillary ripple (`cos` creates crests + canceling troughs!)
                    env = math.sin(math.pi * (lag + lead_pad) / (packet_len + lead_pad))
                    radial_atten = 1.0 / math.sqrt(1.0 + 0.05 * d)
                    w_val = amp * age_decay * radial_atten * env * math.cos(lag * 1.18)

                    idx = row_off + rx
                    wave_sum[idx] += w_val
                    if w_val > 0.0:
                        pos_sum[idx] += w_val
                        if w_val > pos_max[idx]:
                            pos_max[idx] = w_val

        collision = [max(0.0, pos_sum[i] - pos_max[i]) for i in range(n)]
        self._shippo_field_w = width
        self._shippo_field_h = height
        self._shippo_wave_sum = wave_sum
        self._shippo_collision = collision
        self._shippo_splash = splash
        self._shippo_tanuki = tanuki_field
        self._shippo_tanuki_seeds = tanuki_seeds

    def shippo_tanuki_seed(self, style_id: str, col: int, row: int) -> float:
        """Return `0.0..1.0` fade strength if `(col, row)` is an active `狸` droplet impact seed."""
        if not self.enabled or style_id != "shippo":
            return 0.0
        return self._shippo_tanuki_seeds.get((col, row), 0.0)

    def _spawn_kikko_stream(self, width: int, height: int, *, initial_pos: float = 0.25) -> list[Any]:
        """Build one connected 6..9 hexagon Kintsugi seam path on a fresh part of the page."""
        max_hc = max(2, (width // 12) - 1)
        max_hr = max(2, (height // 5) - 1)
        used_starts = {next(iter(s[0].keys())) for s in self._kikko_streams if s[0]}
        hc = self._rng.randint(0, max_hc)
        hr = self._rng.randint(0, max_hr)
        for _ in range(8):
            cand = (self._rng.randint(0, max_hc), self._rng.randint(0, max_hr))
            if all(abs(cand[0] - u[0]) + abs(cand[1] - u[1]) >= 3 for u in used_starts):
                hc, hr = cand
                break

        chain_len = self._rng.randint(6, 9)
        chain_map: dict[tuple[int, int], int] = {(hc, hr): 0}
        for step_i in range(1, chain_len):
            nbrs = [
                (hc + 1, hr),
                (hc - 1, hr),
                (hc, hr + 1),
                (hc + (1 if hr % 2 else -1), hr + 1),
                (hc, hr - 1),
            ]
            valid = [n for n in nbrs if n not in chain_map and 0 <= n[0] <= max_hc and 0 <= n[1] <= max_hr]
            nxt = self._rng.choice(valid) if valid else (min(max_hc, max(0, hc + 1)), hr)
            chain_map[nxt] = step_i
            hc, hr = nxt
        speed = self._rng.uniform(2.6, 4.1)
        return [chain_map, initial_pos, speed, chain_len]

    def _spawn_kagome_beam(self, width: int, height: int, *, initial_y: float = 0.5) -> list[float]:
        """Create one diagonal ±60° woven-bamboo firefly beam on a fresh slat of the page."""
        del height
        dir_sign = float(self._rng.choice((-1, 1)))
        existing_x0 = [b[0] for b in self._kagome_beams]
        start_x = round(self._rng.uniform(6.0, max(12.0, float(width - 6))) / 6.0) * 6.0
        for _ in range(8):
            cand_x = round(self._rng.uniform(6.0, max(12.0, float(width - 6))) / 6.0) * 6.0
            if all(abs(cand_x - ex) >= 18.0 for ex in existing_x0):
                start_x = cand_x
                break
        speed = self._rng.uniform(13.0, 19.5)
        return [start_x, dir_sign, initial_y, speed]

    def _start_style_cycle(self, style_id: str, width: int, height: int, *, now: float = 0.0) -> None:
        """Initialize animation state (`1..4` staggered Seigaiha waves, or continuous loops for other Wagara)."""
        self._style_id = style_id
        self._pause_until_ts = None
        if style_id == "seigaiha":
            self._seigaiha_slots = []
            first_h = self._pick_available_horizon(height, set(), None)
            self._seigaiha_slots.append(
                {
                    "horizon": first_h,
                    "front_x": self._rng.uniform(6.0, 16.0),
                    "next_start_ts": now,
                    "prev_horizon": None,
                }
            )
            for _ in range(1, self.wave_count):
                self._seigaiha_slots.append(
                    {
                        "horizon": None,
                        "front_x": 4.0,
                        "next_start_ts": now + self._rng.uniform(self.PAUSE_MIN_SEC, self.PAUSE_MAX_SEC),
                        "prev_horizon": None,
                    }
                )
        elif style_id == "asanoha":
            max_band = max(1, width // 12)
            bands = list(range(1, max_band)) if max_band >= 3 else [0]
            self._asanoha_col_band = self._rng.choice(bands)
            self._asanoha_front_y = 2.0
            self._asanoha_hue_seed = self._rng.randint(0, 99)
        elif style_id == "shippo":
            lvl = SHIPPO_RAIN_LEVELS.get(self.rain_intensity, SHIPPO_RAIN_LEVELS[DEFAULT_RAIN_INTENSITY])
            self._shippo_drops = [
                self._spawn_shippo_drop(width, height, initial_age=self._rng.uniform(0.04, 1.55))
                for _ in range(max(1, int(lvl["initial_drops"])))
            ]
            self._shippo_spawn_acc = 0.0
            self._rebuild_shippo_wave_field(width, height)
        elif style_id == "kikko":
            self._kikko_target_count = self._rng.randint(1, 4)
            self._kikko_streams = []
            for i in range(self._kikko_target_count):
                self._kikko_streams.append(
                    self._spawn_kikko_stream(width, height, initial_pos=0.3 + i * 1.4)
                )
        elif style_id == "kagome":
            self._kagome_target_count = self._rng.randint(1, 4)
            self._kagome_beams = []
            for i in range(self._kagome_target_count):
                self._kagome_beams.append(
                    self._spawn_kagome_beam(width, height, initial_y=1.0 + i * (max(4.0, height * 0.22)))
                )

    def advance(self, now: float, width: int, height: int, *, style_id: str | None = None) -> None:
        """Advance active Wagara animation and per-slot `0.5s–8.0s` random wave timers to timestamp `now`."""
        active_style = style_id or _ACTIVE_BACKGROUND_ID
        if not self.enabled or active_style == "muji" or height <= 0 or width <= 0:
            return

        if self._style_id != active_style:
            self.reset()
            self._style_id = active_style

        if self._last_ts is None:
            self._last_ts = now
            self._start_style_cycle(active_style, width, height, now=now)
            return

        raw_dt = max(0.0, now - self._last_ts)
        self._last_ts = now

        if active_style != "seigaiha" and self._pause_until_ts is not None:
            if now >= self._pause_until_ts:
                self._start_style_cycle(active_style, width, height, now=now)
            return

        step_dt = min(0.5, raw_dt)

        if active_style == "seigaiha":
            if len(self._seigaiha_slots) != self.wave_count:
                self.set_wave_count(self.wave_count, now=now)

            # 1. Advance every active wave; once it completely exits the right edge, schedule a `0.5s..8.0s` delay
            for slot in self._seigaiha_slots:
                if slot["horizon"] is None:
                    continue
                slot["front_x"] = float(slot["front_x"]) + self.SPEED_COLS_PER_SEC * step_dt
                if float(slot["front_x"]) - self.TOTAL_SPAN_COLS >= float(width):
                    slot["prev_horizon"] = slot["horizon"]
                    slot["horizon"] = None
                    slot["next_start_ts"] = now + self._rng.uniform(self.PAUSE_MIN_SEC, self.PAUSE_MAX_SEC)

            # 2. Spawn any waiting slot whose random `0.5s..8.0s` delay has elapsed onto an unoccupied random row
            for slot in self._seigaiha_slots:
                if slot["horizon"] is not None or now < float(slot["next_start_ts"]):
                    continue
                occupied = {int(s["horizon"]) for s in self._seigaiha_slots if s["horizon"] is not None}
                picked = self._pick_available_horizon(height, occupied, slot["prev_horizon"])
                if picked is not None:
                    slot["horizon"] = picked
                    slot["front_x"] = 4.0
                else:
                    slot["next_start_ts"] = now + self._rng.uniform(self.PAUSE_MIN_SEC, min(2.0, self.PAUSE_MAX_SEC))
        elif active_style == "asanoha":
            # Vertical diamond cascade: ~14 rows/sec, trailing 16 rows behind
            self._asanoha_front_y += 14.0 * step_dt
            if self._asanoha_front_y - 18.0 >= float(height):
                self._pause_until_ts = now + self._rng.uniform(0.5, 6.0)
        elif active_style == "shippo":
            # Continuous loop — Shippō raindrops NEVER pause!
            self._pause_until_ts = None
            lvl = SHIPPO_RAIN_LEVELS.get(self.rain_intensity, SHIPPO_RAIN_LEVELS[DEFAULT_RAIN_INTENSITY])
            max_drops = int(lvl["max_drops"])
            rate = float(lvl["spawn_per_sec"])

            surviving: list[list[float]] = []
            for d_item in self._shippo_drops:
                d_item[2] += step_dt
                if d_item[2] < d_item[3]:
                    surviving.append(d_item)
            self._shippo_drops = surviving

            self._shippo_spawn_acc += rate * step_dt * self._rng.uniform(0.7, 1.35)
            while self._shippo_spawn_acc >= 1.0 and len(self._shippo_drops) < max_drops:
                self._shippo_spawn_acc -= 1.0
                self._shippo_drops.append(
                    self._spawn_shippo_drop(width, height, initial_age=self._rng.uniform(0.0, 0.06))
                )
            if not self._shippo_drops:
                self._shippo_drops.append(self._spawn_shippo_drop(width, height, initial_age=0.04))
            self._rebuild_shippo_wave_field(width, height)
        elif active_style == "kikko":
            # Continuous loop — NEVER pauses; maintains 1..4 concurrent Kintsugi hex trails across the page!
            self._pause_until_ts = None
            alive_k: list[list[Any]] = []
            for st_k in self._kikko_streams:
                st_k[1] += float(st_k[2]) * step_dt
                if st_k[1] - 3.4 < float(st_k[3]):
                    alive_k.append(st_k)
            if len(alive_k) < len(self._kikko_streams):
                self._kikko_target_count = self._rng.randint(1, 4)
            self._kikko_streams = alive_k
            while len(self._kikko_streams) < self._kikko_target_count:
                self._kikko_streams.append(self._spawn_kikko_stream(width, height, initial_pos=0.15))
        elif active_style == "kagome":
            # Continuous loop — NEVER pauses; maintains 1..4 concurrent firefly bamboo beams across the page!
            self._pause_until_ts = None
            alive_b: list[list[float]] = []
            for bm in self._kagome_beams:
                bm[2] += bm[3] * step_dt
                if bm[2] - 14.0 < float(height):
                    alive_b.append(bm)
            if len(alive_b) < len(self._kagome_beams):
                self._kagome_target_count = self._rng.randint(1, 4)
            self._kagome_beams = alive_b
            while len(self._kagome_beams) < self._kagome_target_count:
                self._kagome_beams.append(self._spawn_kagome_beam(width, height, initial_y=0.2))

    def cell_color_override(
        self,
        style_id: str,
        col: int,
        row: int,
        red_mix: float,
    ) -> tuple[float, tuple[int, int, int]] | None:
        """Return `(intensity_0_to_1, target_rgb)` for animated cell `(col, row)`, or `None` if calm."""
        if not self.enabled or (style_id != "seigaiha" and self._pause_until_ts is not None):
            return None

        if style_id == "seigaiha":
            hit = self.cell_intensity(col, row)
            if hit is None:
                return None
            inten, ring_idx, local_u = hit
            blue_rgb = _OCEAN_WAVE_BLUE_RINGS[ring_idx]
            if ring_idx == 3 and abs(local_u) < 0.42:
                blue_rgb = (125, 211, 252)
            rgb = _lerp_rgb(blue_rgb, _SELECTION_RED_RINGS[ring_idx], red_mix) if red_mix > 0.005 else blue_rgb
            return inten, rgb

        if style_id == "asanoha":
            meta = asanoha_cell_facet_meta(col, row)
            if meta is None:
                return None
            col_band, facet_seq, tier = meta
            if col_band != self._asanoha_col_band:
                return None
            # Facet-ordered phase: facet 0 (green) -> 1 (yellow) -> 2 (blue) -> 3 (red) sequentially!
            eff_y = float(row) + facet_seq * 1.65
            delta = self._asanoha_front_y - eff_y
            if delta <= 0.0 or delta >= 16.0:
                return None
            inten = (0.5 - 0.5 * math.cos(math.pi * (delta / 3.5))) if delta < 3.5 else (
                1.0 if delta < 7.5 else (0.5 + 0.5 * math.cos(math.pi * ((delta - 7.5) / 8.5)))
            )
            if inten <= 0.02:
                return None
            # Brilliant diamond flash at leading tip, dispersing through prismatic spectrum in the trail!
            if delta < 2.2:
                prism_rgb = _DIAMOND_PRISM_SPECTRUM[0]
            else:
                idx_a = (self._asanoha_hue_seed + tier + facet_seq) % (len(_DIAMOND_PRISM_SPECTRUM) - 1) + 1
                idx_b = (idx_a % (len(_DIAMOND_PRISM_SPECTRUM) - 1)) + 1
                frac = min(1.0, (delta - 2.2) / 10.0)
                prism_rgb = _lerp_rgb(_DIAMOND_PRISM_SPECTRUM[idx_a], _DIAMOND_PRISM_SPECTRUM[idx_b], frac)
            rgb = _lerp_rgb(prism_rgb, _SELECTION_RED_RINGS[min(3, facet_seq)], red_mix) if red_mix > 0.005 else prism_rgb
            return inten, rgb

        if style_id == "shippo":
            if col < 0 or row < 0 or col >= self._shippo_field_w or row >= self._shippo_field_h:
                return None
            idx = row * self._shippo_field_w + col
            sp = self._shippo_splash[idx]
            w_val = self._shippo_wave_sum[idx]
            coll = self._shippo_collision[idx]
            tk = self._shippo_tanuki[idx] if idx < len(self._shippo_tanuki) else 0.0
            lvl = SHIPPO_RAIN_LEVELS.get(self.rain_intensity, SHIPPO_RAIN_LEVELS[DEFAULT_RAIN_INTENSITY])
            heat = float(lvl["heat"])  # 0.0 on sprinkles -> 0.55 on storm -> 1.0 on downpour!

            if tk > 0.05:
                # Expanding `狸` water-pattern crest: pearlescent aqua-silver warming toward Tanukura vermilion!
                inten = min(1.0, max(tk * 0.96, sp * 1.1, w_val * 0.85))
                crest_rgb = _lerp_rgb(_TANUKI_WATER_CREST_CALM, _TANUKI_WATER_CREST_WARM, 0.28 + 0.58 * heat)
                if sp > 0.15:
                    crest_rgb = _lerp_rgb(crest_rgb, _SHIPPO_RAINDROP_RINGS[0], min(0.65, sp))
                rgb = crest_rgb
            elif sp > 0.06:
                inten = min(1.0, sp * 1.25)
                # At downpour intensity, impacting droplets blaze white-coral -> Vermilion Red!
                calm_drop = _SHIPPO_RAINDROP_RINGS[0]
                hot_drop = _lerp_rgb(_DOWNPOUR_DROP_RED, _DOWNPOUR_DROP_CORE, min(1.0, sp))
                rgb = _lerp_rgb(calm_drop, hot_drop, heat)
            elif w_val > 0.045:
                inten = min(1.0, w_val * 0.95 + coll * 0.35)
                crest_t = min(1.0, w_val)
                water_rgb = _lerp_rgb(_SHIPPO_RAINDROP_RINGS[2], _SHIPPO_RAINDROP_RINGS[1], crest_t)
                if coll > 0.06:
                    # Constructive collision between 2+ overlapping water rings!
                    foam_mix = min(1.0, coll * 1.4)
                    water_rgb = _lerp_rgb(water_rgb, _SHIPPO_RAINDROP_RINGS[4], foam_mix)
                if heat > 0.01:
                    # High rain intensity + colliding wave energy drives droplets & colliding crests Red!
                    red_drive = min(1.0, heat * (0.58 + 0.42 * crest_t) + coll * heat * 0.9)
                    hot_wave = _lerp_rgb(_DOWNPOUR_WAVE_RED, _DOWNPOUR_DROP_RED, min(1.0, coll + 0.3))
                    rgb = _lerp_rgb(water_rgb, hot_wave, red_drive)
                else:
                    rgb = water_rgb
            else:
                return None

            if red_mix > 0.005:
                rgb = _lerp_rgb(rgb, _SELECTION_RED_RINGS[2], red_mix)
            return inten, rgb

        if style_id == "kikko" and self._kikko_streams:
            k_meta = kikko_cell_hex_meta(col, row)
            if k_meta is None:
                return None
            hc, hr, ring = k_meta
            total_inten = 0.0
            hits = 0
            for chain_map, pos_f, _spd, _clen in self._kikko_streams:
                step_idx = chain_map.get((hc, hr))
                if step_idx is None:
                    continue
                delta = pos_f - (float(step_idx) + 0.32 * ring)
                if 0.0 < delta < 3.2:
                    s_int = (delta / 0.7) if delta < 0.7 else (1.0 if delta < 1.4 else max(0.0, 1.0 - (delta - 1.4) / 1.8))
                    if s_int > 0.02:
                        total_inten += s_int
                        hits += 1
            if total_inten <= 0.02:
                return None
            inten = min(1.0, total_inten)
            gold_rgb = _KIKKO_KINTSUGI_GOLD[ring]
            if hits >= 2:
                # Two Kintsugi trails meeting flare warm white-gold!
                gold_rgb = _lerp_rgb(gold_rgb, (254, 249, 195), 0.65)
            rgb = _lerp_rgb(gold_rgb, _SELECTION_RED_RINGS[2 + ring], red_mix) if red_mix > 0.005 else gold_rgb
            return inten, rgb

        if style_id == "kagome" and self._kagome_beams:
            total_inten = 0.0
            any_tip = False
            hits = 0
            for x0, d_sign, front_y, _spd in self._kagome_beams:
                beam_x = x0 + d_sign * float(row)
                perp = abs(float(col) - beam_x)
                if perp > 3.2:
                    continue
                delta_y = front_y - float(row)
                if delta_y <= -1.5 or delta_y >= 13.0:
                    continue
                along = ((delta_y + 1.5) / 3.0) if delta_y < 1.5 else max(0.0, 1.0 - (delta_y - 1.5) / 11.5)
                cross = max(0.0, 1.0 - perp / 3.4)
                b_int = along * cross
                if b_int > 0.02:
                    total_inten += b_int
                    hits += 1
                    if delta_y < 2.2 and perp < 1.4:
                        any_tip = True
            if total_inten <= 0.02:
                return None
            inten = min(1.0, total_inten)
            base_glow = _KAGOME_FIREFLY_GLOW[1 if (any_tip or hits >= 2) else 0]
            rgb = _lerp_rgb(base_glow, _SELECTION_RED_RINGS[2], red_mix) if red_mix > 0.005 else base_glow
            return inten, rgb

        return None

    def cell_intensity(self, col: int, row: int) -> tuple[float, int, float] | None:
        """If `(col, row)` belongs to any active Seigaiha wave row, return `(intensity, ring_idx, local_u)`."""
        if not self.enabled or not self._seigaiha_slots:
            return None
        meta = seigaiha_cell_horizon_meta(col, row)
        if meta is None:
            return None
        horizon_k, ring_idx, local_u = meta

        matched_front_x: float | None = None
        for slot in self._seigaiha_slots:
            if slot["horizon"] == horizon_k:
                matched_front_x = float(slot["front_x"])
                break
        if matched_front_x is None:
            return None

        delta = matched_front_x - float(col)
        if delta <= 0.0 or delta >= self.TOTAL_SPAN_COLS:
            return None

        if delta < self.RAMP_IN_COLS:
            u_in = delta / self.RAMP_IN_COLS
            inten = 0.5 - 0.5 * math.cos(math.pi * u_in)
        elif delta < self.RAMP_IN_COLS + self.FULL_ARCH_COLS:
            inten = 1.0
        else:
            u_out = (delta - self.RAMP_IN_COLS - self.FULL_ARCH_COLS) / self.RAMP_OUT_COLS
            inten = 0.5 + 0.5 * math.cos(math.pi * u_out)

        if inten <= 0.01:
            return None
        return inten, ring_idx, local_u

    def needs_live_repaint(self, now: float, style_id: str | None = None) -> bool:
        """Return `True` when a Wagara animation sweep is actively moving or a slot timer just expired."""
        st = style_id or _ACTIVE_BACKGROUND_ID
        if not self.enabled or st == "muji":
            return False
        if self._last_ts is None or self._style_id != st:
            return True
        if st == "seigaiha":
            if not self._seigaiha_slots:
                return True
            return any(
                s["horizon"] is not None or now >= float(s["next_start_ts"])
                for s in self._seigaiha_slots
            )
        if self._pause_until_ts is not None:
            return now >= self._pause_until_ts
        return True


_WAVE_ANIMATOR = SeigaihaWaveAnimator()


def get_wave_animator() -> SeigaihaWaveAnimator:
    """Return the global `SeigaihaWaveAnimator` controller."""
    return _WAVE_ANIMATOR


def is_wave_animation_enabled() -> bool:
    """Return whether Ocean Wave Horizon Animation is enabled."""
    return _WAVE_ANIMATOR.enabled


def set_wave_animation_enabled(enabled: bool) -> None:
    """Enable or disable the Wagara Canvas Animation immediately."""
    was_enabled = _WAVE_ANIMATOR.enabled
    _WAVE_ANIMATOR.enabled = bool(enabled)
    if _WAVE_ANIMATOR.enabled and not was_enabled:
        _WAVE_ANIMATOR.reset()


def is_reflective_surface_enabled() -> bool:
    """Return whether the bottom reflective lacquer-surface mirror effect is enabled."""
    return _REFLECTIVE_SURFACE_ENABLED


def set_reflective_surface_enabled(enabled: bool) -> None:
    """Enable or disable the bottom reflective surface mirror effect immediately."""
    global _REFLECTIVE_SURFACE_ENABLED
    _REFLECTIVE_SURFACE_ENABLED = bool(enabled)


def is_extended_edge_fade_enabled() -> bool:
    """Return whether the extended 4-side edge vignette fade is enabled."""
    return _EXTENDED_EDGE_FADE_ENABLED


def set_extended_edge_fade_enabled(enabled: bool) -> None:
    """Enable or disable the extended 4-side edge vignette fade immediately."""
    global _EXTENDED_EDGE_FADE_ENABLED
    _EXTENDED_EDGE_FADE_ENABLED = bool(enabled)


def is_acrylic_material_enabled() -> bool:
    """Return whether Bento boxes render with translucent frosted acrylic glass."""
    return _ACRYLIC_MATERIAL_ENABLED


def set_acrylic_material_enabled(enabled: bool) -> None:
    """Enable or disable frosted acrylic translucency behind Bento box interiors."""
    global _ACRYLIC_MATERIAL_ENABLED
    _ACRYLIC_MATERIAL_ENABLED = bool(enabled)


def get_acrylic_opacity() -> int:
    """Return active Bento acrylic opaqueness percentage (`50..95`, default `85`)."""
    return _ACRYLIC_OPACITY


def set_acrylic_opacity(opacity: int) -> int:
    """Set Bento acrylic opaqueness percentage (`0..100`, default `85`); higher = more opaque."""
    global _ACRYLIC_OPACITY
    clamped = max(0, min(100, int(opacity)))
    _ACRYLIC_OPACITY = clamped
    return clamped


def get_bento_spacing() -> str:
    """Return active Bento box spacing preset (`compact`, `normal`, `relaxed`, `airy`)."""
    return _BENTO_SPACING


def set_bento_spacing(spacing: str) -> str:
    """Set active Bento box spacing preset (`compact`, `normal`, `relaxed`, `airy`)."""
    global _BENTO_SPACING
    clean = (spacing or "").strip().lower()
    if clean not in BENTO_SPACING_SPECS:
        valid = ", ".join(BENTO_SPACING_ORDER)
        raise ValueError(f"Unknown Bento spacing {spacing!r}. Choose from: {valid}")
    _BENTO_SPACING = clean
    return clean


def get_bento_gap_cols() -> int:
    """Return active horizontal column gap between side-by-side Bento boxes."""
    return int(BENTO_SPACING_SPECS.get(_BENTO_SPACING, BENTO_SPACING_SPECS[DEFAULT_BENTO_SPACING])["h_gap"])


def get_bento_gap_rows(height: int, max_gap_rows: int = 4) -> int:
    """Return active vertical blank-row gap between stacked Bento boxes for viewport `height`."""
    if height < 6:
        return 0
    spec = BENTO_SPACING_SPECS.get(_BENTO_SPACING, BENTO_SPACING_SPECS[DEFAULT_BENTO_SPACING])
    fixed_v = int(spec["v_gap"])
    if fixed_v > 0:
        return min(max_gap_rows, fixed_v)
    return min(max_gap_rows, max(1, height // 12))


def get_tensor_bento_order() -> tuple[str, ...]:
    """Return the active display order of Bento boxes on the `TENSOR` dashboard."""
    return tuple(_TENSOR_BENTO_ORDER)


def set_tensor_bento_order(order: Sequence[str]) -> tuple[str, ...]:
    """Sanitize and set the display order of Bento boxes on the `TENSOR` dashboard."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in order:
        bid = str(raw).strip().lower()
        if bid in TENSOR_BENTO_SPECS and bid not in seen:
            cleaned.append(bid)
            seen.add(bid)
    for bid in DEFAULT_TENSOR_BENTO_ORDER:
        if bid not in seen:
            cleaned.append(bid)
            seen.add(bid)
    _TENSOR_BENTO_ORDER[:] = cleaned
    return tuple(_TENSOR_BENTO_ORDER)


def move_tensor_bento(bento_id: str, delta: int) -> tuple[str, ...]:
    """Move `bento_id` up (`delta < 0`) or down (`delta > 0`) in the `TENSOR` dashboard order."""
    bid = (bento_id or "").strip().lower()
    if bid not in _TENSOR_BENTO_ORDER or delta == 0:
        return tuple(_TENSOR_BENTO_ORDER)
    idx = _TENSOR_BENTO_ORDER.index(bid)
    nxt = max(0, min(len(_TENSOR_BENTO_ORDER) - 1, idx + int(delta)))
    if nxt != idx:
        item = _TENSOR_BENTO_ORDER.pop(idx)
        _TENSOR_BENTO_ORDER.insert(nxt, item)
    return tuple(_TENSOR_BENTO_ORDER)


def get_tensor_bento_enabled() -> dict[str, bool]:
    """Return a copy of the `{bento_id: enabled}` visibility map for the `TENSOR` dashboard."""
    return dict(_TENSOR_BENTO_ENABLED)


def is_tensor_bento_enabled(bento_id: str) -> bool:
    """Return whether a specific Bento box on the `TENSOR` dashboard is enabled."""
    return bool(_TENSOR_BENTO_ENABLED.get((bento_id or "").strip().lower(), True))


def set_tensor_bento_enabled(bento_id: str, enabled: bool) -> bool:
    """Enable or disable a specific Bento box on the `TENSOR` dashboard."""
    bid = (bento_id or "").strip().lower()
    if bid not in TENSOR_BENTO_SPECS:
        return False
    _TENSOR_BENTO_ENABLED[bid] = bool(enabled)
    return _TENSOR_BENTO_ENABLED[bid]


def set_tensor_bento_enabled_map(mapping: dict[str, bool]) -> dict[str, bool]:
    """Bulk-update `{bento_id: enabled}` for the `TENSOR` dashboard."""
    for bid in DEFAULT_TENSOR_BENTO_ORDER:
        if bid in mapping and isinstance(mapping[bid], bool):
            _TENSOR_BENTO_ENABLED[bid] = mapping[bid]
    return dict(_TENSOR_BENTO_ENABLED)


def is_tensor_legend_enabled() -> bool:
    """Return whether the `凡 LEGEND` feature (and `alt+l` toggle) is enabled for `TENSOR`."""
    return _TENSOR_LEGEND_ENABLED


def set_tensor_legend_enabled(enabled: bool) -> None:
    """Enable or disable `凡 LEGEND` on `TENSOR` (enabling also shows it immediately)."""
    global _TENSOR_LEGEND_ENABLED, _TENSOR_LEGEND_VISIBLE
    _TENSOR_LEGEND_ENABLED = bool(enabled)
    if _TENSOR_LEGEND_ENABLED:
        _TENSOR_LEGEND_VISIBLE = True


def is_tensor_legend_visible() -> bool:
    """Return whether the `凡 LEGEND` box is currently shown (toggled via `alt+l`)."""
    return _TENSOR_LEGEND_VISIBLE


def set_tensor_legend_visible(visible: bool) -> None:
    """Set live visibility of the `凡 LEGEND` box (used by `alt+l` show/hide)."""
    global _TENSOR_LEGEND_VISIBLE
    _TENSOR_LEGEND_VISIBLE = bool(visible)


def toggle_tensor_legend_visible() -> bool:
    """Toggle `凡 LEGEND` show/hide when legend is enabled; returns resulting shown state."""
    global _TENSOR_LEGEND_VISIBLE
    if not _TENSOR_LEGEND_ENABLED:
        return False
    _TENSOR_LEGEND_VISIBLE = not _TENSOR_LEGEND_VISIBLE
    return _TENSOR_LEGEND_VISIBLE


def is_tensor_legend_shown() -> bool:
    """Return `True` when `凡 LEGEND` is both enabled in config and currently visible."""
    return _TENSOR_LEGEND_ENABLED and _TENSOR_LEGEND_VISIBLE


def reset_tensor_dashboard_layout() -> None:
    """Restore default `TENSOR` Bento order, enable all boxes, and enable & show `凡 LEGEND`."""
    global _TENSOR_LEGEND_ENABLED, _TENSOR_LEGEND_VISIBLE
    _TENSOR_BENTO_ORDER[:] = list(DEFAULT_TENSOR_BENTO_ORDER)
    for bid in DEFAULT_TENSOR_BENTO_ORDER:
        _TENSOR_BENTO_ENABLED[bid] = True
    _TENSOR_LEGEND_ENABLED = True
    _TENSOR_LEGEND_VISIBLE = True


def get_wave_count() -> int:
    """Return active concurrent Seigaiha wave row count (`1..4`, default `2`)."""
    return _WAVE_ANIMATOR.wave_count


def set_wave_count(count: int) -> int:
    """Set concurrent Seigaiha wave rows (`1..4`, default `2`), or `0` to turn wave animation off."""
    val = int(count)
    if val == 0:
        set_wave_animation_enabled(False)
        return _WAVE_ANIMATOR.wave_count
    if val not in WAVE_COUNT_ORDER:
        raise ValueError(f"Wave row count must be 0 (off) or 1..4, got {count!r}.")
    return _WAVE_ANIMATOR.set_wave_count(val)


def get_rain_intensity() -> str:
    """Return active Shippō raindrop intensity (`mist`..`downpour`, default `sprinkles`)."""
    return _WAVE_ANIMATOR.rain_intensity


def set_rain_intensity(level: str) -> str:
    """Update active Shippō raindrop intensity (`mist`, `sprinkles`, `shower`, `storm`, `downpour`)."""
    clean = level.strip().lower()
    if clean not in SHIPPO_RAIN_LEVELS:
        valid = ", ".join(RAIN_INTENSITY_ORDER)
        raise ValueError(f"Unknown rain intensity {level!r}. Choose from: {valid}")
    if _WAVE_ANIMATOR.rain_intensity != clean:
        _WAVE_ANIMATOR.rain_intensity = clean
        if _ACTIVE_BACKGROUND_ID == "shippo":
            _WAVE_ANIMATOR.reset()
    return clean


def trigger_wave_selection_pulse(now: float | None = None) -> None:
    """Flash the active ocean wave quickly to Vermilion Red and back to Blue (~1s)."""
    _WAVE_ANIMATOR.trigger_selection_pulse(now)


def get_active_look_id() -> str:
    """Return the active Look / Frame Style ID (`bento`, `urushi`, `wagara`, `shoji`)."""
    return _ACTIVE_LOOK_ID


def get_active_look_style() -> LookStyleSpec:
    """Return the active `LookStyleSpec` (adapted to ASCII borders if `unicode_borders=False`)."""
    raw = LOOK_STYLES.get(_ACTIVE_LOOK_ID, LOOK_STYLES[DEFAULT_LOOK_STYLE_ID])
    return resolve_look_for_capabilities(raw)


def set_active_look_style(look_id: str) -> LookStyleSpec:
    """Set the active Look / Frame Style (`bento`, `urushi`, `wagara`, `shoji`)."""
    global _ACTIVE_LOOK_ID
    clean = (look_id or "").strip().lower()
    if clean not in LOOK_STYLES:
        valid = ", ".join(LOOK_STYLE_ORDER)
        raise ValueError(f"Unknown look style {look_id!r}. Choose from: {valid}")
    _ACTIVE_LOOK_ID = clean
    return LOOK_STYLES[clean]


def get_footer_version_text() -> str:
    """Return the sticky right-aligned footer version string (e.g. `Tanukura TUI v0.1.0`)."""
    return _FOOTER_VERSION_TEXT


def set_footer_version_text(text: str) -> None:
    """Customize or reset the sticky right-aligned footer version string."""
    global _FOOTER_VERSION_TEXT
    _FOOTER_VERSION_TEXT = text


def get_active_theme() -> BentoTheme:
    """Return the currently active `BentoTheme`."""
    return _ACTIVE_THEME


def get_active_background_id() -> str:
    """Return the currently active Japanese Wagara background ID."""
    return _ACTIVE_BACKGROUND_ID


def set_active_appearance(
    theme: BentoTheme | None = None,
    background_id: str | None = None,
    look_id: str | None = None,
) -> None:
    """Update the active runtime theme, Wagara background, and/or Look Style immediately."""
    global _ACTIVE_THEME, _ACTIVE_BACKGROUND_ID, _ACTIVE_LOOK_ID
    if theme is not None:
        _ACTIVE_THEME = theme
    if background_id is not None and background_id in WAGARA_BACKGROUNDS:
        _ACTIVE_BACKGROUND_ID = background_id
    if look_id is not None and look_id in LOOK_STYLES:
        _ACTIVE_LOOK_ID = look_id


# Universal fixed-column option slots (X-coordinates never move across rows or pages)
FOOTER_SLOTS: tuple[tuple[str, str, str], ...] = (
    ("tab", "Tab", "section"),
    ("move", "↑/↓", "move"),
    ("select", "Enter", "open"),
    ("toggle", "Space", "toggle"),
    ("standards", "s", "specs"),
    ("json", "j", "json"),
    ("settings", "i", "settings"),
    ("web", "w", "web"),
    ("back", "Esc", "back"),
    ("exit", "Ctrl+Q", "exit"),
)

ANSI_RESET = "\x1b[0m"
ANSI_BOLD = "\x1b[1m"
ANSI_NORMAL_INTENSITY = "\x1b[22m"
ANSI_DEFAULT_FG = "\x1b[39m"

_ANSI_ESCAPE_RE = re.compile(
    r"\x1b"
    r"(?:"
    r"\[[0-9;?]*[a-zA-Z]"
    r"|"
    r"\][0-9]*;[^\x1b]*(?:\x1b\\|\x07)"
    r"|"
    r"\[\?[0-9;]*[a-zA-Z]"
    r"|"
    r"[()][AB0-9]"
    r")"
)
_ANSI_TOKEN_RE = re.compile(r"(\x1b\[[0-9;?]*[a-zA-Z])")

_BOX_TOP_LEFT = frozenset({"╭", "┌", "┏", "╔"})
_BOX_TOP_RIGHT = frozenset({"╮", "┐", "┓", "╗"})
_BOX_BOT_LEFT = frozenset({"╰", "└", "┗", "╚"})
_BOX_BOT_RIGHT = frozenset({"╯", "┘", "┛", "╝"})
_BOX_SIDE_LEFT = frozenset({"│", "┃", "║", "┆", "├", "┣", "╠", "╭", "┌", "┏", "╔", "╰", "└", "┗", "╚"})
_BOX_SIDE_RIGHT = frozenset({"│", "┃", "║", "┆", "┤", "┫", "╣", "╮", "┐", "┓", "╗", "╯", "┘", "┛", "╝"})


def seigaiha_circle_glyph(col: int, row: int, *, style_id: str | None = None) -> str:
    """Return the deterministic 1-cell Wagara character at `(col, row)`."""
    return wagara_glyph_for_style(style_id or _ACTIVE_BACKGROUND_ID, col, row)


def fg_hex(hex_color: str) -> str:
    """Return foreground SGR sequence for `#RRGGBB` honoring active `TerminalCapabilities`."""
    return sgr_fg_for_hex(hex_color)


def paint(hex_color: str, text: str, *, bold: bool = False, reset: bool = True) -> str:
    """Colorize `text` with truecolor hex, optionally preserving outer bold when `reset=False`."""
    prefix = f"{ANSI_BOLD}{fg_hex(hex_color)}" if bold else fg_hex(hex_color)
    suffix = ANSI_RESET if reset else ANSI_DEFAULT_FG
    return f"{prefix}{text}{suffix}"


def strip_ansi(text: str) -> str:
    """Remove all ANSI CSI/OSC escape sequences from `text`."""
    return _ANSI_ESCAPE_RE.sub("", text)


try:
    from wcwidth import wcswidth as _wcswidth_fn  # type: ignore[import-not-found]
    from wcwidth import wcwidth as _wcwidth_fn  # type: ignore[import-not-found]
except ImportError:
    _wcwidth_fn = None
    _wcswidth_fn = None


@lru_cache(maxsize=4096)
def char_cell_width(ch: str) -> int:
    """Return terminal cell width (0, 1, or 2) of a single character.

    Cached: every frame measures thousands of one-character cells, and `wcwidth` is the hot path.
    """
    if not ch or ch in ("\r", "\n"):
        return 0
    if 0x2800 <= ord(ch) <= 0x28FF:
        return 1
    if _wcwidth_fn is not None:
        w = int(_wcwidth_fn(ch))
        if w >= 0:
            return w
    cat = unicodedata.category(ch)
    if cat in ("Mn", "Me", "Cf") or ord(ch) < 32:
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def visual_cell_width(text: str) -> int:
    """Compute exact terminal column width of `text` (ignoring ANSI codes, CJK = 2 cells)."""
    plain = strip_ansi(text)
    if not plain:
        return 0
    if _wcswidth_fn is not None:
        w = int(_wcswidth_fn(plain))
        if w >= 0:
            return w
    return sum(char_cell_width(c) for c in plain)


def slice_visual_cells(text: str, start_cell: int, width_cells: int) -> str:
    """Extract a substring spanning `[start_cell, start_cell + width_cells)` in exact terminal cells."""
    if width_cells <= 0:
        return ""
    plain = strip_ansi(text)
    end_cell = start_cell + width_cells
    pos = 0
    out: list[str] = []
    out_cells = 0

    for ch in plain:
        cw = char_cell_width(ch)
        if cw == 0:
            if start_cell <= pos < end_cell and out:
                out.append(ch)
            continue
        ch_start = pos
        ch_end = pos + cw
        pos = ch_end

        if ch_end <= start_cell:
            continue
        if ch_start >= end_cell:
            break

        if ch_start < start_cell:
            overlap = min(ch_end, end_cell) - start_cell
            out.append(" " * overlap)
            out_cells += overlap
            continue

        if ch_end > end_cell:
            rem = end_cell - ch_start
            out.append(" " * rem)
            out_cells += rem
            break

        out.append(ch)
        out_cells += cw

    if out_cells < width_cells:
        out.append(" " * (width_cells - out_cells))
    return "".join(out)


def _scroll_window_continuous(
    text: str,
    width_cells: int,
    elapsed_sec: float,
    *,
    step_sec: float = MARQUEE_STEP_SEC,
    gap: str = MARQUEE_GAP,
) -> str:
    """Scroll `text` continuously in a wraparound loop only when `visual_cell_width(text) > width_cells`."""
    text_cells = visual_cell_width(text)
    if text_cells <= width_cells:
        return slice_visual_cells(text, 0, width_cells)

    step = step_sec if step_sec > 0 else MARQUEE_STEP_SEC
    cycle = f"{text}{gap}"
    cycle_cells = max(1, visual_cell_width(cycle))
    offset = int(max(0.0, elapsed_sec) / step) % cycle_cells
    doubled = f"{cycle}{cycle}"
    return slice_visual_cells(doubled, offset, width_cells)


def format_marquee_container_text(
    section_name: str,
    elapsed_sec: float = 0.0,
    *,
    inner_width: int = CONTAINER_INNER_CELLS,
    step_sec: float = MARQUEE_STEP_SEC,
) -> str:
    """Format the 24-cell inner text of `狸 [<container>]`, scrolling continuously if it overflows."""
    plain = strip_ansi(section_name)
    if " · " in plain:
        cat, subject = plain.split(" · ", 1)
        prefix = f"{cat} · "
        prefix_cells = visual_cell_width(prefix)
        if prefix_cells < inner_width - 3:
            subj_budget = inner_width - prefix_cells
            window = _scroll_window_continuous(subject, subj_budget, elapsed_sec, step_sec=step_sec)
            return f"{prefix}{window}"

    return _scroll_window_continuous(plain, inner_width, elapsed_sec, step_sec=step_sec)


def format_fixed_footer_bar(
    section_name: str,
    active_slots: Collection[str],
    *,
    elapsed_sec: float = 0.0,
    inner_width: int = CONTAINER_INNER_CELLS,
    step_sec: float = MARQUEE_STEP_SEC,
    slots: Sequence[tuple[str, str, str]] | None = None,
    brand_glyph: str = "狸",
) -> str:
    """Render the pinned, non-jumping bottom bar where every option slot sits at a fixed X column."""
    thm = _ACTIVE_THEME
    slot_defs = slots if slots is not None else FOOTER_SLOTS
    container_inner = format_marquee_container_text(
        section_name,
        elapsed_sec=elapsed_sec,
        inner_width=inner_width,
        step_sec=step_sec,
    )
    glyph_prefix = f"{fg_hex(thm.primary)}{brand_glyph} " if brand_glyph else ""
    badge = (
        f"{ANSI_NORMAL_INTENSITY}{glyph_prefix}"
        f"{fg_hex(BORDER_ZINC)}[{fg_hex(thm.cream)}{ANSI_BOLD}{container_inner}"
        f"{ANSI_NORMAL_INTENSITY}{fg_hex(BORDER_ZINC)}]"
    )

    sep = f" {fg_hex(SLOT_SEPARATOR)}· "
    rendered_slots: list[str] = []
    for slot_id, key_lbl, desc_lbl in slot_defs:
        if slot_id in active_slots:
            rendered_slots.append(
                f"{fg_hex(thm.cream)}{ANSI_BOLD}{key_lbl}{ANSI_NORMAL_INTENSITY}"
                f" {fg_hex(TEXT_SECONDARY)}{desc_lbl}"
            )
        else:
            rendered_slots.append(f"{fg_hex(SLOT_DISABLED)}{key_lbl} {desc_lbl}")

    return f"{badge}  {sep.join(rendered_slots)}{ANSI_RESET}"


def compose_sticky_footer_row(
    left_footer: str,
    usable_cols: int,
    *,
    version_text: str | None = None,
) -> str:
    """Pin `Tanukura TUI vX.Y.Z` flush-right on the bottom footer row so it stays sticky across all screens."""
    ver = _FOOTER_VERSION_TEXT if version_text is None else version_text
    if not ver or usable_cols < 28:
        clipped, _ = _clip_ansi_cells(left_footer, usable_cols)
        return clipped

    thm = _ACTIVE_THEME
    if " v" in ver:
        prod_name, ver_num = ver.rsplit(" v", 1)
        right_styled = (
            f"{fg_hex(SLOT_SEPARATOR)}│ "
            f"{fg_hex(TEXT_SECONDARY)}{prod_name} "
            f"{fg_hex(thm.cream)}{ANSI_BOLD}v{ver_num}{ANSI_RESET}"
        )
    else:
        right_styled = f"{fg_hex(SLOT_SEPARATOR)}│ {fg_hex(thm.cream)}{ANSI_BOLD}{ver}{ANSI_RESET}"

    right_w = visual_cell_width(right_styled)
    if usable_cols <= right_w + 10:
        clipped, _ = _clip_ansi_cells(left_footer, usable_cols)
        return clipped

    left_budget = usable_cols - right_w - 2
    left_w = visual_cell_width(left_footer)
    if left_w > left_budget:
        left_part, left_used = _clip_ansi_cells(left_footer, left_budget)
    else:
        left_part, left_used = left_footer, left_w

    gap = " " * max(2, usable_cols - left_used - right_w)
    return f"{left_part}{gap}{right_styled}"


def format_footer_instructions(
    section_name: str,
    bindings: Sequence[tuple[str, str]] | None = None,
    *,
    active_slots: Collection[str] | None = None,
    elapsed_sec: float = 0.0,
) -> str:
    """Backwards-compatible wrapper routing to the fixed-column status bar."""
    if active_slots is not None:
        return format_fixed_footer_bar(section_name, active_slots, elapsed_sec=elapsed_sec)
    inferred: set[str] = {"exit"}
    if bindings:
        joined = " ".join(k.lower() + " " + d.lower() for k, d in bindings)
        if "tab" in joined:
            inferred.add("tab")
        if "move" in joined or "scroll" in joined:
            inferred.add("move")
        if "enter" in joined or "open" in joined or "run" in joined or "apply" in joined:
            inferred.add("select")
        if "toggle" in joined or "space" in joined:
            inferred.add("toggle")
        if "standard" in joined or "spec" in joined:
            inferred.add("standards")
        if "json" in joined:
            inferred.add("json")
        if "setting" in joined or "sync" in joined:
            inferred.add("settings")
        if "web" in joined or "8760" in joined:
            inferred.add("web")
        if "back" in joined:
            inferred.add("back")
    return format_fixed_footer_bar(section_name, inferred, elapsed_sec=elapsed_sec)


def format_branded_heading(heading_text: str, *, brand_glyph: str = "狸") -> str:
    """Format `狸 <heading_text>` with glyph in active Primary accent and heading in active Cream."""
    thm = _ACTIVE_THEME
    prefix = f"{fg_hex(thm.primary)}{brand_glyph} " if brand_glyph else ""
    return f"{ANSI_BOLD}{prefix}{fg_hex(thm.cream)}{heading_text}{ANSI_RESET}"


def format_status_dot(health: str, *, reset: bool = True) -> str:
    """Return colored status glyph (`●` green/yellow/red when ON, `○` grey when OFF)."""
    if health == "ok":
        return paint(STATUS_GREEN, "●", reset=reset)
    if health == "warning":
        return paint(STATUS_YELLOW, "●", reset=reset)
    if health == "error":
        return paint(STATUS_RED, "●", reset=reset)
    return paint(STATUS_GREY, "○", reset=reset)


def format_cartridge_row_label(name: str, health: str, *, brand_glyph: str = "狸") -> str:
    """Format toggle pill + label (`[● ON ] 狸 <Name>`, `▐● ON ▌`, `{● ON }`, `(● ON )`) per active LookStyle."""
    thm = _ACTIVE_THEME
    look = get_active_look_style()
    is_on = health != "off"
    dot = format_status_dot(health, reset=False)
    state_txt = "ON " if is_on else "OFF"
    state_col = thm.cream if is_on else STATUS_GREY
    bracket_col = TEXT_SECONDARY if is_on else STATUS_GREY
    glyph_part = f"{fg_hex(thm.primary)}{brand_glyph} " if brand_glyph else ""
    return (
        f"{fg_hex(bracket_col)}{look.pill_open}{dot} {fg_hex(state_col)}{state_txt}{fg_hex(bracket_col)}{look.pill_close} "
        f"{glyph_part}{fg_hex(thm.cream)}{name}{ANSI_RESET}"
    )


def format_icon_row_label(icon: str, icon_color: str, heading: str) -> str:
    """Format `<icon> <heading>` with colored icon and active theme cream heading."""
    thm = _ACTIVE_THEME
    resolved_icon_col = icon_color
    if icon_color == ICON_BLUE:
        resolved_icon_col = thm.action
    elif icon_color == ICON_ORANGE:
        resolved_icon_col = thm.secondary
    elif icon_color == ICON_CYAN:
        resolved_icon_col = thm.focus
    return f"{fg_hex(resolved_icon_col)}{icon} {fg_hex(thm.cream)}{heading}{ANSI_RESET}"


def render_horizontal_red_rule(
    total_width: int,
    *,
    junction_col: int | None = None,
    junction_char: str | None = None,
    is_bottom: bool = False,
    color_hex: str | None = None,
) -> str:
    """Render a full-width structural rule honoring the active LookStyle (`─`/`┬`, `━`/`┳`, `═`/`╦`, `┄`)."""
    w = max(1, total_width)
    look = get_active_look_style()
    h_ch = look.rule_horiz
    if junction_char is not None and look.id == "bento":
        j_ch = junction_char
    else:
        j_ch = look.rule_bot_t if (is_bottom or junction_char == "┴") else look.rule_top_t
    rc = fg_hex(color_hex or _ACTIVE_THEME.primary)
    if junction_col is not None and 0 <= junction_col < w:
        left_len = junction_col
        right_len = max(0, w - junction_col - 1)
        return f"{rc}{h_ch * left_len}{j_ch}{h_ch * right_len}{ANSI_RESET}"
    return f"{rc}{h_ch * w}{ANSI_RESET}"


def render_bento_header_box(
    heading: str,
    title: str,
    badge: str = "",
    *,
    min_inner_width: int = 44,
    border_color: str = BORDER_ZINC,
    brand_glyph: str = "狸",
) -> list[str]:
    """Render a 3-line Hanko header box honoring the active `LookStyle` (`bento`, `urushi`, `wagara`, `shoji`)."""
    thm = _ACTIVE_THEME
    look = get_active_look_style()
    resolved_border = thm.secondary if border_color == ICON_ORANGE else border_color
    glyph_part = f"{fg_hex(thm.primary)}{brand_glyph} " if brand_glyph else ""
    top_label_styled = (
        f" {glyph_part}"
        f"{fg_hex(thm.cream)}{ANSI_BOLD}{heading}{ANSI_NORMAL_INTENSITY}{fg_hex(resolved_border)} "
    )
    top_label_cells = visual_cell_width(top_label_styled)

    left_body = f"  {fg_hex(thm.primary)}印  {fg_hex(thm.cream)}{ANSI_BOLD}{title}{ANSI_RESET}"
    right_body = f"{fg_hex(TEXT_SECONDARY)}({badge.strip()}){ANSI_RESET}  " if badge.strip() else "  "

    left_cells = visual_cell_width(left_body)
    right_cells = visual_cell_width(right_body)

    inner_width = max(min_inner_width, top_label_cells + 4, left_cells + right_cells + 2)

    dash_budget = inner_width - top_label_cells
    left_dashes = 1
    right_dashes = max(2, dash_budget - left_dashes)
    inner_width = left_dashes + top_label_cells + right_dashes
    middle_gap = " " * max(1, inner_width - left_cells - right_cells)

    bc = fg_hex(resolved_border)
    top_line = f"{bc}{look.tl}{look.horiz * left_dashes}{top_label_styled}{look.horiz * right_dashes}{look.tr}{ANSI_RESET}"
    mid_line = f"{bc}{look.vert}{ANSI_RESET}{left_body}{middle_gap}{right_body}{bc}{look.vert}{ANSI_RESET}"
    bot_line = f"{bc}{look.bl}{look.horiz * inner_width}{look.br}{ANSI_RESET}"
    return [top_line, mid_line, bot_line]


def render_section_container_box(
    kanji_badge: str,
    english_heading: str,
    rendered_rows: Sequence[str],
    *,
    outer_width: int,
    selected: bool,
    truncate_fn: Callable[[str, int], str],
    left_margin: int = 0,
) -> list[str]:
    """Render a left-pane section container honoring the active `LookStyle` (`bento`, `urushi`, `wagara`, `shoji`)."""
    thm = _ACTIVE_THEME
    look = get_active_look_style()
    margin_pad = " " * max(0, left_margin)
    box_outer = max(18, outer_width - max(0, left_margin))

    border_hex = thm.primary if selected else SLOT_DISABLED
    heading_hex = thm.cream if selected else TEXT_SECONDARY
    heading_weight = ANSI_BOLD if selected else ""
    bc = fg_hex(border_hex)

    tl = look.tl if selected else look.inactive_tl
    tr = look.tr if selected else look.inactive_tr
    bl = look.bl if selected else look.inactive_bl
    br = look.br if selected else look.inactive_br
    hz = look.horiz if selected else look.inactive_horiz
    vt = look.vert if selected else look.inactive_vert

    inner_width = max(16, box_outer - 2)
    left_dashes = 1
    prefix_plain_w = 1 + visual_cell_width(kanji_badge) + 1
    max_heading_cells = max(4, inner_width - left_dashes - prefix_plain_w - 2)
    safe_heading = english_heading
    if visual_cell_width(safe_heading) > max_heading_cells:
        safe_heading = slice_visual_cells(safe_heading, 0, max(1, max_heading_cells - 1)).rstrip() + "…"

    title_span = (
        f" {fg_hex(thm.primary)}{kanji_badge} "
        f"{heading_weight}{fg_hex(heading_hex)}{safe_heading}{ANSI_NORMAL_INTENSITY}{bc} "
    )
    title_cells = visual_cell_width(title_span)
    right_dashes = max(1, inner_width - left_dashes - title_cells)
    actual_inner = left_dashes + title_cells + right_dashes

    lines: list[str] = [f"{margin_pad}{bc}{tl}{hz * left_dashes}{title_span}{hz * right_dashes}{tr}{ANSI_RESET}"]
    row_content_max = max(4, actual_inner - 1)

    for row_str in rendered_rows:
        clipped = truncate_fn(row_str, row_content_max)
        used = visual_cell_width(clipped)
        pad = " " * max(0, actual_inner - used)
        lines.append(f"{margin_pad}{bc}{vt}{ANSI_RESET}{clipped}{pad}{bc}{vt}{ANSI_RESET}")

    lines.append(f"{margin_pad}{bc}{bl}{hz * actual_inner}{br}{ANSI_RESET}")
    return lines


def _parse_ansi_row_cells(line: str, width: int) -> list[tuple[str, str, int]]:
    """Parse an ANSI-styled line into exact `width` column entries `(char, sgr_state, cell_width)`."""
    cells: list[tuple[str, str, int]] = []
    sgr_state = ""
    col = 0

    for tok in _ANSI_TOKEN_RE.split(line):
        if not tok:
            continue
        if _ANSI_TOKEN_RE.fullmatch(tok):
            if tok == ANSI_RESET:
                sgr_state = ""
            else:
                sgr_state += tok
            continue
        for ch in tok:
            cw = char_cell_width(ch)
            if cw <= 0:
                continue
            if col + cw > width:
                while col < width:
                    cells.append((" ", "", 1))
                    col += 1
                return cells
            cells.append((ch, sgr_state, cw))
            col += 1
            if cw == 2:
                cells.append(("", "", 0))
                col += 1
            if col >= width:
                return cells

    while col < width:
        cells.append((" ", "", 1))
        col += 1
    return cells


def _mark_pane_boxes_and_text(
    grid: list[list[tuple[str, str, int]]],
    blocked: list[list[bool]],
    x_start: int,
    x_end: int,
) -> None:
    """Mark Bento interiors (`╭..╮` through `╰..╯`) and text spans inside pane `[x_start, x_end)`."""
    h = len(grid)
    w = len(grid[0]) if h > 0 else 0
    in_box = [[False] * w for _ in range(h)]
    active_boxes: list[tuple[int, int]] = []

    for y in range(h):
        row = grid[y]
        x = x_start
        new_boxes: list[tuple[int, int]] = []
        while x < x_end:
            ch = row[x][0]
            if ch in _BOX_TOP_LEFT:
                rx = x + 1
                while rx < x_end and row[rx][0] not in _BOX_TOP_RIGHT:
                    rx += 1
                if rx < x_end and row[rx][0] in _BOX_TOP_RIGHT:
                    new_boxes.append((x, rx))
                    x = rx + 1
                    continue
            x += 1

        continuing: list[tuple[int, int]] = []
        for lx, rx in [*active_boxes, *new_boxes]:
            lch = row[lx][0] if lx < x_end else ""
            rch = row[rx][0] if rx < x_end else ""
            if lch in _BOX_SIDE_LEFT and rch in _BOX_SIDE_RIGHT:
                for bx in range(lx, rx + 1):
                    in_box[y][bx] = True
                    blocked[y][bx] = True
                if not (lch in _BOX_BOT_LEFT and rch in _BOX_BOT_RIGHT):
                    continuing.append((lx, rx))
        active_boxes = continuing

        # Protect foreground text runs + inter-word gaps (<= 3 spaces), leaving 4+ blank runs open for Wagara!
        run_start = -1
        run_end = -1
        for tx in range(x_start, x_end):
            if in_box[y][tx]:
                continue
            ch, _, cw = row[tx]
            if cw == 0 or ch != " ":
                fg_end = tx + (1 if cw == 2 else 0)
                if run_start < 0:
                    run_start = tx
                    run_end = fg_end
                elif tx - run_end <= 4:
                    run_end = fg_end
                else:
                    span_l = max(x_start, run_start - 2 if run_start - x_start <= 4 else run_start)
                    span_r = min(x_end - 1, run_end)
                    for sx in range(span_l, span_r + 1):
                        blocked[y][sx] = True
                    run_start = tx
                    run_end = fg_end
        if run_start >= 0:
            span_l = max(x_start, run_start - 2 if run_start - x_start <= 4 else run_start)
            span_r = min(x_end - 1, run_end)
            for sx in range(span_l, span_r + 1):
                blocked[y][sx] = True


def _dilate_mask(mask: Sequence[Sequence[bool]], radius: int) -> list[list[bool]]:
    """Chebyshev dilation: True where any `mask` cell sits within `radius` rows & columns.

    Separable (row window then column window) so the Wagara fade halo costs `O(w·h)` instead of
    scanning a `(2r+1)²` neighbourhood for every single cell of every frame.
    """
    h = len(mask)
    w = len(mask[0]) if h > 0 else 0
    if h == 0 or w == 0:
        return []

    horiz = [[False] * w for _ in range(h)]
    for y in range(h):
        row = mask[y]
        prefix = [0] * (w + 1)
        for x in range(w):
            prefix[x + 1] = prefix[x] + (1 if row[x] else 0)
        out_row = horiz[y]
        for x in range(w):
            lo = x - radius if x > radius else 0
            hi = x + radius + 1 if x + radius < w else w
            out_row[x] = prefix[hi] > prefix[lo]

    dilated = [[False] * w for _ in range(h)]
    for x in range(w):
        prefix = [0] * (h + 1)
        for y in range(h):
            prefix[y + 1] = prefix[y] + (1 if horiz[y][x] else 0)
        for y in range(h):
            lo = y - radius if y > radius else 0
            hi = y + radius + 1 if y + radius < h else h
            if prefix[hi] > prefix[lo]:
                dilated[y][x] = True
    return dilated


@lru_cache(maxsize=8)
def _wagara_glyph_rows(style_id: str, w: int, h: int, sx: int = 0, sy: int = 0) -> tuple[tuple[str, ...], ...]:
    """Static Wagara glyph field for a `(style, width, height)` canvas whose cell (0, 0) sits at
    pattern cell `(sx, sy)`; it only changes on resize."""
    return tuple(tuple(wagara_glyph_for_style(style_id, x + sx, y + sy) for x in range(w)) for y in range(h))


# Wave look-up tables repeat on their own grid; the shift keeps glyphs and waves on one period.
_WAVE_LUT_PERIOD = {"seigaiha": (24, 6), "asanoha": (12, 10), "kikko": (12, 10)}


def _pattern_shift(style_id: str, origin: tuple[int, int] | None) -> tuple[int, int]:
    """`(sx, sy)` that pins the pattern to the terminal's top-right corner, in `[0, period)`.

    `origin = (dx, dy)` says where canvas cell (0, 0) is: `dx` columns left of the terminal's
    right edge and `dy` rows below its top. Pattern column `x - dx` and row `y + dy` are the
    same cell of the terminal whatever the canvas's width or place, so resizing the terminal or
    the drawer leaves every glyph where it was. Reduced mod the period so wave fronts, which
    run from column 0, never travel through empty canvas.
    """
    if origin is None:
        return 0, 0
    spec = WAGARA_BACKGROUNDS.get(style_id) or WAGARA_BACKGROUNDS[DEFAULT_BACKGROUND_ID]
    lut_w, lut_h = _WAVE_LUT_PERIOD.get(style_id, (1, 1))
    px = math.lcm(len(spec.tile[0]), lut_w)
    py = math.lcm(len(spec.tile), lut_h)
    dx, dy = origin
    return (-int(dx)) % px, int(dy) % py


def top_right_origin(canvas_left: int, canvas_top: int, terminal_width: int) -> tuple[int, int]:
    """`origin` for a canvas drawn from terminal column `canvas_left`, row `canvas_top` (0-based)."""
    return int(terminal_width) - int(canvas_left), int(canvas_top)


def _detect_bento_interior_mask(
    grid: list[list[tuple[str, str, int]]],
    w: int,
    h: int,
) -> list[list[bool]]:
    """Return a mask of empty space cells strictly inside Bento box borders (for acrylic glass)."""
    interior = [[False] * w for _ in range(h)]
    active_boxes: list[tuple[int, int]] = []
    for y in range(h):
        row = grid[y]
        x = 0
        new_boxes: list[tuple[int, int]] = []
        while x < w:
            if row[x][0] in _BOX_TOP_LEFT:
                rx = x + 1
                while rx < w and row[rx][0] not in _BOX_TOP_RIGHT:
                    rx += 1
                if rx < w and row[rx][0] in _BOX_TOP_RIGHT:
                    new_boxes.append((x, rx))
                    x = rx + 1
                    continue
            x += 1

        continuing: list[tuple[int, int]] = []
        for lx, rx in [*active_boxes, *new_boxes]:
            lch = row[lx][0] if lx < w else ""
            rch = row[rx][0] if rx < w else ""
            if lch in _BOX_SIDE_LEFT and rch in _BOX_SIDE_RIGHT:
                is_top = lch in _BOX_TOP_LEFT and rch in _BOX_TOP_RIGHT
                is_bot = lch in _BOX_BOT_LEFT and rch in _BOX_BOT_RIGHT
                if not is_top and not is_bot:
                    int_row = interior[y]
                    for bx in range(lx + 1, rx):
                        ch, sgr, cw = row[bx]
                        if cw == 1 and ch == " " and "\x1b[48;" not in sgr and ";48;" not in sgr:
                            prev_fg = bx > lx + 1 and (row[bx - 1][2] == 0 or row[bx - 1][0] != " ")
                            next_fg = bx + 1 < rx and (row[bx + 1][2] == 0 or row[bx + 1][0] != " ")
                            if prev_fg and next_fg:
                                continue  # Preserve single word-separating spaces for crisp typography
                            int_row[bx] = True
                if not is_bot:
                    continuing.append((lx, rx))
        active_boxes = continuing
    return interior


def apply_canvas_circle_pattern(
    body_lines: Sequence[str],
    total_width: int,
    *,
    divider_col: int | None = None,
    protected_rects: Sequence[tuple[int, int, int, int]] | None = None,
    theme: BentoTheme | None = None,
    background_id: str | None = None,
    now_ts: float | None = None,
    animate_wave: bool | None = None,
    origin: tuple[int, int] | None = None,
    reflective_surface: bool | None = None,
    extended_edge_fade: bool | None = None,
    acrylic_material: bool | None = None,
    acrylic_opacity: int | None = None,
) -> list[str]:
    """Composite the active Japanese Wagara background with 4-edge + Bento fade & Seigaiha wave animation.

    `origin` (see `top_right_origin`) pins the pattern to the terminal's top-right corner;
    without it the pattern starts at the canvas's own top-left cell.
    When `reflective_surface` is enabled, the bottom canvas rows act as a glossy lacquer mirror
    that vertically flips the Braille pattern and mirrors the animation from the rows above.
    When `extended_edge_fade` is enabled, all four edges use a wider, smoother multi-step fade.
    When `acrylic_material` is enabled, empty interior pixels inside Bento boxes let an attenuated
    frosted-glass hint of the Wagara pattern and live animation shine through (`acrylic_opacity` %).
    """
    thm = theme or _ACTIVE_THEME
    bg_style = background_id or _ACTIVE_BACKGROUND_ID
    caps = get_active_capabilities()

    h = len(body_lines)
    w = max(1, total_width)
    if h == 0:
        return []
    if bg_style == "muji" or caps.glyph_mode != "braille":
        return list(body_lines)
    sx, sy = _pattern_shift(bg_style, origin)

    grid = [_parse_ansi_row_cells(ln, w) for ln in body_lines]
    blocked = [[False] * w for _ in range(h)]

    for y in range(h):
        row = grid[y]
        blocked_row = blocked[y]
        for x in range(w):
            ch, _, cw = row[x]
            if cw == 0 or ch != " ":
                blocked_row[x] = True

    if protected_rects:
        for rx, ry, rw, rh in protected_rects:
            y0 = max(0, ry)
            y1 = min(h, ry + rh)
            x0 = max(0, rx)
            x1 = min(w, rx + rw)
            for py in range(y0, y1):
                b_row = blocked[py]
                for px in range(x0, x1):
                    b_row[px] = True

    if divider_col is not None and 0 <= divider_col < w:
        for y in range(h):
            blocked[y][divider_col] = True
        _mark_pane_boxes_and_text(grid, blocked, 0, divider_col)
        _mark_pane_boxes_and_text(grid, blocked, divider_col + 1, w)
    elif not protected_rects:
        _mark_pane_boxes_and_text(grid, blocked, 0, w)

    sgr_near = fg_hex(thm.canvas_near_black)
    sgr_mid = fg_hex(thm.canvas_mid)
    sgr_far = fg_hex(thm.canvas_grey)
    sgr_by_dist = (sgr_near, sgr_near, sgr_mid, sgr_far)

    rgb_near = _hex_to_rgb_tuple(thm.canvas_near_black)
    rgb_mid = _hex_to_rgb_tuple(thm.canvas_mid)
    rgb_far = _hex_to_rgb_tuple(thm.canvas_grey)
    rgb_by_dist = (rgb_near, rgb_near, rgb_mid, rgb_far)

    use_wave = (bg_style != "muji") and (
        _WAVE_ANIMATOR.enabled if animate_wave is None else bool(animate_wave)
    )
    use_reflective = (
        _REFLECTIVE_SURFACE_ENABLED if reflective_surface is None else bool(reflective_surface)
    )
    use_extended = (
        _EXTENDED_EDGE_FADE_ENABLED if extended_edge_fade is None else bool(extended_edge_fade)
    )
    use_acrylic = (
        _ACRYLIC_MATERIAL_ENABLED if acrylic_material is None else bool(acrylic_material)
    )
    eff_opacity = max(
        0,
        min(100, _ACRYLIC_OPACITY if acrylic_opacity is None else int(acrylic_opacity)),
    )
    if eff_opacity >= 100:
        use_acrylic = False

    red_mix = 0.0
    if use_wave:
        ts = time.monotonic() if now_ts is None else now_ts
        _WAVE_ANIMATOR.advance(ts, w + sx, h + sy, style_id=bg_style)
        red_mix = _WAVE_ANIMATOR.red_pulse_mix(ts)

    # 1-cell and 2-cell halos around every blocked cell, computed once per frame rather than per cell.
    near_solid = _dilate_mask(blocked, 1)
    far_solid = _dilate_mask(blocked, 2)
    glyph_rows = _wagara_glyph_rows(bg_style, w, h, sx, sy)

    # 4-edge fade: left window edge (`x + 1`), right window edge (`w - x`), and the pane divider.
    h_edge = [min(x + 1, w - x) for x in range(w)]
    if divider_col is not None:
        h_edge = [min(edge, abs(x - divider_col)) for x, edge in enumerate(h_edge)]

    # Fast path when no optional canvas finish is active (exact legacy behavior).
    if not use_reflective and not use_extended and not use_acrylic:
        out_lines: list[str] = []
        for y in range(h):
            d_top_bot = min(y + 1, h - y)
            grid_row = grid[y]
            blocked_row = blocked[y]
            near_row = near_solid[y]
            far_row = far_solid[y]
            glyph_row = glyph_rows[y]
            parts: list[str] = []
            cur_sgr = ""
            skip_next = False

            for x in range(w):
                ch, sgr, cw = grid_row[x]
                if cw == 0:
                    continue
                if skip_next:
                    skip_next = False
                    continue
                if blocked_row[x]:
                    if sgr != cur_sgr:
                        if cur_sgr:
                            parts.append(ANSI_RESET)
                        if sgr:
                            parts.append(sgr)
                        cur_sgr = sgr
                    parts.append(ch)
                    continue

                dist = d_top_bot if d_top_bot < h_edge[x] else h_edge[x]
                if dist > 1:
                    if near_row[x]:
                        dist = 1
                    elif dist > 2 and far_row[x]:
                        dist = 2

                # Occasional Shippō raindrop impact blooms a shimmering `狸` glyph seed (2 cells wide, open canvas only).
                if (
                    use_wave
                    and bg_style == "shippo"
                    and dist > 1
                    and x + 1 < w
                    and not blocked_row[x + 1]
                    and grid_row[x + 1][2] == 1
                ):
                    seed_fade = _WAVE_ANIMATOR.shippo_tanuki_seed(bg_style, x + sx, y + sy)
                    if seed_fade > 0.08:
                        lvl_s = SHIPPO_RAIN_LEVELS.get(_WAVE_ANIMATOR.rain_intensity, SHIPPO_RAIN_LEVELS[DEFAULT_RAIN_INTENSITY])
                        seed_rgb = _lerp_rgb(_TANUKI_WATER_CREST_CALM, _TANUKI_WATER_CREST_WARM, 0.30 + 0.55 * float(lvl_s["heat"]))
                        base_rgb = rgb_by_dist[dist if dist < 3 else 3]
                        halo_atten = 0.64 if dist == 2 else 1.0
                        r_s, g_s, b_s = _lerp_rgb(base_rgb, seed_rgb, min(1.0, seed_fade * halo_atten))
                        seed_sgr = fg_hex(f"#{r_s:02X}{g_s:02X}{b_s:02X}")
                        if seed_sgr != cur_sgr:
                            if cur_sgr:
                                parts.append(ANSI_RESET)
                            parts.append(seed_sgr)
                            cur_sgr = seed_sgr
                        parts.append("狸")
                        skip_next = True
                        continue

                glyph = glyph_row[x]
                if glyph == " ":
                    if cur_sgr:
                        parts.append(ANSI_RESET)
                        cur_sgr = ""
                    parts.append(" ")
                    continue

                target_sgr = sgr_by_dist[dist if dist < 3 else 3]
                if use_wave:
                    anim_hit = _WAVE_ANIMATOR.cell_color_override(bg_style, x + sx, y + sy, red_mix)
                    if anim_hit is not None:
                        inten, target_wave_rgb = anim_hit
                        base_rgb = rgb_by_dist[dist if dist < 3 else 3]
                        # Respect 4-edge & Bento 1-cell halo so animations duck gently into near-black next to borders!
                        halo_atten = 0.24 if dist <= 1 else (0.64 if dist == 2 else 1.0)
                        r_c, g_c, b_c = _lerp_rgb(base_rgb, target_wave_rgb, inten * halo_atten)
                        target_sgr = fg_hex(f"#{r_c:02X}{g_c:02X}{b_c:02X}")

                if target_sgr != cur_sgr:
                    if cur_sgr:
                        parts.append(ANSI_RESET)
                    parts.append(target_sgr)
                    cur_sgr = target_sgr
                parts.append(glyph)

            if cur_sgr:
                parts.append(ANSI_RESET)
            out_lines.append("".join(parts))

        return out_lines

    # Smooth 7-step obsidian-to-canvas_grey brightness ramp for extended fade & reflective surface.
    _RAMP_FACTORS = (0.24, 0.38, 0.50, 0.64, 0.76, 0.89, 1.00)
    ramp_rgb: list[tuple[int, int, int]] = []
    ramp_sgr: list[str] = []
    for fac in _RAMP_FACTORS:
        rr = max(0, min(255, int(round(rgb_far[0] * fac))))
        rg = max(0, min(255, int(round(rgb_far[1] * fac))))
        rb = max(0, min(255, int(round(rgb_far[2] * fac))))
        ramp_rgb.append((rr, rg, rb))
        ramp_sgr.append(fg_hex(f"#{rr:02X}{rg:02X}{rb:02X}"))

    # Horizontal edge attenuation per column (wider 6-col vignette when extended_edge_fade is ON).
    if use_extended:
        ext_h_depth = min(6, max(2, w // 4))
        ext_v_depth = min(4, max(2, h // 4))

        def _smooth_edge(d: int, depth: int) -> float:
            if d > depth:
                return 1.0
            # Map 1..depth onto a smooth ease-in curve (0.10 .. ~0.92)
            t = max(0.0, min(1.0, (d - 0.65) / float(depth)))
            return 0.08 + 0.92 * (0.5 - 0.5 * math.cos(math.pi * t))

        h_atten = [_smooth_edge(edge, ext_h_depth) for edge in h_edge]
    else:
        ext_v_depth = 2
        h_atten = [0.24 if edge <= 1 else (0.64 if edge == 2 else 1.0) for edge in h_edge]

    # Bottom reflective surface geometry (mirrors rows directly above `reflect_start`).
    if use_reflective:
        if h < 6:
            reflect_rows = 0
        elif use_extended and h >= 10:
            reflect_rows = 4
        elif h >= 8:
            reflect_rows = 3
        else:
            reflect_rows = 2
    else:
        reflect_rows = 0
    reflect_start = h - reflect_rows
    if reflect_rows == 4:
        refl_atten = (0.62, 0.40, 0.22, 0.08)
    elif reflect_rows == 3:
        refl_atten = (0.60, 0.32, 0.12)
    elif reflect_rows == 2:
        refl_atten = (0.52, 0.18)
    else:
        refl_atten = ()

    acrylic_interior = _detect_bento_interior_mask(grid, w, h) if use_acrylic else None
    acrylic_trans = max(0.0, min(1.0, (100 - eff_opacity) / 100.0)) if use_acrylic else 0.0
    acrylic_base_fac = max(0.14, min(0.55, acrylic_trans * 0.72)) if use_acrylic else 0.0
    acrylic_base_rgb = (
        max(0, min(255, int(round(rgb_far[0] * acrylic_base_fac)))),
        max(0, min(255, int(round(rgb_far[1] * acrylic_base_fac)))),
        max(0, min(255, int(round(rgb_far[2] * acrylic_base_fac)))),
    )
    acrylic_base_sgr = fg_hex(f"#{acrylic_base_rgb[0]:02X}{acrylic_base_rgb[1]:02X}{acrylic_base_rgb[2]:02X}")
    acrylic_edge_rgb = (
        max(0, min(255, int(round(acrylic_base_rgb[0] * 0.55)))),
        max(0, min(255, int(round(acrylic_base_rgb[1] * 0.55)))),
        max(0, min(255, int(round(acrylic_base_rgb[2] * 0.55)))),
    )
    acrylic_edge_sgr = fg_hex(f"#{acrylic_edge_rgb[0]:02X}{acrylic_edge_rgb[1]:02X}{acrylic_edge_rgb[2]:02X}")
    acrylic_anim_gain = min(0.75, acrylic_trans * 1.15)

    out_lines = []
    for y in range(h):
        in_reflection = reflect_rows > 0 and y >= reflect_start
        if in_reflection:
            depth = y - reflect_start
            y_src = reflect_start - 1 - depth
            v_atten = refl_atten[depth]
            src_glyph_row = glyph_rows[y_src]
            src_blocked_row = blocked[y_src]
        else:
            y_src = y
            if use_extended:
                d_v = (y + 1) if reflect_rows > 0 else min(y + 1, h - y)
                if d_v > ext_v_depth:
                    v_atten = 1.0
                else:
                    t_v = max(0.0, min(1.0, (d_v - 0.65) / float(ext_v_depth)))
                    v_atten = 0.08 + 0.92 * (0.5 - 0.5 * math.cos(math.pi * t_v))
            else:
                d_v = (y + 1) if reflect_rows > 0 else min(y + 1, h - y)
                v_atten = 0.24 if d_v <= 1 else (0.64 if d_v == 2 else 1.0)
            src_glyph_row = glyph_rows[y]
            src_blocked_row = blocked[y]

        grid_row = grid[y]
        blocked_row = blocked[y]
        near_row = near_solid[y]
        far_row = far_solid[y]
        acrylic_row = acrylic_interior[y] if acrylic_interior is not None else None
        parts = []
        cur_sgr = ""
        skip_next = False

        for x in range(w):
            ch, sgr, cw = grid_row[x]
            if cw == 0:
                continue
            if skip_next:
                skip_next = False
                continue
            if blocked_row[x]:
                if acrylic_row is not None and acrylic_row[x]:
                    a_glyph = glyph_rows[y][x]
                    if a_glyph != " ":
                        touches_fg = (
                            (x > 0 and (grid_row[x - 1][2] == 0 or grid_row[x - 1][0] != " "))
                            or (x + 1 < w and (grid_row[x + 1][2] == 0 or grid_row[x + 1][0] != " "))
                        )
                        feather = 0.45 if touches_fg else 1.0
                        a_sgr = acrylic_edge_sgr if touches_fg else acrylic_base_sgr
                        if use_wave:
                            anim_hit = _WAVE_ANIMATOR.cell_color_override(bg_style, x + sx, y + sy, red_mix)
                            if anim_hit is not None:
                                inten, target_wave_rgb = anim_hit
                                a_base = acrylic_edge_rgb if touches_fg else acrylic_base_rgb
                                r_c, g_c, b_c = _lerp_rgb(a_base, target_wave_rgb, inten * acrylic_anim_gain * feather)
                                a_sgr = fg_hex(f"#{r_c:02X}{g_c:02X}{b_c:02X}")
                        if a_sgr != cur_sgr:
                            if cur_sgr:
                                parts.append(ANSI_RESET)
                            parts.append(a_sgr)
                            cur_sgr = a_sgr
                        parts.append(a_glyph)
                        continue
                if sgr != cur_sgr:
                    if cur_sgr:
                        parts.append(ANSI_RESET)
                    if sgr:
                        parts.append(sgr)
                    cur_sgr = sgr
                parts.append(ch)
                continue

            halo_atten = 0.24 if near_row[x] else (0.64 if far_row[x] else 1.0)
            if in_reflection:
                eff_atten = v_atten * h_atten[x] * halo_atten
            else:
                edge_atten = v_atten * h_atten[x] if use_extended else (v_atten if v_atten < h_atten[x] else h_atten[x])
                eff_atten = edge_atten if edge_atten < halo_atten else halo_atten

            ramp_idx = int(eff_atten * 6.0 + 0.25)
            if ramp_idx < 0:
                ramp_idx = 0
            elif ramp_idx > 6:
                ramp_idx = 6

            # Occasional Shippō raindrop impact blooms a shimmering `狸` glyph seed (2 cells wide, open canvas only).
            if (
                use_wave
                and bg_style == "shippo"
                and not in_reflection
                and x + 1 < w
                and not blocked_row[x + 1]
                and grid_row[x + 1][2] == 1
            ):
                seed_fade = _WAVE_ANIMATOR.shippo_tanuki_seed(bg_style, x + sx, y + sy)
                if seed_fade > 0.08 and eff_atten > 0.20:
                    lvl_s = SHIPPO_RAIN_LEVELS.get(_WAVE_ANIMATOR.rain_intensity, SHIPPO_RAIN_LEVELS[DEFAULT_RAIN_INTENSITY])
                    seed_rgb = _lerp_rgb(_TANUKI_WATER_CREST_CALM, _TANUKI_WATER_CREST_WARM, 0.30 + 0.55 * float(lvl_s["heat"]))
                    r_s, g_s, b_s = _lerp_rgb(ramp_rgb[ramp_idx], seed_rgb, min(1.0, seed_fade * eff_atten))
                    seed_sgr = fg_hex(f"#{r_s:02X}{g_s:02X}{b_s:02X}")
                    if seed_sgr != cur_sgr:
                        if cur_sgr:
                            parts.append(ANSI_RESET)
                        parts.append(seed_sgr)
                        cur_sgr = seed_sgr
                    parts.append("狸")
                    skip_next = True
                    continue

            raw_glyph = src_glyph_row[x]
            glyph = flip_braille_vertical(raw_glyph) if in_reflection else raw_glyph
            if glyph == " ":
                if cur_sgr:
                    parts.append(ANSI_RESET)
                    cur_sgr = ""
                parts.append(" ")
                continue

            target_sgr = ramp_sgr[ramp_idx]
            if use_wave and (not in_reflection or not src_blocked_row[x]):
                anim_hit = _WAVE_ANIMATOR.cell_color_override(bg_style, x + sx, y_src + sy, red_mix)
                if anim_hit is not None:
                    inten, target_wave_rgb = anim_hit
                    base_rgb = ramp_rgb[ramp_idx]
                    r_c, g_c, b_c = _lerp_rgb(base_rgb, target_wave_rgb, inten * eff_atten)
                    target_sgr = fg_hex(f"#{r_c:02X}{g_c:02X}{b_c:02X}")

            if target_sgr != cur_sgr:
                if cur_sgr:
                    parts.append(ANSI_RESET)
                parts.append(target_sgr)
                cur_sgr = target_sgr
            parts.append(glyph)

        if cur_sgr:
            parts.append(ANSI_RESET)
        out_lines.append("".join(parts))

    return out_lines


def render_wagara_canvas(
    width: int,
    height: int,
    *,
    background_id: str | None = None,
    now_ts: float | None = None,
    origin: tuple[int, int] | None = None,
) -> list[str]:
    """A free-standing block of the active Wagara background: `height` rows of `width` cells.

    `compose_framed_screen` paints the canvas itself, so anything with a frame already has one.
    This is for the panes that have no frame to paint into — the drawer's spare rows above
    Code Puppy's editor — where a blank rectangle would be the only thing left to look at.

    The block fades from its own four edges and rides the Seigaiha wave animation exactly as
    the framed canvas does, because it is the framed canvas: an all-blank body, which leaves
    every cell open.
    """
    h = max(0, int(height))
    if h == 0:
        return []
    return apply_canvas_circle_pattern(
        [""] * h,
        max(1, int(width)),
        background_id=background_id,
        now_ts=now_ts,
        origin=origin,
    )


# ---------------------------------------------------------------------------
# 42-Line Web-UI-Style Bento Showcase Card for Theme & Wagara Studio
# ---------------------------------------------------------------------------


def _clip_ansi_cells(text: str, max_cells: int) -> tuple[str, int]:
    """Clip `text` to at most `max_cells` visual cells while preserving 24-bit ANSI SGR color sequences."""
    if max_cells <= 0:
        return "", 0
    out: list[str] = []
    used = 0
    saw_ansi = False
    for tok in _ANSI_TOKEN_RE.split(text):
        if not tok:
            continue
        if _ANSI_TOKEN_RE.fullmatch(tok):
            out.append(tok)
            saw_ansi = True
            continue
        for ch in tok:
            cw = char_cell_width(ch)
            if cw <= 0:
                continue
            if used + cw > max_cells:
                if saw_ansi:
                    out.append(ANSI_RESET)
                return "".join(out), used
            out.append(ch)
            used += cw
    if saw_ansi:
        out.append(ANSI_RESET)
    return "".join(out), used


def _pad_card_row(content: str, inner_width: int, border_sgr: str, vert_ch: str = "│") -> str:
    """Wrap `content` inside `│ ... │` padded to exact `inner_width` visual cells (preserving ANSI color)."""
    used = visual_cell_width(content)
    if used > inner_width:
        clipped, clipped_used = _clip_ansi_cells(content, inner_width)
        pad = " " * max(0, inner_width - clipped_used)
        return f"{border_sgr}{vert_ch}{ANSI_RESET}{clipped}{pad}{border_sgr}{vert_ch}{ANSI_RESET}"
    pad = " " * (inner_width - used)
    return f"{border_sgr}{vert_ch}{ANSI_RESET}{content}{pad}{border_sgr}{vert_ch}{ANSI_RESET}"


def render_appearance_bento_card(
    theme: BentoTheme,
    bg_spec: WagaraBackgroundSpec,
    *,
    card_width: int = 66,
    card_height: int = 42,
    is_active: bool = False,
    is_default: bool = False,
    focus_mode: str = "theme",
    look_spec: LookStyleSpec | None = None,
) -> list[str]:
    """Render a 42-line Web-UI-Style Bento Card showcasing `look_spec` + `theme` + `bg_spec`."""
    look = look_spec or get_active_look_style()
    outer_w = max(48, card_width)
    inner_w = outer_w - 2
    target_h = max(40, card_height)

    bc = fg_hex(theme.primary)
    pc = fg_hex(theme.primary)
    cc = fg_hex(theme.cream)
    sc = fg_hex(theme.secondary)
    fc = fg_hex(theme.focus)
    ac = fg_hex(theme.action)
    zc = fg_hex(SLOT_DISABLED)
    tc = fg_hex(TEXT_SECONDARY)
    v_ch = look.vert

    if focus_mode == "look":
        card_kind_lbl = "TUI LOOK & FRAME CARD"
        kanji_crest = look.kanji
        main_title = look.name
        sub_text = look.subtitle
        lore_text = f"Architectural frame joinery ({look.tl}{look.horiz}{look.tr} / {look.rule_horiz}{look.rule_top_t}{look.rule_horiz}) paired with {look.pill_open}ON{look.pill_close} pills."
    elif focus_mode == "background":
        card_kind_lbl = "WAGARA BACKGROUND CARD"
        kanji_crest = bg_spec.kanji
        main_title = bg_spec.name
        sub_text = bg_spec.subtitle
        lore_text = bg_spec.lore
    else:
        card_kind_lbl = "COLOR THEME BENTO CARD"
        kanji_crest = theme.kanji
        main_title = theme.name
        sub_text = theme.subtitle
        lore_text = theme.lore

    top_span = f" {pc}狸 {cc}{ANSI_BOLD}{card_kind_lbl}{ANSI_NORMAL_INTENSITY}{bc} "
    top_dashes = max(1, inner_w - 1 - visual_cell_width(top_span))
    top_border = f"{bc}{look.tl}{look.horiz}{top_span}{look.horiz * top_dashes}{look.tr}{ANSI_RESET}"
    bot_border = f"{bc}{look.bl}{look.horiz * inner_w}{look.br}{ANSI_RESET}"
    sec_divider = f"{bc}{look.mid_l}{look.horiz * inner_w}{look.mid_r}{ANSI_RESET}"

    pills: list[str] = []
    if is_active:
        pills.append(f"{fg_hex(STATUS_GREEN)}{ANSI_BOLD}[● ACTIVE]{ANSI_RESET}")
    if is_default:
        pills.append(f"{sc}[DEFAULT]{ANSI_RESET}")
    elif focus_mode == "theme" and not theme.builtin:
        pills.append(f"{fc}[CUSTOM]{ANSI_RESET}")
    pill_str = " ".join(pills)

    title_left = f"  {pc}{kanji_crest}  {cc}{ANSI_BOLD}{main_title}{ANSI_RESET}"
    gap_w = max(1, inner_w - visual_cell_width(title_left) - visual_cell_width(pill_str) - 2)
    title_row = f"{title_left}{' ' * gap_w}{pill_str}  "

    lore_wrapped = textwrap.wrap(lore_text, width=max(30, inner_w - 4))[:2]
    while len(lore_wrapped) < 2:
        lore_wrapped.append("")

    p_ratio = wcag_contrast_on_black(theme.primary)
    c_ratio = wcag_contrast_on_black(theme.cream)

    def _aligned_swatch_row(
        l_hex: str,
        l_label: str,
        l_suffix: str,
        r_hex: str,
        r_label: str,
        r_suffix: str,
        *,
        left_col_cells: int = 32,
    ) -> str:
        """Format a 2-column palette swatch row with exact vertical alignment of both `██` and `#HEX` columns."""
        left_cell = f"  {fg_hex(l_hex)}██{ANSI_RESET} {l_label:<7} {tc}{l_hex}{l_suffix}{ANSI_RESET}"
        pad_mid = " " * max(2, left_col_cells - visual_cell_width(left_cell))
        right_cell = f"{fg_hex(r_hex)}██{ANSI_RESET} {r_label:<6} {tc}{r_hex}{r_suffix}{ANSI_RESET}"
        return f"{left_cell}{pad_mid}{right_cell}"

    body_rows: list[str] = [
        _pad_card_row("", inner_w, bc, v_ch),
        _pad_card_row(title_row, inner_w, bc, v_ch),
        _pad_card_row(f"  {tc}{sub_text[: inner_w - 4]}{ANSI_RESET}", inner_w, bc, v_ch),
        _pad_card_row(f"  {fg_hex(STATUS_GREY)}{lore_wrapped[0]}{ANSI_RESET}", inner_w, bc, v_ch),
        _pad_card_row(f"  {fg_hex(STATUS_GREY)}{lore_wrapped[1]}{ANSI_RESET}", inner_w, bc, v_ch),
        sec_divider,
        _pad_card_row(
            f"  {cc}{ANSI_BOLD}Palette Swatches & WCAG Contrast:{ANSI_RESET}  "
            f"{tc}Look: {cc}{look.kanji} {look.id}{ANSI_RESET}",
            inner_w,
            bc,
            v_ch,
        ),
        _pad_card_row(
            _aligned_swatch_row(
                theme.primary,
                "Primary",
                f" ({p_ratio}:1)",
                theme.cream,
                "Cream",
                f" ({c_ratio}:1)",
            ),
            inner_w,
            bc,
            v_ch,
        ),
        _pad_card_row(
            _aligned_swatch_row(
                theme.secondary,
                "Preset",
                "",
                theme.focus,
                "Focus",
                "",
            ),
            inner_w,
            bc,
            v_ch,
        ),
        _pad_card_row(
            _aligned_swatch_row(
                theme.action,
                "Action",
                "",
                theme.canvas_grey,
                "Wagara",
                f"→{theme.canvas_near_black}",
            ),
            inner_w,
            bc,
            v_ch,
        ),
        _pad_card_row(
            f"  {tc}Sample Pills:{ANSI_RESET} "
            f"{tc}{look.pill_open}{format_status_dot('ok', reset=False)} {cc}ON {tc}{look.pill_close}{ANSI_RESET} "
            f"{tc}{look.pill_open}{format_status_dot('warning', reset=False)} {cc}WARN{tc}{look.pill_close}{ANSI_RESET} "
            f"{fg_hex(STATUS_GREY)}{look.pill_open}○ OFF{look.pill_close}{ANSI_RESET} "
            f"{sc}◆ Preset{ANSI_RESET}  {fc}{look.pointer.strip()} Active{ANSI_RESET}",
            inner_w,
            bc,
            v_ch,
        ),
        sec_divider,
        _pad_card_row(
            f"  {pc}{bg_spec.kanji}{ANSI_RESET} {cc}{ANSI_BOLD}Live Wagara Canvas:{ANSI_RESET} "
            f"{tc}{bg_spec.name} (1-cell halo){ANSI_RESET}",
            inner_w,
            bc,
            v_ch,
        ),
    ]

    footer_section_count = 5
    vp_rows = max(14, target_h - 2 - len(body_rows) - footer_section_count)

    vp_w = max(32, inner_w - 4)
    mini_w = min(38, vp_w - 8)
    mini_x0 = (vp_w - mini_w) // 2
    mini_x1 = mini_x0 + mini_w - 1
    mini_y0 = max(2, (vp_rows - 6) // 2)
    mini_y1 = mini_y0 + 5

    mini_inner = mini_w - 2
    mini_title = f" {pc}薬莢 {cc}{ANSI_BOLD}MINI BENTO{ANSI_NORMAL_INTENSITY}{pc} "
    mini_dashes = max(1, mini_inner - 1 - visual_cell_width(mini_title))
    mini_box_rows = [
        f"{pc}{look.tl}{look.horiz}{mini_title}{look.horiz * mini_dashes}{look.tr}{ANSI_RESET}",
        _pad_card_row(f"{fc}{ANSI_BOLD}{look.pointer}{tc}{look.pill_open}{format_status_dot('ok', reset=False)} {cc}ON {tc}{look.pill_close} {pc}狸 {cc}Chroma Canon{ANSI_RESET}", mini_inner, pc, v_ch),
        _pad_card_row(f"  {fg_hex(STATUS_GREY)}{look.pill_open}○ OFF{look.pill_close} {pc}狸 {cc}Sonic Synthesis{ANSI_RESET}", mini_inner, pc, v_ch),
        _pad_card_row(f"  {sc}◆ {cc}Theme : {theme.name[:16]}{ANSI_RESET}", mini_inner, pc, v_ch),
        _pad_card_row(f"  {ac}▸ {cc}Style : {look.kanji} {look.id} · {bg_spec.id}{ANSI_RESET}", mini_inner, pc, v_ch),
        f"{pc}{look.bl}{look.horiz * mini_inner}{look.br}{ANSI_RESET}",
    ]

    sgr_near = fg_hex(theme.canvas_near_black)
    sgr_mid = fg_hex(theme.canvas_mid)
    sgr_far = fg_hex(theme.canvas_grey)

    for vy in range(vp_rows):
        if mini_y0 <= vy <= mini_y1:
            left_wing: list[str] = []
            for vx in range(mini_x0):
                d_edge = min(vy + 1, vp_rows - vy, vx + 1, mini_x0 - vx)
                g = " " if bg_spec.id == "muji" else wagara_glyph_for_style(bg_spec.id, vx, vy)
                col_sgr = sgr_near if d_edge <= 1 else (sgr_mid if d_edge == 2 else sgr_far)
                left_wing.append(" " if g == " " else f"{col_sgr}{g}{ANSI_RESET}")

            right_wing: list[str] = []
            for vx in range(mini_x1 + 1, vp_w):
                d_edge = min(vy + 1, vp_rows - vy, vp_w - vx, vx - mini_x1)
                g = " " if bg_spec.id == "muji" else wagara_glyph_for_style(bg_spec.id, vx, vy)
                col_sgr = sgr_near if d_edge <= 1 else (sgr_mid if d_edge == 2 else sgr_far)
                right_wing.append(" " if g == " " else f"{col_sgr}{g}{ANSI_RESET}")

            row_str = f"  {''.join(left_wing)}{mini_box_rows[vy - mini_y0]}{''.join(right_wing)}  "
            body_rows.append(_pad_card_row(row_str, inner_w, bc, v_ch))
        else:
            chars: list[str] = []
            for vx in range(vp_w):
                d_vp = min(vy + 1, vp_rows - vy, vx + 1, vp_w - vx)
                dx_box = max(mini_x0 - vx, 0, vx - mini_x1)
                dy_box = max(mini_y0 - vy, 0, vy - mini_y1)
                d_box = max(dx_box, dy_box)
                dist = min(d_vp, d_box)
                g = " " if bg_spec.id == "muji" else wagara_glyph_for_style(bg_spec.id, vx, vy)
                col_sgr = sgr_near if dist <= 1 else (sgr_mid if dist == 2 else sgr_far)
                chars.append(" " if g == " " else f"{col_sgr}{g}{ANSI_RESET}")
            body_rows.append(_pad_card_row(f"  {''.join(chars)}  ", inner_w, bc, v_ch))

    body_rows.extend(
        [
            sec_divider,
            _pad_card_row(
                f"  {fc}▸ Space / Enter:{ANSI_RESET} {cc}Activate {focus_mode.title()} live{ANSI_RESET}",
                inner_w,
                bc,
                v_ch,
            ),
            _pad_card_row(
                f"  {sc}◆ l/a/w/r/n    :{ANSI_RESET} {tc}Look · Anim · Waves · Rain · New{ANSI_RESET}",
                inner_w,
                bc,
                v_ch,
            ),
            _pad_card_row(
                f"  {ac}↕ Right Scroll :{ANSI_RESET} {cc}PgDn/PgUp{tc} or {cc}←/→{tc} ({target_h} lines){ANSI_RESET}",
                inner_w,
                bc,
                v_ch,
            ),
            _pad_card_row(
                f"  {zc}Card Geometry  : {outer_w}×{target_h} Card · Look={look.id} · Built-in={theme.builtin if focus_mode == 'theme' else True}{ANSI_RESET}",
                inner_w,
                bc,
                v_ch,
            ),
        ]
    )

    return [top_border, *body_rows, bot_border]


def compute_responsive_list_width(total_cols: int, *, min_right_cols: int = 54) -> int:
    """Compute baseline left-pane width (expanded dynamically by `vt_tui` when Bentos need more room)."""
    if total_cols < 80:
        return max(38, total_cols // 2)
    gutter = compute_pane_gutter(total_cols - 1)
    available_left = total_cols - min_right_cols - 2 * gutter - 2
    return max(54, min(86, available_left))
