"""Drawing the COMPUTE dashboard: timeline zoom slider, grouped Bento boxes, per-scope charts.

`compute.ComputePanel` owns the numbers; this module owns the pixels. `render_panel` is a pure
function of the `ComputeView` it is handed — no hardware, no state — so a test can pin a frame
by building one.

The five timeline zoom stops (`DAILY`, `WEEKLY`, `MONTHLY`, `QUARTERLY`, `YEARLY`) slide along
one continuous horizontal zoom line with vertical tick bars (`│` / `┃`) for each stop, and the
metrics below are grouped into Tanukura Bento boxes by meaning:

- `DAILY` — live box health (Devices, Utilization, Latency & Queue, Power & Health, Usage & Cost).
- `WEEKLY` — 7-day rollup (Routing, Efficiency, Quality, Spend).
- `MONTHLY` — 30-day economics (Unit Cost, Capacity & Drift, Reliability).
- `QUARTERLY` — 90-day quarter pace (Quarter Pace, Economics, Capacity & SLA).
- `YEARLY` — 12-month trajectory (TCO Waterfall, Trajectory, Fleet & Strategy).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tanukura_tui.canvas import (
    default_role_sgr,
    render_diverging_bar,
    render_meter_bar,
    render_multi_series_chart,
    render_sparkline,
    render_stacked_bar,
    render_threshold_meter,
    role_for_percent,
)
from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    apply_canvas_circle_pattern,
    fg_hex,
    get_active_look_style,
    get_active_theme,
    get_bento_gap_cols,
    get_bento_gap_rows,
    get_tensor_bento_order,
    is_tensor_bento_enabled,
    is_tensor_legend_shown,
    visual_cell_width,
)

if TYPE_CHECKING:
    from tanukura_tui.compute import ComputeDevice, ComputeView
    from tanukura_tui.console_deck import ConsoleDeckState

SCOPES: tuple[str, ...] = ("daily", "weekly", "monthly", "quarterly", "yearly")
SCOPE_TABS: dict[str, str] = {
    "daily": "DAILY",
    "weekly": "WEEKLY",
    "monthly": "MONTHLY",
    "quarterly": "QUARTERLY",
    "yearly": "YEARLY",
}
SCOPE_SHORT: dict[str, str] = {
    "daily": "D",
    "weekly": "W",
    "monthly": "M",
    "quarterly": "Q",
    "yearly": "Y",
}

# Tall enough for top 24-row Console Deck + vertically spaced Bento boxes & VRAM breakdowns.
MAX_ROWS = 190

# Maximum inner text width for each Bento box (120 chars), plus 4 cols for borders & side padding.
BENTO_MAX_TEXT_WIDTH = 120
BENTO_MAX_OUTER_WIDTH = BENTO_MAX_TEXT_WIDTH + 4
BENTO_MAX_GAP_ROWS = 4
LEGEND_OUTER_WIDTH = 34
LEGEND_GAP_COLS = 2
LEGEND_MIN_SIDE_BY_SIDE_WIDTH = 96
_LABEL_COL_MAX = 12
_VALUE_COL_MAX = 9

SCOPE_BADGE: dict[str, str] = {
    "daily": "24H",
    "weekly": "7D",
    "monthly": "30D",
    "quarterly": "90D",
    "yearly": "12M",
}

# The yearly waterfall's cost stack, in the order the bill arrives.
TCO_KEYS: tuple[str, ...] = ("tco_capex", "tco_power", "tco_cooling", "tco_network", "tco_ops", "tco_cloud")


@dataclass(frozen=True)
class MetricSpec:
    """One number on the dashboard: its name, its unit, and where it starts to hurt."""

    label: str
    unit: str = ""
    scale: float | None = None
    warn: float | None = None
    crit: float | None = None
    decimals: int | None = None  # 14.5 rps and 99.91% uptime are not `14` and `100%`

    @property
    def warn_ratio(self) -> float | None:
        return self._ratio(self.warn)

    @property
    def crit_ratio(self) -> float | None:
        return self._ratio(self.crit)

    def _ratio(self, value: float | None) -> float | None:
        if value is None or not self.scale:
            return None
        return max(0.0, min(1.0, float(value) / self.scale))


METRICS: dict[str, MetricSpec] = {
    # daily — the live box
    "rps": MetricSpec("rps", decimals=1),
    "ttft_p50": MetricSpec("ttft p50", "ms", scale=1200, warn=400, crit=900),
    "ttft_p95": MetricSpec("ttft p95", "ms", scale=2000, warn=700, crit=1500),
    "ttft_p99": MetricSpec("ttft p99", "ms", scale=3000, warn=1000, crit=2400),
    "itl": MetricSpec("itl", "ms", scale=120, warn=50, crit=100),
    "queue": MetricSpec("queue", scale=64, warn=32, crit=52),
    "kv": MetricSpec("kv cache", "%", scale=100, warn=85, crit=95),
    "evictions": MetricSpec("evict"),
    "preemptions": MetricSpec("preempt"),
    "vram": MetricSpec("vram", "%", scale=100, warn=85, crit=95),
    "bandwidth": MetricSpec("bandwidth", "%", scale=100, warn=85, crit=95),
    "sm": MetricSpec("sm", "%", scale=100, warn=85, crit=95),
    "fabric": MetricSpec("fabric", "%", scale=100, warn=85, crit=95),
    "power": MetricSpec("power", "W", scale=600, warn=450, crit=560),
    "temp": MetricSpec("temp", "°C", scale=100, warn=80, crit=90),
    "throttle": MetricSpec("throttle"),
    "errors": MetricSpec("errors", "%", scale=10, warn=1, crit=5),
    "oom": MetricSpec("oom"),
    "fallback": MetricSpec("fallback", "%", scale=100, warn=25, crit=60),
    "cost": MetricSpec("cost", "$"),
    "kwh": MetricSpec("kwh", "kWh"),
    "tokens": MetricSpec("tokens", "tok"),
    # weekly — where the work went, and what it cost to move it
    "cache_hit": MetricSpec("cache hit", "%", scale=100.0),
    "spec_accept": MetricSpec("spec accept", "%", scale=100.0),
    "vram_avg": MetricSpec("vram avg", "%", scale=100, warn=85, crit=95),
    "vram_peak": MetricSpec("vram peak", "%", scale=100, warn=85, crit=95),
    "sm_avg": MetricSpec("sm avg", "%", scale=100.0),
    "sm_peak": MetricSpec("sm peak", "%", scale=100.0),
    "idle": MetricSpec("idle", "%", scale=100.0),
    "stall": MetricSpec("stall", "%", scale=100.0),
    "dataloader": MetricSpec("dl stall", "%", scale=100.0),
    "eval_pass": MetricSpec("eval", "%", scale=100.0),
    "schema_fail": MetricSpec("schema fail", "%", scale=10, warn=1, crit=5),
    "tool_retry": MetricSpec("tool retry", "%", scale=20, warn=5, crit=15),
    "len_shift": MetricSpec("len shift", "%", scale=100.0),
    "spend": MetricSpec("spend", "$"),
    "budget": MetricSpec("budget", "$"),
    "cost_task": MetricSpec("$/task", "$", decimals=3),
    # monthly — unit economics and headroom
    "cost_per_m_in": MetricSpec("$/1M in", "$"),
    "cost_per_m_out": MetricSpec("$/1M out", "$"),
    "cost_per_user": MetricSpec("$/user", "$"),
    "margin": MetricSpec("margin", "%", scale=100.0),
    "peak_mean": MetricSpec("peak/mean", "×", scale=5, warn=3, crit=4.5),
    "headroom": MetricSpec("headroom", "ms"),
    "storage_growth": MetricSpec("store growth", "%", scale=50, warn=20, crit=40),
    "drift": MetricSpec("drift", "%", scale=20, warn=5, crit=15),
    "retrain": MetricSpec("retrain"),
    "uptime": MetricSpec("uptime", "%", decimals=2),
    "incidents": MetricSpec("incidents"),
    "rate_limits": MetricSpec("rate limits"),
    # quarterly — 90-day quarter rollup
    "tokens_qtd": MetricSpec("tokens qtd", "tok"),
    # yearly — the bill, the box, and the trend
    "tokens_ytd": MetricSpec("tokens ytd", "tok"),
    "perf_watt": MetricSpec("perf/W", "%"),
    "depreciation": MetricSpec("depreciation", "%", scale=100.0),
    "failures": MetricSpec("failures"),
    "repairs": MetricSpec("repairs"),
    "growth": MetricSpec("growth", "%", scale=100.0),
    "seasonal_peak": MetricSpec("seasonal", "×"),
    "build": MetricSpec("build", "×"),
    "rent": MetricSpec("rent", "×"),
    "api": MetricSpec("api", "×"),
    "commitments": MetricSpec("commitments", "$"),
    "tco_capex": MetricSpec("capex", "$"),
    "tco_power": MetricSpec("power", "$"),
    "tco_cooling": MetricSpec("cooling", "$"),
    "tco_network": MetricSpec("network", "$"),
    "tco_ops": MetricSpec("ops", "$"),
    "tco_cloud": MetricSpec("cloud", "$"),
}

SCOPE_METRICS: dict[str, tuple[str, ...]] = {
    "daily": (
        "rps",
        "ttft_p50",
        "ttft_p95",
        "ttft_p99",
        "itl",
        "queue",
        "kv",
        "evictions",
        "preemptions",
        "vram",
        "bandwidth",
        "sm",
        "fabric",
        "power",
        "temp",
        "throttle",
        "errors",
        "oom",
        "fallback",
        "cost",
        "kwh",
        "tokens",
    ),
    "weekly": (
        "cache_hit",
        "spec_accept",
        "vram_avg",
        "vram_peak",
        "sm_avg",
        "sm_peak",
        "idle",
        "stall",
        "dataloader",
        "eval_pass",
        "schema_fail",
        "tool_retry",
        "len_shift",
        "kwh",
        "spend",
        "budget",
        "cost_task",
    ),
    "monthly": (
        "cost_per_user",
        "margin",
        "peak_mean",
        "headroom",
        "storage_growth",
        "drift",
        "retrain",
        "uptime",
        "incidents",
        "rate_limits",
    ),
    "quarterly": (
        "tokens_qtd",
        "cost_per_user",
        "margin",
        "spend",
        "budget",
        "peak_mean",
        "headroom",
        "growth",
        "uptime",
        "incidents",
        "drift",
        "retrain",
        "commitments",
    ),
    "yearly": (
        "tokens_ytd",
        "perf_watt",
        "depreciation",
        "failures",
        "repairs",
        "growth",
        "seasonal_peak",
        "build",
        "rent",
        "api",
        "commitments",
    ),
}


@dataclass(frozen=True)
class BentoGroup:
    """One semantic Bento box inside a timeline zoom level."""

    kanji: str
    title: str
    keys: tuple[str, ...]
    chart: str | None = None


SCOPE_GROUPS: dict[str, tuple[BentoGroup, ...]] = {
    "daily": (
        BentoGroup("波", "UTILIZATION", ("sm", "vram", "bandwidth", "fabric"), "daily_sm"),
        BentoGroup(
            "速",
            "LATENCY & QUEUE",
            (),
            "daily_latency_visual",
        ),
        BentoGroup("熱", "POWER & HEALTH", ("power", "temp", "throttle", "errors", "oom", "fallback")),
        BentoGroup("金", "USAGE & COST", ("tokens", "cost", "kwh")),
    ),
    "weekly": (
        BentoGroup("路", "ROUTING", (), "weekly_routing"),
        BentoGroup(
            "効",
            "EFFICIENCY",
            ("cache_hit", "spec_accept", "vram_avg", "vram_peak", "sm_avg", "sm_peak", "idle", "stall", "dataloader"),
        ),
        BentoGroup("質", "QUALITY", ("eval_pass", "schema_fail", "tool_retry", "len_shift")),
        BentoGroup("金", "SPEND", ("spend", "budget", "cost_task", "kwh")),
    ),
    "monthly": (
        BentoGroup("単", "UNIT COST", ("cost_per_user", "margin"), "monthly_unit"),
        BentoGroup("余", "CAPACITY & DRIFT", ("peak_mean", "headroom", "storage_growth", "drift", "retrain")),
        BentoGroup("信", "RELIABILITY", ("uptime", "incidents", "rate_limits")),
    ),
    "quarterly": (
        BentoGroup("期", "QUARTER PACE", ("tokens_qtd",), "quarterly_pace"),
        BentoGroup("単", "ECONOMICS", ("cost_per_user", "margin", "spend", "budget", "commitments"), "monthly_unit"),
        BentoGroup("余", "CAPACITY & SLA", ("peak_mean", "headroom", "growth", "uptime", "incidents", "drift", "retrain")),
    ),
    "yearly": (
        BentoGroup("総", "TCO WATERFALL", (), "yearly_tco"),
        BentoGroup("勢", "TRAJECTORY", ("tokens_ytd", "growth", "seasonal_peak", "perf_watt")),
        BentoGroup("資", "FLEET & STRATEGY", ("depreciation", "failures", "repairs", "build", "rent", "api", "commitments")),
    ),
}


# -- small drawing helpers ----------------------------------------------------
def _pad(text: str, width: int) -> str:
    """Pad to `width` visible cells, truncating first: the drawer never overflows a column."""
    clipped = truncate_ansi_cells(text, width)
    return clipped + " " * max(0, width - visual_cell_width(clipped))


def _label(text: str) -> str:
    return f"{fg_hex(get_active_theme().cream)}{text}{ANSI_RESET}"


def _value(text: str, role: str = "primary") -> str:
    return f"{default_role_sgr(role)}{text}{ANSI_RESET}"


def _compact(value: float) -> str:
    """`222k` / `1.8M` — token totals are read at a glance, not to the last digit."""
    count = float(value)
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(count) >= limit:
            scaled = count / limit
            return f"{scaled:.0f}{suffix}" if abs(scaled) >= 100 else f"{scaled:.1f}{suffix}"
    return f"{count:.0f}"


def _format(value: float, spec: MetricSpec) -> str:
    """One number in its own unit, kept short enough to sit beside a meter.

    A percentage under ten keeps a decimal (`0.4%` of requests failing is not `0%`), and a
    count drops the decimal it never needed (`preempt 3`, not `3.0`).
    """
    unit = spec.unit
    if spec.decimals is not None:
        return f"{value:.{spec.decimals}f}{unit}"
    if unit == "%":
        return f"{value:.1f}%" if 0 < abs(value) < 10 else f"{value:.0f}%"
    if unit == "$":
        return f"${value:,.2f}" if abs(value) < 1000 else f"${value:,.0f}"
    if unit == "ms":
        if abs(value) >= 10_000:
            return f"{value / 1000.0:.1f}s"
        return f"{value:.0f}ms"
    if unit == "W":
        return f"{value:.0f}W"
    if unit == "kWh":
        return f"{value:.1f}kWh"
    if unit == "×":
        return f"{value:.1f}×"
    if unit == "°C":
        return f"{value:.0f}°"
    if unit == "tok":
        return _compact(value)
    if float(value).is_integer():
        return f"{value:.0f}"
    return f"{value:.1f}" if abs(value) < 100 else f"{value:.0f}"


def _windowed(labels: Sequence[str], active: int, width: int) -> list[tuple[int, str]]:
    """Keep the active label and as many neighbours as fit, dropping the far ones first."""
    budget = max(0, int(width))
    chosen: dict[int, str] = {}
    for index in sorted(range(len(labels)), key=lambda i: (abs(i - active), i)):
        cost = visual_cell_width(labels[index]) + (2 if index == active else 0)
        cost += 1 if chosen else 0
        if cost <= budget:
            chosen[index] = labels[index]
            budget -= cost
    return sorted(chosen.items())


# -- bento boxes & timeline zoom ----------------------------------------------
def _metric_columns(width: int) -> tuple[int, int, int]:
    """Fixed `(label_w, bar_w, value_w)` grid so every graph & single-value aligns on one vertical axis.

    `value_w` reserves enough space on the right for the widest red value (`3000ms`, `$12,130`,
    `120/128G`) so bars never shrink or shift as numbers change.
    """
    w = max(8, int(width))
    if w >= 72:
        label_w = 16
        value_w = _VALUE_COL_MAX
    elif w >= 30:
        label_w = _LABEL_COL_MAX
        value_w = _VALUE_COL_MAX
    elif w >= 20:
        label_w = 9
        value_w = 7
    else:
        label_w = max(4, w // 3)
        value_w = max(4, w // 4)
    bar_w = max(0, w - label_w - 1 - 1 - value_w)
    return label_w, bar_w, value_w


def _short_device_name(name: str) -> str:
    """Trim noisy vendor prefixes (`NVIDIA GeForce RTX 5060 Ti` → `RTX 5060 Ti`) so the model fits."""
    clean = str(name or "").strip()
    for prefix in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon ", "Intel Arc "):
        if clean.lower().startswith(prefix.lower()) and len(clean) > len(prefix):
            return clean[len(prefix) :].strip()
    return clean


def _padded_label(text: str, label_w: int) -> str:
    clipped = truncate_ansi_cells(text, label_w)
    pad = " " * max(0, label_w - visual_cell_width(clipped))
    return f"{_label(clipped)}{pad}"


def _red(text: str, *, bold: bool = False) -> str:
    primary = fg_hex(get_active_theme().primary)
    if bold:
        return f"{ANSI_BOLD}{primary}{text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
    return f"{primary}{text}{ANSI_RESET}"


def _timeline_layout(width: int) -> tuple[list[str], list[int], list[int]] | None:
    """Stationary `(labels, starts, centers)` for the 5 timeline stops, independent of active scope.

    Every slot reserves 2 cells for `[` and `]` so enabling brackets never shifts any word.
    Slot 0 (`DAILY`) starts 1 char right of column 0, and slot 4 (`YEARLY`) sits flush to the
    right edge (1 char right of the old inset margin) so brackets toggle cleanly in place.
    """
    w = max(1, int(width))
    full_labels = [SCOPE_TABS[key] for key in SCOPES]
    short_labels = [SCOPE_SHORT[key] for key in SCOPES]

    for labels in (full_labels, short_labels):
        slot_widths = [len(text) + 2 for text in labels]
        # Start slot 0 at col 1 (DAILY moved right 1 char), end slot 4 at col w (YEARLY moved right 1 char).
        start_0 = 1
        needed = start_0 + sum(slot_widths) + (len(labels) - 1)
        if w >= needed:
            slack = (w - start_0) - sum(slot_widths)
            gaps = len(labels) - 1
            base_gap, rem = divmod(slack, gaps)
            starts: list[int] = []
            cursor = start_0
            for idx, sw in enumerate(slot_widths):
                starts.append(cursor)
                cursor += sw
                if idx < gaps:
                    cursor += base_gap + (1 if idx < rem else 0)
            centers = [starts[idx] + slot_widths[idx] // 2 for idx in range(len(labels))]
            return labels, starts, centers
    return None


def _tick_positions(count: int, width: int) -> list[int]:
    """Column indices for `count` vertical bars, locked to the stationary timeline labels when they fit."""
    layout = _timeline_layout(width)
    if layout is not None and len(layout[2]) == count:
        return layout[2]
    if count <= 1 or width <= 1:
        return [0] * max(0, count)
    margin = 1 if width >= count * 2 + 1 else 0
    left = margin
    right = max(left, width - 1 - margin)
    return [left + round((right - left) * i / (count - 1)) for i in range(count)]


def scope_row(scope: str, width: int) -> str:
    """Stationary timeline labels (`DAILY WEEKLY MONTHLY QUARTERLY YEARLY`), brackets toggle in place."""
    active = SCOPES.index(scope) if scope in SCOPES else 0
    theme = get_active_theme()
    cream = fg_hex(theme.cream)

    layout = _timeline_layout(width)
    if layout is not None:
        labels, starts, _ = layout
        pieces: list[str] = []
        cursor = 0
        for idx, text in enumerate(labels):
            if starts[idx] > cursor:
                pieces.append(" " * (starts[idx] - cursor))
            if idx == active:
                pieces.append(_red(f"[{text}]", bold=True))
            else:
                pieces.append(f"{cream} {text} {ANSI_RESET}")
            cursor = starts[idx] + len(text) + 2
        return _pad("".join(pieces), width)

    # Very narrow drawer (< 16 cols): window around the active stop so it never clips.
    full_labels = [SCOPE_TABS[key] for key in SCOPES]
    parts = [
        _red(f"[{text}]", bold=True) if index == active else f"{cream}{text}{ANSI_RESET}"
        for index, text in _windowed(full_labels, active, width)
    ]
    return _pad(" ".join(parts), width)


def timeline_zoom_track(scope: str, width: int) -> str:
    """One continuous horizontal zoom line with vertical bars aligned under Day, Week, Month, Quarter, Year."""
    w = max(1, int(width))
    active = SCOPES.index(scope) if scope in SCOPES else 0
    theme = get_active_theme()
    positions = _tick_positions(len(SCOPES), w)
    active_col = positions[active]
    pos_set = set(positions)
    primary = fg_hex(theme.primary)
    cream = fg_hex(theme.cream)
    muted = default_role_sgr("muted")

    cells: list[str] = []
    for col in range(w):
        if col == active_col:
            cells.append(f"{ANSI_BOLD}{primary}┃{ANSI_NORMAL_INTENSITY}{ANSI_RESET}")
        elif col in pos_set:
            colour = primary if col < active_col else cream
            cells.append(f"{colour}│{ANSI_RESET}")
        elif col < active_col:
            cells.append(f"{primary}━{ANSI_RESET}")
        else:
            cells.append(f"{muted}─{ANSI_RESET}")
    return _pad("".join(cells), w)


def bento_box(
    kanji: str,
    title: str,
    body: Sequence[str],
    width: int,
    *,
    active: bool = False,
) -> list[str]:
    """Wrap a semantic group of rows in a Tanukura Bento box honouring the active look & theme."""
    w = max(8, int(width))
    if w < 16:
        return [_pad(row, w) for row in body]

    theme = get_active_theme()
    look = get_active_look_style()
    bc = fg_hex(theme.primary) if active else default_role_sgr("muted")
    tl = look.tl if active else look.inactive_tl
    tr = look.tr if active else look.inactive_tr
    bl = look.bl if active else look.inactive_bl
    br = look.br if active else look.inactive_br
    hz = look.horiz if active else look.inactive_horiz
    vt = look.vert if active else look.inactive_vert

    inner = w - 2
    left_dashes = 1
    kanji_w = visual_cell_width(kanji)
    max_title = max(1, inner - left_dashes - kanji_w - 4)
    shown_title = title
    if visual_cell_width(shown_title) > max_title:
        shown_title = truncate_ansi_cells(shown_title, max(1, max_title - 1)).rstrip() + "…"
    heading_weight = ANSI_BOLD if active else ""
    title_span = (
        f" {fg_hex(theme.primary)}{kanji} "
        f"{heading_weight}{fg_hex(theme.cream)}{shown_title}{ANSI_NORMAL_INTENSITY}{bc} "
    )
    title_cells = visual_cell_width(title_span)
    right_dashes = max(0, inner - left_dashes - title_cells)
    if left_dashes + title_cells + right_dashes > inner:
        top = _pad(f"{bc}{tl}{hz}{title_span}{tr}{ANSI_RESET}", w)
    else:
        top = f"{bc}{tl}{hz * left_dashes}{title_span}{hz * right_dashes}{tr}{ANSI_RESET}"

    pad_x = 1 if inner >= 20 else 0
    content_w = max(1, inner - 2 * pad_x)
    side_pad = " " * pad_x
    rows = [top]
    for row in body:
        clipped = _pad(row, content_w)
        rows.append(f"{bc}{vt}{ANSI_RESET}{side_pad}{clipped}{side_pad}{bc}{vt}{ANSI_RESET}")
    rows.append(f"{bc}{bl}{hz * inner}{br}{ANSI_RESET}")
    return rows


def _box_content_width(width: int) -> int:
    """Usable text width inside `bento_box(..., width)`."""
    if width < 16:
        return width
    inner = width - 2
    pad_x = 1 if inner >= 20 else 0
    return max(1, inner - 2 * pad_x)


def year_row(tokens_by_month: Sequence[int], width: int) -> str:
    """The year at the top, by month of overall tokens used, aligned with the graph column."""
    months = [int(value) for value in tokens_by_month][:12]
    if not months or sum(months) <= 0:
        return ""
    label_w, bar_w, value_w = _metric_columns(width)
    tail = f"{_compact(sum(months))} tok"
    if bar_w >= 6:
        spark = render_sparkline(months, bar_w, min_val=0.0, role="primary")
        val = truncate_ansi_cells(tail, value_w).rjust(value_w)
        return _pad(f"{_padded_label('ytd', label_w)} {spark} {_red(val)}", width)
    spark_width = width - 4
    if spark_width < 4:
        return ""
    spark = render_sparkline(months, spark_width, min_val=0.0, role="primary")
    return _pad(f"{_label('ytd')} {spark}", width)


def _device_short_label(device: ComputeDevice, max_width: int) -> str:
    """Compact identifier for a VRAM device (`gpu0`, `gb10-1 r0`), keeping its TP rank visible."""
    mark = "◈" if device.remote else "▌"
    rank_suffix = f" {device.tp_rank}" if device.tp_rank else ""
    name_room = max(2, max_width - 2 - len(rank_suffix))
    short_name = truncate_ansi_cells(device.name, name_room)
    return f"{mark} {short_name}{rank_suffix}"


def _device_effective_tps(device: ComputeDevice) -> float:
    """Live tok/s for a device (explicit `tps`, or derived from `1000 / inter_token_ms`)."""
    if device.tps > 0.0:
        return float(device.tps)
    if device.inter_token_ms > 0.0:
        return round(1000.0 / float(device.inter_token_ms), 1)
    return 0.0


def _device_detail_parts(device: ComputeDevice) -> list[str]:
    live_tps = _device_effective_tps(device)
    tps_tag = ""
    if live_tps > 0.0 and device.avg_tps > 0.0:
        tps_tag = f"{live_tps:.1f} t/s (avg {device.avg_tps:.1f})"
    elif live_tps > 0.0:
        tps_tag = f"{live_tps:.1f} t/s"
    elif device.avg_tps > 0.0:
        tps_tag = f"avg {device.avg_tps:.1f} t/s"
    return [
        part
        for part in (
            f"sm {device.sm_pct:.0f}%",
            f"{device.power_w:.0f}W" if device.power_w > 0 else "",
            device.temp_label,
            device.throttle_label,
            tps_tag,
            device.model,
        )
        if part
    ]


def device_row(device: ComputeDevice, width: int) -> str:
    """Aligned VRAM bar row for one device, sharing the exact left graph & right red value columns."""
    label_w, bar_w, value_w = _metric_columns(width)
    mark = "◈" if device.remote else "▌"
    rank_suffix = f" {device.tp_rank}" if device.tp_rank else ""
    name_room = max(2, label_w - 2 - len(rank_suffix))
    short_name = truncate_ansi_cells(_short_device_name(device.name), name_room)
    plain_label = f"{mark} {short_name}{rank_suffix}"
    pad = " " * max(0, label_w - visual_cell_width(plain_label))
    prefix = f"{default_role_sgr('focus')}{mark}{ANSI_RESET} {_label(short_name + rank_suffix)}{pad}"

    val_text = device.vram_label or f"{device.sm_pct:.0f}%"
    if bar_w >= 3:
        ratio = device.vram_ratio if device.vram_total_gb > 0 else (device.sm_pct / 100.0)
        bar = render_threshold_meter(
            ratio,
            bar_w,
            warn_ratio=0.85,
            crit_ratio=0.95,
            role=role_for_percent(ratio * 100.0),
        )
        right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
        return _pad(f"{prefix} {bar} {_red(right_val)}", width)
    return _pad(f"{prefix} {_red(val_text)}", width)


def _device_entry_rows(device: ComputeDevice, width: int) -> list[str]:
    """One aligned VRAM bar row plus a clean aligned telemetry sub-line (`sm% · W · °C ⚡`)."""
    rows = [device_row(device, width)]
    details = _device_detail_parts(device)
    if details and width >= 22:
        label_w, _, _ = _metric_columns(width)
        indent = " " * (label_w + 1)
        detail_text = " · ".join(details)
        rows.append(_pad(f"{indent}{_value(detail_text, 'muted')}", width))
    return rows


def device_rows(view: ComputeView, width: int) -> list[str]:
    """Flat per-device rows (kept for callers inspecting device rendering directly)."""
    rows: list[str] = []
    for device in view.devices:
        rows.extend(_device_entry_rows(device, width))
    return rows


def _device_groups(devices: Sequence[ComputeDevice]) -> list[tuple[str, str, list[ComputeDevice], bool]]:
    """Break VRAM devices into Local GPU(s), each Tensor-Parallel (TP) group, and standalone remote nodes."""
    local: list[ComputeDevice] = []
    tp_order: list[str] = []
    tp_buckets: dict[str, list[ComputeDevice]] = {}
    remote_single: list[ComputeDevice] = []

    for device in devices:
        if device.group:
            if device.group not in tp_buckets:
                tp_order.append(device.group)
                tp_buckets[device.group] = []
            tp_buckets[device.group].append(device)
        elif device.remote:
            remote_single.append(device)
        else:
            local.append(device)

    groups: list[tuple[str, str, list[ComputeDevice], bool]] = []
    if local:
        base = "LOCAL GPU" if len(local) == 1 else "LOCAL GPUS"
        model_tag = next((d.model for d in local if d.model), "")
        title = f"{base} · {model_tag}" if model_tag else base
        groups.append(("器", title, local, False))
    for grp_name in tp_order:
        members = tp_buckets[grp_name]
        base = grp_name if "TP" in grp_name.upper() else f"{grp_name} · TP"
        model_tag = next((d.model for d in members if d.model), "")
        title = f"{base} · {model_tag}" if model_tag else base
        groups.append(("双", title, members, True))
    if remote_single:
        base = "REMOTE VRAM" if len(remote_single) == 1 else "REMOTE VRAM NODES"
        model_tag = next((d.model for d in remote_single if d.model), "")
        title = f"{base} · {model_tag}" if model_tag else base
        groups.append(("遠", title, remote_single, False))
    return groups


def _tp_total_rows(members: Sequence[ComputeDevice], width: int, *, tp_live_tps: float = 0.0, tp_avg_tps: float = 0.0) -> list[str]:
    """Combined VRAM bar for a Tensor-Parallel group (`tp total`) plus VRAM-sum + TP tok/s sub-line."""
    row = _tp_total_row(members, width)
    if row is None:
        return []
    rows = [row]
    if width >= 22:
        label_w, _, _ = _metric_columns(width)
        indent = " " * (label_w + 1)
        vram_sum_parts = " + ".join(f"{d.vram_used_gb:.0f}G" for d in members)
        used_total = sum(d.vram_used_gb for d in members)
        # If explicit TP tok/s wasn't passed, sum per-rank shares (or take max when shared).
        live_tp = tp_live_tps if tp_live_tps > 0.0 else sum(_device_effective_tps(d) for d in members)
        avg_tp = tp_avg_tps if tp_avg_tps > 0.0 else sum(d.avg_tps for d in members if d.avg_tps > 0.0)
        parts = [f"{vram_sum_parts} = {used_total:.0f}G TP"]
        if live_tp > 0.0:
            parts.append(f"{live_tp:.1f} t/s")
        if avg_tp > 0.0:
            parts.append(f"tp avg {avg_tp:.1f} t/s")
        rows.append(_pad(f"{indent}{_value(' · '.join(parts), 'muted')}", width))
    return rows


def _fmt_tok_short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(int(n))


def _cart_throughput_rows(view: ComputeView, width: int) -> list[str]:
    """Per-VRAM, per-TP-group, and overall Cart standard LLM tok/s (pp prefill · tg decode · e2e · tpot)."""
    if not view.devices:
        return []
    sample = view.sample
    label_w, bar_w, value_w = _metric_columns(width)
    indent = " " * (label_w + 1)
    tps_avgs = view.tps_avg_by_device or {}

    local_devs = [d for d in view.devices if not d.remote and not d.group]
    tp_groups: dict[str, list[ComputeDevice]] = {}
    tp_order: list[str] = []
    remote_singles: list[ComputeDevice] = []
    for d in view.devices:
        if d.group:
            if d.group not in tp_groups:
                tp_order.append(d.group)
                tp_groups[d.group] = []
            tp_groups[d.group].append(d)
        elif d.remote:
            remote_singles.append(d)

    entries: list[tuple[str, str, float, str, str]] = []  # (mark, label, bar_val, detail, role)

    local_avg_vals: list[float] = []
    for dev in local_devs:
        pp = (sample.cart_local_prefill_tps if sample and sample.cart_local_prefill_tps > 0.0 else 0.0) or dev.prefill_tps
        tg = (sample.cart_local_decode_tps if sample and sample.cart_local_decode_tps > 0.0 else 0.0) or dev.decode_tps or (
            sample.cart_local_tps if sample and sample.cart_local_tps > 0.0 else 0.0
        ) or _device_effective_tps(dev)
        e2e = sample.cart_local_e2e_tps if sample and sample.cart_local_e2e_tps > 0.0 else 0.0
        avg = (sample.cart_local_avg_tps if sample and sample.cart_local_avg_tps > 0.0 else 0.0) or dev.avg_tps or tps_avgs.get(dev.name, 0.0)
        tpot = (sample.cart_local_tpot_ms if sample and sample.cart_local_tpot_ms > 0.0 else 0.0) or (
            round(1000.0 / tg, 1) if tg > 0.0 else 0.0
        )
        if avg > 0.0:
            local_avg_vals.append(avg)
        elif tg > 0.0:
            local_avg_vals.append(tg)
        turns = sample.cart_local_turns if sample else 0
        in_tok = sample.cart_local_in_tok if sample else 0
        out_tok = sample.cart_local_out_tok if sample else 0
        det = [
            f"pp {pp:.0f}" if pp > 0.0 else "",
            f"tg {tg:.1f} (avg {avg:.1f})" if (tg > 0.0 and avg > 0.0) else (f"tg {tg:.1f}" if tg > 0.0 else f"avg {avg:.1f} t/s"),
            f"e2e {e2e:.1f}" if e2e > 0.0 else "",
            f"tpot {tpot:.1f}ms" if tpot > 0.0 else "",
            f"in {_fmt_tok_short(in_tok)} out {_fmt_tok_short(out_tok)}" if (in_tok or out_tok) else "",
            f"{turns}t" if turns > 0 else (f"VRAM {dev.vram_label}" if dev.vram_label else ""),
        ]
        entries.append(("▌", _short_device_name(dev.name), tg or avg, " · ".join(p for p in det if p), "ok"))

    sparks_avg_vals: list[float] = []
    for grp_name in tp_order:
        members = tp_groups[grp_name]
        tp_pp = sample.cart_sparks_prefill_tps if sample and sample.cart_sparks_prefill_tps > 0.0 else sum(
            m.prefill_tps for m in members
        )
        tp_tg = (sample.cart_sparks_decode_tps if sample and sample.cart_sparks_decode_tps > 0.0 else 0.0) or sum(
            (m.decode_tps or _device_effective_tps(m)) for m in members
        )
        tp_e2e = (sample.cart_sparks_e2e_tps if sample and sample.cart_sparks_e2e_tps > 0.0 else 0.0) or (
            sample.cart_sparks_tps if sample and sample.cart_sparks_tps > 0.0 else 0.0
        )
        tp_avg = (sample.cart_sparks_avg_tps if sample and sample.cart_sparks_avg_tps > 0.0 else 0.0) or sum(
            (m.avg_tps or tps_avgs.get(m.name, 0.0)) for m in members
        )
        tp_tpot = (sample.cart_sparks_tpot_ms if sample and sample.cart_sparks_tpot_ms > 0.0 else 0.0) or (
            round(1000.0 / tp_tg, 1) if tp_tg > 0.0 else 0.0
        )
        total_vram_used = sum(m.vram_used_gb for m in members)
        total_vram_cap = sum(m.vram_total_gb for m in members)
        n_mem = max(1, len(members))
        for m in members:
            share = (m.vram_used_gb / total_vram_used) if total_vram_used > 0.0 else (1.0 / n_mem)
            m_pp = m.prefill_tps or round(tp_pp * share, 1)
            m_tg = m.decode_tps or _device_effective_tps(m) or round(tp_tg * share, 1)
            m_avg = m.avg_tps or tps_avgs.get(m.name, 0.0) or round(tp_avg * share, 1)
            rank_tag = f" {m.tp_rank}" if m.tp_rank else ""
            m_det = [
                f"pp {m_pp:.0f}" if m_pp > 0.0 else "",
                f"tg {m_tg:.1f}" if m_tg > 0.0 else f"avg {m_avg:.1f} t/s",
                f"VRAM {m.vram_label} ({share * 100:.0f}% TP)" if m.vram_label else f"{share * 100:.0f}% TP",
            ]
            entries.append(("◈", f"{_short_device_name(m.name)}{rank_tag}", m_tg or m_avg, " · ".join(p for p in m_det if p), "focus"))
        if tp_avg > 0.0:
            sparks_avg_vals.append(tp_avg)
        elif tp_tg > 0.0:
            sparks_avg_vals.append(tp_tg)
        s_turns = sample.cart_sparks_turns if sample else 0
        s_in = sample.cart_sparks_in_tok if sample else 0
        s_out = sample.cart_sparks_out_tok if sample else 0
        tp_det = [
            f"pp {tp_pp:.0f}" if tp_pp > 0.0 else "",
            f"tg {tp_tg:.1f}" if tp_tg > 0.0 else "",
            f"TP avg {tp_avg:.1f} t/s" if tp_avg > 0.0 else "TP avg 0.0 t/s",
            f"e2e {tp_e2e:.1f}" if tp_e2e > 0.0 else "",
            f"tpot {tp_tpot:.1f}ms" if tp_tpot > 0.0 else "",
            f"in {_fmt_tok_short(s_in)} out {_fmt_tok_short(s_out)}" if (s_in or s_out) else (
                f"VRAM {total_vram_used:.0f}/{total_vram_cap:.0f}G" if total_vram_cap > 0 else ""
            ),
            f"{s_turns}t" if s_turns > 0 else "",
        ]
        entries.append(("双", grp_name, tp_tg or tp_avg or tp_e2e, " · ".join(p for p in tp_det if p), "ok"))

    for dev in remote_singles:
        live = dev.decode_tps or _device_effective_tps(dev)
        avg = dev.avg_tps or tps_avgs.get(dev.name, 0.0)
        if avg > 0.0:
            sparks_avg_vals.append(avg)
        elif live > 0.0:
            sparks_avg_vals.append(live)
        det = [
            f"pp {dev.prefill_tps:.0f}" if dev.prefill_tps > 0.0 else "",
            f"tg {live:.1f}" if live > 0.0 else f"avg {avg:.1f} t/s",
            f"VRAM {dev.vram_label}" if dev.vram_label else "",
        ]
        entries.append(("◈", _short_device_name(dev.name), live or avg, " · ".join(p for p in det if p), "focus"))

    # Overall all-time combined Cart standard tok/s across all turns until reset in TUI CONFIGURATIONS.
    local_mean = (sum(local_avg_vals) / len(local_avg_vals)) if local_avg_vals else 0.0
    sparks_mean = (sum(sparks_avg_vals) / len(sparks_avg_vals)) if sparks_avg_vals else 0.0
    ov_pp = sample.cart_overall_prefill_tps if sample else 0.0
    ov_tg = sample.cart_overall_decode_tps if sample else 0.0
    ov_e2e = (sample.cart_overall_e2e_tps if sample and sample.cart_overall_e2e_tps > 0.0 else 0.0) or (
        sample.cart_overall_tps if sample and sample.cart_overall_tps > 0.0 else 0.0
    ) or ov_tg
    if ov_e2e <= 0.0:
        active_means = [v for v in (local_mean, sparks_mean) if v > 0.0]
        ov_e2e = round(sum(active_means) / len(active_means), 1) if active_means else 0.0
    ov_tpot = (sample.cart_overall_tpot_ms if sample and sample.cart_overall_tpot_ms > 0.0 else 0.0) or (
        round(1000.0 / ov_tg, 1) if ov_tg > 0.0 else 0.0
    )
    tot_turns = (
        sample.cart_overall_turns
        if (sample and sample.cart_overall_turns > 0)
        else ((sample.cart_local_turns + sample.cart_sparks_turns) if sample else 0)
    )
    tot_in = (
        sample.cart_overall_in_tok
        if (sample and sample.cart_overall_in_tok > 0)
        else ((sample.cart_local_in_tok + sample.cart_sparks_in_tok) if sample else 0)
    )
    tot_out = (
        sample.cart_overall_out_tok
        if (sample and sample.cart_overall_out_tok > 0)
        else ((sample.cart_local_out_tok + sample.cart_sparks_out_tok) if sample else 0)
    )
    overall_parts = [
        f"all-time {tot_turns}t" if tot_turns > 0 else "",
        f"pp {ov_pp:.0f}" if ov_pp > 0.0 else "",
        f"tg {ov_tg:.1f}" if ov_tg > 0.0 else "",
        f"e2e {ov_e2e:.1f}" if ov_e2e > 0.0 else "",
        f"tpot {ov_tpot:.1f}ms" if ov_tpot > 0.0 else "",
        f"in {_fmt_tok_short(tot_in)} out {_fmt_tok_short(tot_out)}" if (tot_in or tot_out) else "",
    ]
    overall_det = " · ".join(p for p in overall_parts if p) or "all-time avg · waiting for turns"
    entries.append(("★", "cart avg", ov_e2e, overall_det, "warning" if ov_e2e > 0.0 else "muted"))

    scale_max = max([val for _, _, val, _, _ in entries] + [60.0])
    rows: list[str] = []
    for mark, raw_name, val, detail, role in entries:
        mark_w = visual_cell_width(mark)
        name_room = max(2, label_w - mark_w - 1)
        short = truncate_ansi_cells(raw_name, name_room)
        plain = f"{mark} {short}"
        pad = " " * max(0, label_w - visual_cell_width(plain))
        mark_sgr = default_role_sgr("warning" if mark == "★" else "focus")
        prefix = f"{mark_sgr}{mark}{ANSI_RESET} {_label(short)}{pad}"
        val_txt = f"{val / 1000.0:.1f}k t/s" if val >= 1000.0 else (f"{val:.1f} t/s" if val > 0.0 else "0.0 t/s")
        if bar_w >= 3:
            bar = render_meter_bar(min(1.0, val / scale_max) if val > 0.0 else 0.0, bar_w, role=role)
            right = truncate_ansi_cells(val_txt, value_w).rjust(value_w)
            rows.append(_pad(f"{prefix} {bar} {_red(right)}", width))
        else:
            rows.append(_pad(f"{prefix} {_red(val_txt)}", width))
        if detail and width >= 22:
            rows.append(_pad(f"{indent}{_value(detail, 'muted')}", width))
    return rows


def _tp_total_row(members: Sequence[ComputeDevice], width: int) -> str | None:
    """Combined VRAM bar for a Tensor-Parallel group (`tp total`), aligned on the exact same grid."""
    total_gb = sum(d.vram_total_gb for d in members)
    if len(members) < 2 or total_gb <= 0:
        return None
    used_gb = sum(d.vram_used_gb for d in members)
    ratio = max(0.0, min(1.0, used_gb / total_gb))
    val_text = f"{used_gb:.0f}/{total_gb:.0f}G"
    label_w, bar_w, value_w = _metric_columns(width)
    if bar_w >= 3:
        bar = render_threshold_meter(
            ratio,
            bar_w,
            warn_ratio=0.85,
            crit_ratio=0.95,
            role=role_for_percent(ratio * 100.0),
        )
        right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
        return _pad(f"{_padded_label('tp total', label_w)} {bar} {_red(right_val)}", width)
    return _pad(f"{_padded_label('tp total', label_w)} {_red(val_text)}", width)


def meter_role(spec: MetricSpec, ratio: float) -> str:
    """The fill's colour follows the metric's own marks, not where it sits on its scale."""
    if spec.crit_ratio is not None and ratio >= spec.crit_ratio:
        return "error"
    if spec.warn_ratio is not None and ratio >= spec.warn_ratio:
        return "warning"
    return "ok"


def metric_row(key: str, raw: float, width: int) -> str:
    """Aligned metric row: fixed left label, fixed-width bar (or left-aligned value), fixed right red value."""
    spec = METRICS[key]
    value = float(raw)
    text = _format(value, spec)
    label_w, bar_w, value_w = _metric_columns(width)
    lbl = _padded_label(spec.label, label_w)
    if spec.scale and bar_w >= 3:
        ratio = max(0.0, min(1.0, value / spec.scale))
        meter = render_threshold_meter(
            ratio,
            bar_w,
            warn_ratio=spec.warn_ratio,
            crit_ratio=spec.crit_ratio,
            role=meter_role(spec, ratio),
        )
        right_val = truncate_ansi_cells(text, value_w).rjust(value_w)
        return _pad(f"{lbl} {meter} {_red(right_val)}", width)
    # Single-integer / bare-value row: value starts at the exact left column where graphs begin.
    return _pad(f"{lbl} {_red(text)}", width)


def metric_rows(view: ComputeView, width: int) -> list[str]:
    """The scope's numbers, in the order the dashboard argues for them; unknown keys are skipped."""
    return [metric_row(key, view.metrics[key], width) for key in SCOPE_METRICS.get(view.scope, ()) if key in view.metrics]


def _prefixed(metrics: Mapping[str, float], prefix: str) -> dict[str, float]:
    """The `route.*` entries in ingest order — the host names its own routes."""
    return {key[len(prefix) :]: float(value) for key, value in metrics.items() if key.startswith(prefix)}


def latency_rows(view: ComputeView, width: int) -> list[str]:
    """Per serving endpoint (TP group or standalone device): RPS, TTFT percentiles, and ITL."""
    spec = METRICS["ttft_p95"]
    label_w, _, _ = _metric_columns(width)
    rows: list[str] = []
    seen_tp_groups: set[str] = set()
    for device in view.devices:
        if not (device.rps or device.ttft_ms or device.inter_token_ms):
            continue
        if device.group:
            if device.group in seen_tp_groups:
                continue
            seen_tp_groups.add(device.group)
            mark = "双"
            raw_name = device.group
        else:
            mark = "◈" if device.remote else "▌"
            raw_name = _short_device_name(device.name)
        mark_w = visual_cell_width(mark)
        name_room = max(3, label_w - mark_w - 1)
        name = truncate_ansi_cells(raw_name, name_room)
        plain_prefix = f"{mark} {name}"
        pad = " " * max(0, label_w - visual_cell_width(plain_prefix))
        prefix = f"{default_role_sgr('focus')}{mark}{ANSI_RESET} {_label(name)}{pad} "
        rps_text = f"{device.rps:.0f}rps"
        ttft_text = f"ttft {device.ttft_ms:.0f}/{device.ttft_p95_ms:.0f}/{device.ttft_p99_ms:.0f}"
        itl_text = f"itl {device.inter_token_ms:.0f}"
        keep = 1
        for candidate in (3, 2, 1):
            plain = " ".join((rps_text, ttft_text, itl_text)[:candidate])
            if visual_cell_width(prefix) + visual_cell_width(plain) <= width:
                keep = candidate
                break
        role = meter_role(spec, device.ttft_p95_ms / spec.scale) if spec.scale else "ok"
        chosen = [rps_text, _value(ttft_text, role), itl_text][:keep]
        rows.append(_pad(prefix + " ".join(chosen), width))
    return rows


def daily_sm_chart(view: ComputeView, width: int) -> list[str]:
    """Multi-series line chart, one line per device."""
    if not view.sm_series:
        return []
    height = 2 if width < 30 else 3
    chart = render_multi_series_chart(view.sm_series, width, height)
    return [_pad(_label("sm% per device"), width), *(_pad(row, width) for row in chart)]


def daily_chart(view: ComputeView, width: int) -> list[str]:
    """Multi-series SM chart plus per-device latency summary."""
    return [*daily_sm_chart(view, width), *latency_rows(view, width)]


def weekly_chart(view: ComputeView, width: int) -> list[str]:
    """A 100%-stacked routing bar: which device, model tier, or API did the week's work."""
    routes = _prefixed(view.metrics, "route.")
    if not routes:
        return []
    total = sum(routes.values()) or 1.0
    legend = " · ".join(f"{name} {value / total * 100:.0f}%" for name, value in routes.items())
    return [
        _pad(_label("routing"), width),
        _pad(render_stacked_bar(list(routes.values()), width), width),
        _pad(_value(legend, "muted"), width),
    ]


def monthly_chart(view: ComputeView, width: int) -> list[str]:
    """Grouped bars for unit cost aligned to the shared graph & red value columns."""
    keys = [key for key in ("cost_per_m_in", "cost_per_m_out") if key in view.metrics]
    if not keys:
        return []
    peak = max(view.metrics[key] for key in keys) or 1.0
    label_w, bar_w, value_w = _metric_columns(width)
    rows = [_pad(_label("unit cost"), width)]
    for key in keys:
        lbl = _padded_label(METRICS[key].label, label_w)
        value = view.metrics[key]
        val_text = f"{value:.2f}"
        if bar_w >= 3:
            bar = render_meter_bar(value / peak, bar_w, role="focus")
            rows.append(_pad(f"{lbl} {bar} {_red(val_text.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(val_text)}", width))
    return rows


def quarterly_chart(view: ComputeView, width: int) -> list[str]:
    """Grouped Q1–Q4 bars rolled up from `tokens_by_month`, aligned on the shared graph grid."""
    months = [int(value) for value in view.tokens_by_month][:12]
    if not months or sum(months) <= 0:
        return []
    quarters: list[tuple[str, int]] = []
    for q_idx in range(4):
        chunk = months[q_idx * 3 : q_idx * 3 + 3]
        if chunk:
            quarters.append((f"Q{q_idx + 1}", sum(chunk)))
    peak = max((val for _, val in quarters), default=0) or 1
    label_w, bar_w, value_w = _metric_columns(width)
    rows: list[str] = []
    for label, total in quarters:
        val_text = _compact(total)
        lbl = _padded_label(label, label_w)
        if bar_w >= 3:
            bar = render_meter_bar(total / peak, bar_w, role="primary")
            rows.append(_pad(f"{lbl} {bar} {_red(val_text.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(val_text)}", width))
    return rows


def yearly_chart(view: ComputeView, width: int) -> list[str]:
    """A TCO waterfall aligned on the shared graph grid."""
    steps = [(key, view.metrics[key]) for key in TCO_KEYS if key in view.metrics]
    if not steps:
        return []
    span = max(abs(value) for _, value in steps) or 1.0
    label_w, bar_w, value_w = _metric_columns(width)
    rows = [_pad(_label("tco waterfall"), width)]
    for key, value in steps:
        lbl = _padded_label(METRICS[key].label, label_w)
        val_text = _format(value, METRICS[key])
        if bar_w >= 5:
            bar = render_diverging_bar(value, span, bar_w)
            rows.append(_pad(f"{lbl} {bar} {_red(val_text.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(val_text)}", width))
    total = sum(value for _, value in steps)
    total_text = _format(total, MetricSpec("total", "$"))
    rows.append(_pad(f"{_padded_label('total', label_w)} {_red(total_text)}", width))
    return rows


_BRAILLE_LEFT = (0x01, 0x02, 0x04, 0x40)
_BRAILLE_RIGHT = (0x08, 0x10, 0x20, 0x80)
_SPARK_BLOCKS = "▁▂▃▄▅▆▇█"


def _queue_slots_row(depth: float, width: int, *, running: int = 0) -> str:
    """Panel 1a: discrete incoming request queue slots feeding into the engine (`▪▪▪▫▫ → ⚙`)."""
    spec = METRICS["queue"]
    val_text = f"{int(round(depth))}/{running}r" if (running > 0 and depth > 0) else (
        f"{running} run" if (running > 0 and depth <= 0) else _format(depth, spec)
    )
    label_w, bar_w, value_w = _metric_columns(width)
    lbl = _padded_label(spec.label, label_w)
    if bar_w < 8:
        return metric_row("queue", depth, width)

    suffix_plain = " → ⚙"
    slot_w = bar_w - len(suffix_plain)
    scale = float(spec.scale or 64.0)
    ratio = max(0.0, min(1.0, depth / scale))
    filled = int(round(ratio * slot_w))
    if depth > 0 and filled == 0:
        filled = 1
    filled = min(filled, slot_w)

    ok_sgr = default_role_sgr("ok")
    warn_sgr = default_role_sgr("warning")
    err_sgr = default_role_sgr("error")
    muted_sgr = default_role_sgr("muted")
    cream_sgr = fg_hex(get_active_theme().cream)

    warn_idx = int((spec.warn_ratio or 0.5) * slot_w)
    crit_idx = int((spec.crit_ratio or 0.8) * slot_w)
    parts: list[str] = []
    for i in range(slot_w):
        if i < filled:
            sgr = err_sgr if i >= crit_idx else (warn_sgr if i >= warn_idx else ok_sgr)
            parts.append(f"{sgr}▪{ANSI_RESET}")
        else:
            parts.append(f"{muted_sgr}▫{ANSI_RESET}")
    engine_sgr = ok_sgr if running > 0 else (cream_sgr if depth > 0 else muted_sgr)
    parts.append(f"{muted_sgr} → {ANSI_RESET}{engine_sgr}⚙{ANSI_RESET}")
    rail = "".join(parts)
    right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
    return _pad(f"{lbl} {rail} {_red(right_val)}", width)


def _fmt_ms_short(ms: float) -> str:
    if ms >= 10_000.0:
        return f"{ms / 1000.0:.1f}s"
    if ms >= 1_000.0:
        return f"{ms / 1000.0:.1f}s"
    return f"{ms:.0f}ms"


def _ttft_distribution_rows(
    p50: float,
    p95: float,
    p99: float,
    width: int,
    *,
    last_ms: float = 0.0,
    buckets: Sequence[tuple[float, float]] = (),
) -> list[str]:
    """Panel 1b: Live last-request TTFT bar + real histogram distribution + labeled p50/p95/p99 axis."""
    label_w, bar_w, value_w = _metric_columns(width)
    if bar_w < 14:
        return [
            metric_row("ttft_p50", p50, width),
            metric_row("ttft_p95", p95, width),
            metric_row("ttft_p99", p99, width),
        ]

    active = max(p50, p95, p99, last_ms) > 0.0
    p50_v = max(0.0, float(p50))
    p95_v = max(p50_v, float(p95))
    p99_v = max(p95_v, float(p99))
    live_v = float(last_ms) if last_ms > 0.0 else p50_v

    ok_sgr = default_role_sgr("ok")
    warn_sgr = default_role_sgr("warning")
    err_sgr = default_role_sgr("error")
    muted_sgr = default_role_sgr("muted")
    cream_sgr = fg_hex(get_active_theme().cream)

    # Row 1 (`ttft live`): live horizontal gauge of the most recent request's TTFT (reacts every turn!).
    live_scale = max(p95_v * 1.25, p50_v * 2.5, 3000.0)
    live_ratio = max(0.0, min(1.0, live_v / live_scale)) if active else 0.0
    warn_r = (p50_v / live_scale) if (active and p50_v > 0.0) else METRICS["ttft_p50"].warn_ratio
    crit_r = (p95_v / live_scale) if (active and p95_v > 0.0) else METRICS["ttft_p50"].crit_ratio
    live_role = (
        "error"
        if (p95_v > 0 and live_v >= p95_v) or live_v >= 5000.0
        else ("warning" if (p50_v > 0 and live_v > p50_v * 1.15) or live_v >= 1500.0 else "ok")
    )
    live_bar = render_threshold_meter(live_ratio, bar_w, warn_ratio=warn_r, crit_ratio=crit_r, role=live_role)
    live_label = "ttft live" if last_ms > 0.0 else "ttft p50"
    live_val_txt = truncate_ansi_cells(_fmt_ms_short(live_v) if active else "0ms", value_w).rjust(value_w)
    row1 = _pad(f"{_padded_label(live_label, label_w)} {live_bar} {_red(live_val_txt)}", width)

    # Row 2 (`ttft dist`): real Prometheus histogram buckets when available, else quantile density strip.
    real_buckets = [(float(le), max(0.0, float(cnt))) for le, cnt in buckets if float(le) > 0.0]
    total_bucket_hits = sum(cnt for _, cnt in real_buckets)

    if active and real_buckets and total_bucket_hits > 0.0:
        # Trim leading/trailing all-zero buckets while keeping context around active buckets.
        nz = [i for i, (_, c) in enumerate(real_buckets) if c > 0.0]
        lo_i = max(0, nz[0] - 1)
        hi_i = min(len(real_buckets) - 1, nz[-1] + 1)
        shown = real_buckets[lo_i : hi_i + 1]
        peak_c = max(c for _, c in shown) or 1.0
        n_b = len(shown)

        # Find which column corresponds to `live_v` so we can drop a bright `▼` marker on it.
        live_col = -1
        if last_ms > 0.0:
            for b_idx, (le_ms, _) in enumerate(shown):
                if live_v <= le_ms or b_idx == n_b - 1:
                    c0 = int(b_idx * bar_w / n_b)
                    c1 = max(c0 + 1, int((b_idx + 1) * bar_w / n_b))
                    live_col = (c0 + c1 - 1) // 2
                    break

        hist_parts: list[str] = []
        for col in range(bar_w):
            b_idx = min(n_b - 1, int(col * n_b / bar_w))
            le_ms, cnt = shown[b_idx]
            if col == live_col:
                hist_parts.append(f"{ANSI_BOLD}{cream_sgr}▼{ANSI_NORMAL_INTENSITY}{ANSI_RESET}")
                continue
            if cnt <= 0.0:
                hist_parts.append(f"{muted_sgr}▁{ANSI_RESET}")
                continue
            lvl = max(1, min(len(_SPARK_BLOCKS) - 1, int(round((cnt / peak_c) * (len(_SPARK_BLOCKS) - 1)))))
            sgr = ok_sgr if le_ms <= max(p50_v, 1000.0) else (warn_sgr if le_ms <= max(p95_v, 5000.0) else err_sgr)
            hist_parts.append(f"{sgr}{_SPARK_BLOCKS[lvl]}{ANSI_RESET}")
        dist_bar = "".join(hist_parts)

        # Map p50, p95, p99 positions onto the actual bucket columns!
        def _bucket_col(ms: float) -> int:
            for idx, (le_ms, _) in enumerate(shown):
                if ms <= le_ms or idx == n_b - 1:
                    c0 = int(idx * bar_w / n_b)
                    c1 = max(c0 + 1, int((idx + 1) * bar_w / n_b))
                    return (c0 + c1 - 1) // 2
            return bar_w - 1

        x50 = max(2, min(bar_w - 12, _bucket_col(p50_v)))
        x95 = max(x50 + 5, min(bar_w - 6, _bucket_col(p95_v)))
        x99 = max(x95 + 5, min(bar_w - 2, _bucket_col(p99_v)))
    else:
        # Fallback when raw Prometheus buckets aren't present: 1-row shaded quantile density strip.
        if active:
            if p99_v > max(p50_v, 1.0) * 4.0:
                span_log = math.log1p(max(p99_v * 1.15, 100.0))

                def _pos(ms: float) -> int:
                    return int(round((math.log1p(ms) / span_log) * (bar_w - 1)))
            else:
                span = max(p99_v * 1.12, p95_v * 1.28, p50_v * 2.2, 100.0)

                def _pos(ms: float) -> int:
                    return int(round((ms / span) * (bar_w - 1)))

            x50 = max(2, min(bar_w - 12, _pos(p50_v)))
            x95 = max(x50 + 4, min(bar_w - 6, _pos(p95_v)))
            x99 = max(x95 + 4, min(bar_w - 2, _pos(p99_v)))
        else:
            x50 = max(2, int(round(bar_w * 0.34)))
            x95 = max(x50 + 4, int(round(bar_w * 0.62)))
            x99 = max(x95 + 4, min(bar_w - 2, int(round(bar_w * 0.88))))

        sigma_l = max(2.0, x50 * 0.42)
        sigma_r = max(2.4, (x95 - x50) / 1.50)
        hist_parts = []
        for col in range(bar_w):
            if not active:
                hist_parts.append(f"{muted_sgr}▁{ANSI_RESET}")
                continue
            val = math.exp(-0.5 * ((x50 - col) / sigma_l) ** 2) if col <= x50 else math.exp(-0.5 * ((col - x50) / sigma_r) ** 2)
            lvl = max(0, min(len(_SPARK_BLOCKS) - 1, int(round(val * (len(_SPARK_BLOCKS) - 1)))))
            sgr = ok_sgr if col <= x50 else (warn_sgr if col <= x95 else err_sgr)
            hist_parts.append(f"{sgr}{_SPARK_BLOCKS[lvl]}{ANSI_RESET}")
        dist_bar = "".join(hist_parts)

    v95_txt = truncate_ansi_cells(_fmt_ms_short(p95_v) if active else "0ms", value_w).rjust(value_w)
    row2 = _pad(f"{_padded_label('ttft dist', label_w)} {dist_bar} {_red(v95_txt)}", width)

    # Row 3 (`  p50·95·99`): self-explanatory quantile tags with their actual values when wide enough!
    axis_chars = ["─"] * bar_w
    axis_roles = ["muted"] * bar_w
    if active and bar_w >= 42:
        t50 = f"p50 {_fmt_ms_short(p50_v)}"
        t95 = f"p95 {_fmt_ms_short(p95_v)}"
        t99 = f"p99 {_fmt_ms_short(p99_v)}"
    else:
        t50, t95, t99 = "p50", "p95", "p99"
    markers = (
        (x50, t50, "ok" if active else "muted"),
        (x95, t95, "warning" if active else "muted"),
        (x99, t99, "error" if active else "muted"),
    )
    cursor = 0
    for idx, (pos, tag, role) in enumerate(markers):
        # Reserve enough columns on the right so later tags (`p95`, `p99`) never get pushed off!
        rem_right = sum(len(m_tag) + 1 for _, m_tag, _ in markers[idx + 1 :])
        max_start = max(cursor, bar_w - len(tag) - rem_right)
        start = max(cursor, min(max_start, pos - len(tag) // 2))
        if start + len(tag) <= bar_w:
            for offset, ch in enumerate(tag):
                axis_chars[start + offset] = ch
                axis_roles[start + offset] = role
            cursor = start + len(tag) + 1
    axis_str = "".join(
        f"{default_role_sgr(role)}{ch}{ANSI_RESET}" for ch, role in zip(axis_chars, axis_roles, strict=True)
    )
    v99_txt = truncate_ansi_cells(_fmt_ms_short(p99_v) if active else "0ms", value_w).rjust(value_w)
    row3 = _pad(f"{_padded_label('ttft p99', label_w)} {axis_str} {_red(v99_txt)}", width)
    return [row1, row2, row3]


def _itl_interval_role(dt: float, median: float) -> str:
    if dt >= 100.0 or (median > 0.0 and dt >= median * 1.8 and (dt - median) >= 12.0):
        return "error"
    if dt >= 50.0 or (median > 0.0 and dt >= median * 1.3 and (dt - median) >= 6.0):
        return "warning"
    return "ok"


def _itl_token_rows(itl_ms: float, itl_series: Sequence[float], width: int) -> list[str]:
    """Panel 2: left-aligned token-by-token ITL rail (`■──■━━━━■▶`) with ms values directly underneath each gap."""
    label_w, bar_w, value_w = _metric_columns(width)
    val_text = _format(itl_ms, METRICS["itl"])
    if bar_w < 8:
        return [metric_row("itl", itl_ms, width)]

    real_samples = [float(v) for v in itl_series if float(v) > 0.0]
    ok_sgr = default_role_sgr("ok")
    warn_sgr = default_role_sgr("warning")
    err_sgr = default_role_sgr("error")
    muted_sgr = default_role_sgr("muted")
    cream_sgr = fg_hex(get_active_theme().cream)

    # Idle resting rail.
    if not real_samples and itl_ms <= 0.0:
        cells: list[str] = []
        avail = bar_w - 1
        for i in range(avail):
            ch = "▫" if i % 4 == 0 else "─"
            cells.append(f"{muted_sgr}{ch}{ANSI_RESET}")
        cells.append(f"{muted_sgr}▶{ANSI_RESET}")
        rail = "".join(cells)
        right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
        return [_pad(f"{_padded_label('itl', label_w)} {rail} {_red(right_val)}", width)]

    if len(real_samples) >= 2:
        recent = real_samples[-16:]
        sorted_vals = sorted(recent)
        median = sorted_vals[len(sorted_vals) // 2]
        # Pack newest intervals while keeping each gap wide enough to hold its ms number directly below!
        max_gap = max(3, min(9, bar_w // 4))
        base_gap = 2.0
        packed: list[tuple[int, str, float]] = []  # (gap_len, role, dt_ms)
        used = 2  # starting `■` + trailing `▶`
        for dt in reversed(recent):
            num_w = len(f"{dt:.0f}")
            raw_gap = int(round(base_gap * (dt / max(median, 1.0))))
            gap = max(num_w, min(max_gap, raw_gap))
            need = gap + 1  # dashes + next token dot `■`
            if used + need > bar_w:
                break
            packed.append((gap, _itl_interval_role(dt, median), dt))
            used += need
        packed.reverse()

        # Left-align token dots right at `bar_start` so every gap lines up directly over its ms number below!
        rail_parts = [f"{cream_sgr}■{ANSI_RESET}"]
        gap_spans: list[tuple[int, int, str, float]] = []  # (start_col, end_col, role, dt)
        col_pos = 1
        for gap, role, dt in packed:
            sgr = err_sgr if role == "error" else (warn_sgr if role == "warning" else ok_sgr)
            dash = "━" if role != "ok" else "─"
            rail_parts.append(f"{sgr}{dash * gap}{ANSI_RESET}")
            gap_spans.append((col_pos, col_pos + gap, role, dt))
            col_pos += gap
            rail_parts.append(f"{cream_sgr}■{ANSI_RESET}")
            col_pos += 1
        rem = bar_w - used
        if rem > 0:
            rail_parts.append(f"{muted_sgr}{'─' * rem}{ANSI_RESET}")
        rail_parts.append(f"{cream_sgr}▶{ANSI_RESET}")
        rail = "".join(rail_parts)
    else:
        # Single scalar ITL available: evenly-spaced reference cadence rail starting at left.
        single = real_samples[0] if real_samples else float(itl_ms)
        role = _itl_interval_role(single, single)
        sgr = err_sgr if role == "error" else (warn_sgr if role == "warning" else ok_sgr)
        gap = max(2, min(6, int(round(single / 12.0)) or 2))
        step = gap + 1
        avail = bar_w - 1
        rail_parts = []
        gap_spans = []
        for i in range(avail):
            if i % step == 0:
                rail_parts.append(f"{cream_sgr}■{ANSI_RESET}")
            else:
                rail_parts.append(f"{sgr}{'━' if role != 'ok' else '─'}{ANSI_RESET}")
        rail_parts.append(f"{cream_sgr}▶{ANSI_RESET}")
        rail = "".join(rail_parts)

    right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
    rows = [_pad(f"{_padded_label('itl', label_w)} {rail} {_red(right_val)}", width)]

    # Row 2: place each token interval's ms number DIRECTLY underneath its `■──■` gap on the left,
    # followed cleanly by the mini colored sparkline on the right (when room allows) + ±spread!
    if len(real_samples) >= 2 and bar_w >= 14 and gap_spans:
        window = [dt for _, _, _, dt in gap_spans]
        mean = sum(window) / len(window)
        variance = sum((v - mean) ** 2 for v in window) / len(window)
        stdev = math.sqrt(variance)
        sorted_w = sorted(window)
        median = sorted_w[len(sorted_w) // 2]
        cv = stdev / max(median, 1.0)
        if cv <= 0.15 and stdev <= 5.0:
            verdict, verdict_role = "  steady", "ok"
        elif cv <= 0.35 and stdev <= 15.0:
            verdict, verdict_role = "  jitter", "warning"
        else:
            verdict, verdict_role = "  stutter", "error"

        verdict_sgr = default_role_sgr(verdict_role)
        verdict_lbl = f"{verdict_sgr}{truncate_ansi_cells(verdict, label_w).ljust(label_w)}{ANSI_RESET}"

        # Build aligned character + role canvas of exact `bar_w` width.
        row_chars = [" "] * bar_w
        row_roles = ["muted"] * bar_w
        last_end = 0
        for g_start, g_end, role, dt in gap_spans:
            num = f"{dt:.0f}"
            span_len = g_end - g_start
            left_off = g_start + max(0, (span_len - len(num)) // 2)
            # Never collide with a previous number.
            if left_off <= last_end and last_end > 0:
                left_off = last_end + 1
            if left_off + len(num) <= bar_w:
                for k, ch in enumerate(num):
                    row_chars[left_off + k] = ch
                    row_roles[left_off + k] = role if role != "ok" else "muted"
                last_end = left_off + len(num)
        if last_end + 2 <= bar_w:
            row_chars[last_end] = "m"
            row_chars[last_end + 1] = "s"
            row_roles[last_end] = "muted"
            row_roles[last_end + 1] = "muted"
            last_end += 2

        # Place the mini colored sparkline cleanly to the right of the ms labels when there is room.
        spark_n = len(window)
        if bar_w - last_end >= spark_n + 2:
            scale_top = max(max(window) * 1.12, median * 2.0, 40.0)
            spark_start = bar_w - spark_n
            for s_idx, dt in enumerate(window):
                blk_idx = max(0, min(len(_SPARK_BLOCKS) - 1, int(round((dt / scale_top) * (len(_SPARK_BLOCKS) - 1)))))
                row_chars[spark_start + s_idx] = _SPARK_BLOCKS[blk_idx]
                row_roles[spark_start + s_idx] = _itl_interval_role(dt, median)

        mid = "".join(
            f"{default_role_sgr(role)}{ch}{ANSI_RESET}" if ch != " " else " "
            for ch, role in zip(row_chars, row_roles, strict=True)
        )
        spread_str = f"±{stdev:.1f}ms" if stdev < 10.0 else f"±{stdev:.0f}ms"
        spread_val = truncate_ansi_cells(spread_str, value_w).rjust(value_w)
        rows.append(_pad(f"{verdict_lbl} {mid} {_red(spread_val)}", width))

    return rows


def _kv_blocks_row(kv_pct: float, evictions: float, preemptions: float, width: int) -> str:
    """Panel 3: paged GPU HBM KV Cache blocks (`┃■■■ ■■■ ■■■ ▫▫▫ ...┃`)."""
    spec = METRICS["kv"]
    val_text = _format(kv_pct, spec)
    label_w, bar_w, value_w = _metric_columns(width)
    lbl = _padded_label(spec.label, label_w)
    if bar_w < 12:
        return metric_row("kv", kv_pct, width)

    inner = bar_w - 2  # left & right HBM walls `┃`
    # Group into 3-block KV pages separated by 1 space (at inner=35: 9×3 + 8 = 35 exact!).
    layout: list[bool] = []  # True = block cell, False = page separator space
    pos = 0
    while pos < inner:
        page_len = min(3, inner - pos)
        layout.extend([True] * page_len)
        pos += page_len
        if pos < inner:
            layout.append(False)
            pos += 1

    total_blocks = sum(1 for is_blk in layout if is_blk)
    ratio = max(0.0, min(1.0, kv_pct / 100.0))
    filled = int(round(ratio * total_blocks))
    if kv_pct > 0.0 and filled == 0:
        filled = 1
    filled = min(filled, total_blocks)

    ok_sgr = default_role_sgr("ok")
    warn_sgr = default_role_sgr("warning")
    err_sgr = default_role_sgr("error")
    muted_sgr = default_role_sgr("muted")
    wall_sgr = fg_hex(get_active_theme().cream)

    warn_blk = int(0.75 * total_blocks)
    crit_blk = int(0.90 * total_blocks)
    hot_tail = 2 if (evictions > 0 or preemptions > 0) and filled >= 2 else (1 if (evictions > 0 or preemptions > 0) else 0)

    parts = [f"{wall_sgr}┃{ANSI_RESET}"]
    blk_idx = 0
    for is_blk in layout:
        if not is_blk:
            parts.append(" ")
            continue
        if blk_idx < filled:
            is_evicting = hot_tail > 0 and blk_idx >= filled - hot_tail
            if is_evicting or blk_idx >= crit_blk:
                sgr = err_sgr
            elif blk_idx >= warn_blk:
                sgr = warn_sgr
            else:
                sgr = ok_sgr
            parts.append(f"{sgr}■{ANSI_RESET}")
        else:
            parts.append(f"{muted_sgr}▫{ANSI_RESET}")
        blk_idx += 1
    parts.append(f"{wall_sgr}┃{ANSI_RESET}")
    right_val = truncate_ansi_cells(val_text, value_w).rjust(value_w)
    return _pad(f"{lbl} {''.join(parts)} {_red(right_val)}", width)


def _pressure_flow_row(label: str, count: float, active_flow: str, idle_hint: str, width: int) -> str:
    """Panel 4: Evict & Preempt count aligned at `bar_start` + live swap/re-queue flow arrow."""
    label_w, bar_w, _ = _metric_columns(width)
    lbl = _padded_label(label, label_w)
    count_int = int(round(max(0.0, float(count))))
    num_text = str(count_int)
    if bar_w < 12:
        return _pad(f"{lbl} {_red(num_text)}", width)

    if count_int > 0:
        flow_sgr = default_role_sgr("error" if label == "preempt" else "warning")
        suffix = f"  {flow_sgr}{active_flow}{ANSI_RESET}"
    else:
        muted_sgr = default_role_sgr("muted")
        suffix = f"  {muted_sgr}{idle_hint}{ANSI_RESET}"
    return _pad(f"{lbl} {_red(num_text)}{suffix}", width)


def daily_latency_visual(view: ComputeView, width: int) -> list[str]:
    """4-stage visual Latency & Queue pipeline: Queue→Engine, TTFT curve, ITL tokens, KV blocks, Evict/Preempt."""
    metrics = view.metrics
    rows: list[str] = [*latency_rows(view, width)]
    if "rps" in metrics:
        rows.append(metric_row("rps", metrics["rps"], width))
    if "queue" in metrics:
        running = sum(d.running_requests for d in view.devices)
        rows.append(_queue_slots_row(metrics["queue"], width, running=running))
    if any(k in metrics for k in ("ttft_p50", "ttft_p95", "ttft_p99")) or any(
        d.ttft_last_ms > 0.0 or d.ttft_buckets for d in view.devices
    ):
        last_ms = max((d.ttft_last_ms for d in view.devices), default=0.0)
        buckets = next((d.ttft_buckets for d in view.devices if d.ttft_buckets), ())
        rows.extend(
            _ttft_distribution_rows(
                metrics.get("ttft_p50", 0.0),
                metrics.get("ttft_p95", 0.0),
                metrics.get("ttft_p99", 0.0),
                width,
                last_ms=last_ms,
                buckets=buckets,
            )
        )
    if "itl" in metrics or view.itl_series:
        itl_val = metrics.get("itl", view.itl_series[-1] if view.itl_series else 0.0)
        rows.extend(_itl_token_rows(itl_val, view.itl_series, width))
    if "kv" in metrics:
        rows.append(
            _kv_blocks_row(
                metrics["kv"],
                metrics.get("evictions", 0.0),
                metrics.get("preemptions", 0.0),
                width,
            )
        )
    if "evictions" in metrics:
        rows.append(_pressure_flow_row("evict", metrics["evictions"], "──▶ swap (cpu/disk)", "· hbm steady", width))
    if "preemptions" in metrics:
        rows.append(_pressure_flow_row("preempt", metrics["preemptions"], "──▶ req queue", "· no requeue", width))
    return rows


_GROUP_CHARTS = {
    "daily_sm": daily_sm_chart,
    "daily_latency": latency_rows,
    "daily_latency_visual": daily_latency_visual,
    "weekly_routing": weekly_chart,
    "monthly_unit": monthly_chart,
    "quarterly_pace": quarterly_chart,
    "yearly_tco": yearly_chart,
}


def _per_device_vram_rows(devices: Sequence[ComputeDevice], width: int) -> list[str]:
    """Per-device VRAM% bars inside UTILIZATION when multiple VRAM devices are present."""
    label_w, bar_w, value_w = _metric_columns(width)
    rows: list[str] = []
    for device in devices:
        if device.vram_total_gb <= 0:
            continue
        pct = device.vram_ratio * 100.0
        rank = f" {device.tp_rank}" if device.tp_rank else ""
        tag = f"vram {truncate_ansi_cells(_short_device_name(device.name), max(2, label_w - 5 - len(rank)))}{rank}"
        lbl = _padded_label(tag, label_w)
        text = f"{pct:.0f}%"
        if bar_w >= 3:
            bar = render_threshold_meter(
                device.vram_ratio,
                bar_w,
                warn_ratio=0.85,
                crit_ratio=0.95,
                role=role_for_percent(pct),
            )
            rows.append(_pad(f"{lbl} {bar} {_red(text.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(text)}", width))
    return rows


def _system_storage_rows(view: ComputeView, width: int) -> list[str]:
    """System RAM/CPU and per-volume disk space bars showing live headroom for installing models."""
    sample = view.sample
    if sample is None:
        return []
    has_ram = sample.ram_total_gb > 0.0
    has_cpu = sample.cpu_pct > 0.0
    disks = sample.disks
    has_sbx_map = (
        sample.sandbox_ready
        or sample.sandbox_active > 0
        or sample.repo_map_rust
        or sample.repo_map_cached > 0
        or sample.oauth_connected > 0
    )
    if not disks and not has_ram and not has_cpu and not has_sbx_map:
        return []

    label_w, bar_w, value_w = _metric_columns(width)
    ok = default_role_sgr("ok")
    warn = default_role_sgr("warning")
    err = default_role_sgr("error")
    muted = default_role_sgr("muted")
    theme = get_active_theme()
    cream = fg_hex(theme.cream)

    rows: list[str] = []
    if has_ram:
        ram_ratio = max(0.0, min(1.0, sample.ram_used_gb / sample.ram_total_gb))
        ram_pct = ram_ratio * 100.0
        lbl = _padded_label("host ram", label_w)
        val_txt = f"{sample.ram_used_gb:.0f}/{sample.ram_total_gb:.0f}G"
        if bar_w >= 3:
            bar = render_threshold_meter(ram_ratio, bar_w, warn_ratio=0.80, crit_ratio=0.92, role=role_for_percent(ram_pct))
            rows.append(_pad(f"{lbl} {bar} {_red(val_txt.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(val_txt)}", width))

    if has_cpu:
        lbl = _padded_label("host cpu", label_w)
        val_txt = f"{sample.cpu_pct:.0f}%"
        if bar_w >= 3:
            bar = render_threshold_meter(sample.cpu_pct / 100.0, bar_w, warn_ratio=0.85, crit_ratio=0.95, role=role_for_percent(sample.cpu_pct))
            rows.append(_pad(f"{lbl} {bar} {_red(val_txt.rjust(value_w))}", width))
        else:
            rows.append(_pad(f"{lbl} {_red(val_txt)}", width))

    for vol in disks:
        pct = vol.used_pct
        tag_base = f"{vol.mount} {vol.label}".strip() if vol.label else (vol.mount or "disk")
        if vol.model_vault and "vault" not in tag_base.lower():
            tag_base = f"{vol.mount} vault".strip()
        lbl = _padded_label(truncate_ansi_cells(tag_base.lower(), label_w), label_w)
        free_sgr = err if vol.free_gb < 15.0 else (warn if vol.free_gb < 50.0 else ok)
        val_txt = vol.free_label
        if bar_w >= 3:
            bar = render_threshold_meter(vol.used_ratio, bar_w, warn_ratio=0.85, crit_ratio=0.95, role=role_for_percent(pct))
            rows.append(_pad(f"{lbl} {bar} {free_sgr}{val_txt.rjust(value_w)}{ANSI_RESET}", width))
        else:
            rows.append(_pad(f"{lbl} {free_sgr}{val_txt}{ANSI_RESET}", width))
        if vol.model_vault:
            cap_note = f"{vol.used_gb:.0f}/{vol.total_gb:.0f}G"
            ready_txt = (
                f"{ok}✓ vault ready{ANSI_RESET}"
                if vol.free_gb >= 20.0
                else f"{warn}⚠ low headroom{ANSI_RESET}"
            )
            path_part = f" · {muted}{vol.path}{ANSI_RESET}" if vol.path else ""
            rows.append(_pad(f"{' ' * (label_w + 1)}{ready_txt} · {cream}{cap_note}{ANSI_RESET}{path_part}", width))

    if has_sbx_map:
        lbl = _padded_label("sandbox/map", label_w)
        parts: list[str] = []
        if sample.sandbox_active > 0:
            parts.append(f"{warn}● /sandbox {sample.sandbox_active} active{ANSI_RESET}")
        elif sample.sandbox_ready:
            parts.append(f"{ok}● /sandbox ready (0){ANSI_RESET}")
        if sample.repo_map_rust or sample.repo_map_cached > 0:
            eng = "rust" if sample.repo_map_rust else "ast"
            parts.append(f"{ok}● map:{eng} ({sample.repo_map_cached} cached){ANSI_RESET}")
        if sample.oauth_connected > 0:
            parts.append(f"{ok}● oauth:{sample.oauth_connected}{ANSI_RESET}")
        rows.append(_pad(f"{lbl} {' · '.join(parts)}", width))
    return rows


def _legend_bento(box_w: int) -> list[str]:
    """Side-by-side (or stacked when narrow) `凡 LEGEND` Bento explaining live symbols & status LEDs."""
    from tanukura_tui.cartridge import DEVICE_LED_HEX

    inner_w = _box_content_width(box_w)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    off = fg_hex(DEVICE_LED_HEX["off"])
    ready = fg_hex(DEVICE_LED_HEX["ready"])
    ok = default_role_sgr("ok")
    warn = default_role_sgr("warning")
    err = default_role_sgr("error")
    muted = default_role_sgr("muted")

    def _head(text: str) -> str:
        return _pad(f"{ANSI_BOLD}{red}{text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w)

    def _row(text: str) -> str:
        return _pad(text, inner_w)

    body = [
        _head("DEVICES & VRAM"),
        _row(f"{cream}▌{ANSI_RESET} {muted}local GPU{ANSI_RESET}  {cream}◈{ANSI_RESET} {muted}remote/GB10{ANSI_RESET}"),
        _row(f"{cream}双{ANSI_RESET} {muted}TP group{ANSI_RESET}  {warn}⚡{ANSI_RESET} {muted}throttled{ANSI_RESET}"),
        _row(f"{cream}pp{ANSI_RESET} {muted}prefill{ANSI_RESET} {cream}tg{ANSI_RESET} {muted}decode{ANSI_RESET} {cream}e2e{ANSI_RESET} {muted}total{ANSI_RESET}"),
        _row(""),
        _head("LATENCY & QUEUE"),
        _row(f"{ok}▪{ANSI_RESET}{muted}▫ → ⚙{ANSI_RESET}  {muted}req queue → engine{ANSI_RESET}"),
        _row(f"{ok}▂{ANSI_RESET}{warn}▄{ANSI_RESET}{err}▇{ANSI_RESET}{cream}▼{ANSI_RESET}   {muted}TTFT buckets + last{ANSI_RESET}"),
        _row(f"{cream}■{ANSI_RESET}{ok}─{ANSI_RESET}{cream}■{ANSI_RESET}{err}━{ANSI_RESET}{cream}▶{ANSI_RESET}  {muted}ITL dots & ms below{ANSI_RESET}"),
        _row(f"{cream}┃{ANSI_RESET}{ok}■■{ANSI_RESET}{muted}▫{ANSI_RESET}{cream}┃{ANSI_RESET}  {muted}paged HBM KV blocks{ANSI_RESET}"),
        _row(f"{warn}──▶{ANSI_RESET}    {muted}evict swap / requeue{ANSI_RESET}"),
        _row(""),
        _head("LEVELS"),
        _row(f"{off}■{ANSI_RESET} {muted}off{ANSI_RESET}  {ready}■{ANSI_RESET} {muted}ready{ANSI_RESET}  {ok}■{ANSI_RESET} {muted}ok/on{ANSI_RESET}"),
        _row(f"{warn}■{ANSI_RESET} {muted}warn{ANSI_RESET}  {err}■{ANSI_RESET} {muted}crit{ANSI_RESET}"),
    ]
    return bento_box("凡", "LEGEND", body, box_w)


def render_panel(
    view: ComputeView,
    width: int,
    height: int,
    *,
    origin: tuple[int, int] | None = None,
    now_ts: float | None = None,
    console_deck: ConsoleDeckState | None = None,
) -> list[str]:
    """Compose the live `TENSOR` dashboard as centered Bento boxes (up to 120 chars wide), max 4-row gaps,
    and right-side `凡 LEGEND` Bento.

    When `console_deck` is attached, all telemetry Bentos and `凡 LEGEND` shift down 24 lines so the
    top-loading `機 CONSOLE DECK` (left) and `選 MENU` (right) sit at rows 1..22 floating directly
    *over* the continuous Wagara background pattern.
    """
    w = max(8, int(width))
    h = int(height)
    limit = max(h, MAX_ROWS)
    spacer = " " * w

    if h < 3:
        if view.sample is None:
            return [_pad(_value("no compute reading yet", "muted"), w)][:limit]
        compact = [device_row(device, w) for device in view.devices]
        if not compact:
            compact = [_pad(_value("TENSOR · LIVE", "muted"), w)]
        return compact[:limit]

    # Decide whether the Legend / Menu column sits side-by-side on the right or stacked below.
    show_legend = is_tensor_legend_shown()
    side_legend = show_legend and w >= LEGEND_MIN_SIDE_BY_SIDE_WIDTH and h >= 12
    gap_cols = min(get_bento_gap_cols(), max(1, w - LEGEND_OUTER_WIDTH - 26)) if side_legend else LEGEND_GAP_COLS
    if side_legend:
        legend_w = LEGEND_OUTER_WIDTH
        avail_main = max(24, w - legend_w - gap_cols - 2)
        box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
        pair_w = box_w + gap_cols + legend_w
        pad_left = max(1, (w - pair_w) // 2)
        legend_x = pad_left + box_w + gap_cols
    else:
        legend_w = 0
        avail_main = max(8, w - 2) if (origin is not None and w >= 24) else w
        box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
        pad_left = max(0, (w - box_w) // 2)
        legend_x = 0

    inner_w = _box_content_width(box_w)

    # Optional compact 3-row Active Cartridge + ROM Genie callout at top of TENSOR tab
    # (full Console Deck + ROM Genie + Menu now live on the dedicated `TTS` tab).
    callout_lines: list[str] = []
    use_callout = console_deck is not None and h >= 10 and box_w >= 26
    callout_shift = 0
    callout_w = (pair_w if side_legend else box_w)
    if use_callout:
        from tanukura_tui.console_deck import ACTIVE_CALLOUT_OFFSET_ROWS, render_active_cart_callout

        callout_lines = render_active_cart_callout(console_deck, callout_w, now_ts=now_ts)
        callout_shift = ACTIVE_CALLOUT_OFFSET_ROWS

    # Build the ordered list of live Bento boxes: (raw box lines of width `box_w`, is_boxed).
    raw_boxes: list[tuple[list[str], bool]] = []

    if view.sample is None:
        empty_body = [
            _pad(_value("no compute reading yet", "muted"), inner_w),
            _pad(_value("push_compute(ComputeSample(...))", "muted"), inner_w),
        ]
        if h >= 4 and box_w >= 16:
            raw_boxes.append((bento_box("器", "COMPUTE", empty_body, box_w), True))
        else:
            raw_boxes.append((empty_body, False))
    else:
        daily_by_title = {group.title: group for group in SCOPE_GROUPS["daily"]}
        multi_vram = sum(1 for d in view.devices if d.vram_total_gb > 0) > 1
        _group_title_for_id = {
            "utilization": "UTILIZATION",
            "latency": "LATENCY & QUEUE",
            "power_health": "POWER & HEALTH",
            "usage_cost": "USAGE & COST",
        }

        for section_id in get_tensor_bento_order():
            if not is_tensor_bento_enabled(section_id):
                continue
            if section_id == "devices":
                for kanji, title, members, is_tp in _device_groups(view.devices):
                    dev_body: list[str] = []
                    for device in members:
                        dev_body.extend(_device_entry_rows(device, inner_w))
                    if is_tp:
                        dev_body.extend(
                            _tp_total_rows(
                                members,
                                inner_w,
                                tp_live_tps=(view.sample.cart_sparks_decode_tps or view.sample.cart_sparks_tps) if view.sample else 0.0,
                                tp_avg_tps=view.sample.cart_sparks_avg_tps if view.sample else 0.0,
                            )
                        )
                    if dev_body:
                        raw_boxes.append((bento_box(kanji, title, dev_body, box_w), box_w >= 16))
            elif section_id == "cart_throughput":
                cart_tps_body = _cart_throughput_rows(view, inner_w)
                if cart_tps_body:
                    raw_boxes.append((bento_box("流", "CART THROUGHPUT · tok/s", cart_tps_body, box_w), box_w >= 16))
            elif section_id == "system_storage":
                storage_body = _system_storage_rows(view, inner_w)
                if storage_body:
                    raw_boxes.append((bento_box("盤", "SYSTEM & STORAGE", storage_body, box_w), box_w >= 16))
            elif section_id in _group_title_for_id:
                group = daily_by_title.get(_group_title_for_id[section_id])
                if group is None:
                    continue
                body: list[str] = []
                if group.chart:
                    chart_fn = _GROUP_CHARTS.get(group.chart)
                    if chart_fn is not None:
                        body.extend(chart_fn(view, inner_w))
                for key in group.keys:
                    if key == "vram" and multi_vram:
                        body.extend(_per_device_vram_rows(view.devices, inner_w))
                    elif key in view.metrics:
                        body.append(metric_row(key, view.metrics[key], inner_w))
                if body:
                    raw_boxes.append((bento_box(group.kanji, group.title, body, box_w), box_w >= 16))

    if show_legend and not side_legend and h >= 12 and box_w >= 26:
        raw_boxes.append((_legend_bento(box_w), True))

    # Vertical layout: row 0 = Wagara margin; compact Active Cartridge callout occupies rows 1..3 when attached.
    base_top = 1 if h >= 6 else 0
    bento_top = base_top + callout_shift
    gap_rows = get_bento_gap_rows(h, BENTO_MAX_GAP_ROWS)

    full_width_rows: dict[int, str] = {}
    main_slots: list[str | None] = [None] * bento_top
    right_slots: list[str | None] = [None] * bento_top
    protected: list[tuple[int, int, int, int]] = []

    if use_callout:
        callout_y0 = base_top
        for offset, ln in enumerate(callout_lines):
            full_width_rows[callout_y0 + offset] = ln
        protected.append((pad_left, callout_y0, callout_w, len(callout_lines)))

    for idx, (box_lines, is_boxed) in enumerate(raw_boxes):
        gap_n = gap_rows if idx > 0 else 0
        if len(main_slots) + gap_n + len(box_lines) <= limit:
            main_slots.extend([None] * gap_n)
            y0 = len(main_slots)
            main_slots.extend(box_lines)
            if is_boxed:
                protected.append((pad_left, y0, box_w, len(box_lines)))
        elif not any(slot is not None for slot in main_slots):
            # Tiny height fallback: ensure at least the first Bento renders from row 0.
            main_slots = list(box_lines[:limit])
            if is_boxed and main_slots:
                protected.append((pad_left, 0, box_w, len(main_slots)))
            break

    legend_lines: list[str] = _legend_bento(legend_w) if side_legend else []
    legend_y0 = bento_top
    if side_legend and legend_lines:
        if len(right_slots) < legend_y0 + len(legend_lines):
            right_slots.extend([None] * (legend_y0 + len(legend_lines) - len(right_slots)))
        for offset, ln in enumerate(legend_lines):
            right_slots[legend_y0 + offset] = ln
        protected.append((legend_x, legend_y0, legend_w, len(legend_lines)))

    total_rows = max(len(main_slots), len(right_slots) if side_legend else 0)
    total_rows = min(total_rows, limit)
    if origin is not None:
        total_rows = max(total_rows, h)

    left_margin = " " * pad_left
    mid_gap = " " * gap_cols
    blank_main = " " * box_w

    result: list[str] = []
    for r in range(total_rows):
        if r in full_width_rows:
            result.append(_pad(f"{left_margin}{full_width_rows[r]}", w))
            continue
        main_piece = main_slots[r] if r < len(main_slots) else None
        right_piece = right_slots[r] if (side_legend and r < len(right_slots)) else None
        if main_piece is None and right_piece is None:
            result.append(spacer)
        elif side_legend:
            m_str = main_piece if main_piece is not None else blank_main
            l_str = right_piece if right_piece is not None else (" " * legend_w)
            result.append(_pad(f"{left_margin}{m_str}{mid_gap}{l_str}", w))
        else:
            result.append(_pad(f"{left_margin}{main_piece}", w))

    if origin is not None:
        result = apply_canvas_circle_pattern(
            result,
            w,
            protected_rects=protected,
            now_ts=now_ts,
            origin=origin,
        )
    return result
