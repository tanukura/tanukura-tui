"""Five domain-agnostic Command Center Dashboard widgets (`tanukura-tui`):

1. `KpiTile` & `MetricStripTile` — KPI stat cards & multi-metric command banners with deltas & sparklines
2. `TimeSeriesTile` & `GaugeTile` — `2×4` Braille/Block/ASCII time-series charts & threshold capacity meters
3. `DataTableTile` — Interactive sortable/scrollable fleet matrix with row cursor & per-row hotkeys
4. `LogStreamTile` — Live tailing log/event ring buffer with severity filter, follow/pause & JSON pager drill-down
5. `TopologyTile` — Multi-column service/worker/node health & heartbeat matrix with 2D navigation
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from tanukura_tui.actions import DashboardAction
from tanukura_tui.canvas import render_meter_bar, render_series_chart, render_sparkline
from tanukura_tui.datasource import DataSnapshot, DataSource, MetricBuffer, RingBuffer
from tanukura_tui.engine import Key, truncate_ansi_cells
from tanukura_tui.layout import TileSeverity, render_dashboard_tile_box
from tanukura_tui.rules import SeverityRule
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_RESET,
    SLOT_DISABLED,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    fg_hex,
    format_status_dot,
    get_active_look_style,
    get_active_theme,
    slice_visual_cells,
    visual_cell_width,
)


def _resolve_provider(
    source_or_value: Any,
    sources: Mapping[str, DataSource[Any]],
) -> tuple[Any, DataSnapshot[Any] | None]:
    """Resolve a `DataSource`, string `source_id`, `MetricBuffer`, `RingBuffer`, callable, or literal."""
    if isinstance(source_or_value, str) and source_or_value in sources:
        snap = sources[source_or_value].snapshot()
        return snap.value, snap
    if isinstance(source_or_value, DataSource):
        snap = source_or_value.snapshot()
        return snap.value, snap
    if isinstance(source_or_value, MetricBuffer):
        st = source_or_value.stats()
        return st.values, None
    if isinstance(source_or_value, RingBuffer):
        items, _rev = source_or_value.snapshot()
        return items, None
    if callable(source_or_value):
        return source_or_value(), None
    return source_or_value, None


def _merge_snapshot_severity(base: TileSeverity, snap: DataSnapshot[Any] | None) -> tuple[TileSeverity, str]:
    """Combine widget severity with `DataSource` health (`error` / `stale`), returning `(severity, status_tag)`."""
    if snap is None:
        return base, ""
    if snap.status == "error":
        return "error", "ERR"
    if snap.status == "stale":
        return ("stale" if base in ("normal", "ok") else base), "STALE"
    if snap.status == "loading" and snap.value is None:
        return "normal", "LOAD"
    return base, ""


def _format_delta(delta: str | float | None) -> str:
    if delta is None or delta == "":
        return ""
    if isinstance(delta, (int, float)):
        if abs(float(delta)) < 1e-9:
            return f"{fg_hex(STATUS_GREY)}±0{ANSI_RESET}"
        arrow = "▲" if delta > 0 else "▼"
        sign = "+" if delta > 0 else ""
        col = STATUS_GREEN if delta > 0 else STATUS_YELLOW
        txt = f"{delta:.1f}" if isinstance(delta, float) and not float(delta).is_integer() else f"{int(delta)}"
        return f"{fg_hex(col)}{arrow} {sign}{txt}{ANSI_RESET}"
    s = str(delta)
    if s.startswith(("+", "▲")):
        return f"{fg_hex(STATUS_GREEN)}{s}{ANSI_RESET}"
    if s.startswith(("-", "▼")):
        return f"{fg_hex(STATUS_YELLOW)}{s}{ANSI_RESET}"
    return f"{fg_hex(TEXT_SECONDARY)}{s}{ANSI_RESET}"


class DashboardWidget:
    """Base protocol for composable tiles in a `tanukura-tui` Command Center dashboard."""

    focusable: bool = True

    def active_actions(self) -> Sequence[DashboardAction]:
        return ()

    def selected_target(self) -> Any:
        return None

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        """Process `key` inside this focused tile; return `True` if handled or a `DashboardAction` to run."""
        del key, screen_ctx
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# 1. KPI Stat Card & Full-Width Metric Strip
# ---------------------------------------------------------------------------


@dataclass
class KpiItem:
    """Single KPI metric specification for `KpiTile` or `MetricStripTile`."""

    label: str
    value: Any
    unit: str = ""
    delta: str | float | None = None
    subtitle: str = ""
    history: MetricBuffer | Sequence[float] | Callable[[], Sequence[float]] | None = None
    severity: TileSeverity = "ok"
    rule: SeverityRule | None = None


class KpiTile(DashboardWidget):
    """Single KPI stat Bento tile with value, unit, delta, AST rule badge, and sparkline."""

    def __init__(
        self,
        title: str,
        data: KpiItem | DataSource[KpiItem] | Callable[[], KpiItem] | str,
        *,
        kanji: str = "指標",
        badge: str = "",
        on_select: Callable[[ScreenContextLike], None] | None = None,
        actions: Sequence[DashboardAction] = (),
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._data = data
        self._badge = badge
        self._on_select = on_select
        self._actions = tuple(actions)
        self.focusable = bool(on_select is not None or self._actions)
        self._last_item: KpiItem | None = None

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def selected_target(self) -> Any:
        return self._last_item

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        if key == Key.ENTER and self._on_select is not None:
            self._on_select(screen_ctx)
            return True
        for act in self._actions:
            if act.key == key and act.is_enabled(self._last_item):
                return act
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        raw, snap = _resolve_provider(self._data, sources)
        item = raw if isinstance(raw, KpiItem) else KpiItem(label=self.title, value="—" if raw is None else raw)
        self._last_item = item

        val_resolved = item.value() if callable(item.value) else item.value
        hist_raw: Sequence[float] = ()
        if isinstance(item.history, MetricBuffer):
            hist_raw = item.history.stats().values
        elif callable(item.history):
            hist_raw = tuple(item.history())
        elif item.history is not None:
            hist_raw = tuple(item.history)

        sev = item.severity
        if item.rule is not None and isinstance(val_resolved, (int, float)):
            sev = item.rule.evaluate({"value": float(val_resolved)}, default=sev)
        sev, snap_tag = _merge_snapshot_severity(sev, snap)

        inner_w = max(8, width - 2)
        dot_health = "error" if sev == "error" else ("warning" if sev == "warning" else ("ok" if sev == "ok" else "off"))
        dot = format_status_dot(dot_health)
        unit_str = f" {fg_hex(TEXT_SECONDARY)}{item.unit}{ANSI_RESET}" if item.unit else ""
        delta_str = _format_delta(item.delta)
        val_txt = f"{val_resolved:.1f}" if isinstance(val_resolved, float) else str(val_resolved)

        left_val = f" {dot} {fg_hex(thm.cream)}{ANSI_BOLD}{val_txt}{ANSI_RESET}{unit_str}"
        gap = " " * max(1, inner_w - visual_cell_width(left_val) - visual_cell_width(delta_str) - 1)
        row1 = f"{left_val}{gap}{delta_str} "

        rows: list[str] = [row1]
        if item.subtitle and height >= 5:
            rows.append(f" {fg_hex(TEXT_SECONDARY)}{item.subtitle}{ANSI_RESET}")
        if hist_raw and height >= 4:
            spark_role = "error" if sev == "error" else ("warning" if sev == "warning" else "focus")
            spark = render_sparkline(hist_raw, max(4, inner_w - 2), role=spark_role)
            rows.append(f" {spark}")

        badge_txt = snap_tag or self._badge or item.label
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            rows,
            width=width,
            height=height,
            focused=focused,
            badge=badge_txt,
            severity=sev,
            zoomed=zoomed,
        )


class MetricStripTile(DashboardWidget):
    """Full-width horizontal strip packing `2..6` KPIs with status dots, deltas & mini-sparklines."""

    focusable = False

    def __init__(
        self,
        title: str,
        items: Sequence[KpiItem] | DataSource[Sequence[KpiItem]] | Callable[[], Sequence[KpiItem]] | str,
        *,
        kanji: str = "総覧",
        badge: str = "LIVE",
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._items = items
        self._badge = badge

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        look = get_active_look_style()
        raw, snap = _resolve_provider(self._items, sources)
        kpis = list(raw) if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []

        inner_w = max(12, width - 2)
        if not kpis:
            sev, tag = _merge_snapshot_severity("normal", snap)
            return render_dashboard_tile_box(
                self.kanji,
                self.title,
                [f"  {fg_hex(STATUS_GREY)}(waiting for metrics...){ANSI_RESET}"],
                width=width,
                height=height,
                focused=focused,
                badge=tag or self._badge,
                severity=sev,
                zoomed=zoomed,
            )

        worst: TileSeverity = "normal"
        rank = {"normal": 0, "ok": 1, "stale": 2, "paused": 2, "warning": 3, "error": 4}

        n = len(kpis)
        sep = f" {fg_hex(SLOT_DISABLED)}{look.vert}{ANSI_RESET} "
        sep_w = 3
        cell_w = max(12, (inner_w - sep_w * (n - 1)) // n)

        line1_cells: list[str] = []
        line2_cells: list[str] = []

        for kpi in kpis:
            val_res = kpi.value() if callable(kpi.value) else kpi.value
            sev = kpi.severity
            if kpi.rule is not None and isinstance(val_res, (int, float)):
                sev = kpi.rule.evaluate({"value": float(val_res)}, default=sev)
            if rank.get(sev, 0) > rank.get(worst, 0):
                worst = sev

            dot_h = "error" if sev == "error" else ("warning" if sev == "warning" else ("ok" if sev == "ok" else "off"))
            dot = format_status_dot(dot_h)
            val_s = f"{val_res:.1f}" if isinstance(val_res, float) else str(val_res)
            unit_s = f"{kpi.unit}" if kpi.unit else ""
            delta_s = _format_delta(kpi.delta)

            top_txt = f" {dot} {fg_hex(TEXT_SECONDARY)}{kpi.label}:{ANSI_RESET} {fg_hex(thm.cream)}{ANSI_BOLD}{val_s}{unit_s}{ANSI_RESET}"
            if delta_s and visual_cell_width(top_txt) + visual_cell_width(delta_s) + 1 <= cell_w:
                top_txt = f"{top_txt} {delta_s}"
            clipped_top = truncate_ansi_cells(top_txt, cell_w)
            line1_cells.append(f"{clipped_top}{' ' * max(0, cell_w - visual_cell_width(clipped_top))}")

            hist_vals: Sequence[float] = ()
            if isinstance(kpi.history, MetricBuffer):
                hist_vals = kpi.history.stats().values
            elif callable(kpi.history):
                hist_vals = tuple(kpi.history())
            elif kpi.history is not None:
                hist_vals = tuple(kpi.history)

            if hist_vals:
                sp_role = "error" if sev == "error" else ("warning" if sev == "warning" else "focus")
                sp_str = f" {render_sparkline(hist_vals, max(4, cell_w - 2), role=sp_role)}"
            elif kpi.subtitle:
                sp_str = f" {fg_hex(STATUS_GREY)}{kpi.subtitle[: max(1, cell_w - 2)]}{ANSI_RESET}"
            else:
                sp_str = ""
            clipped_bot = truncate_ansi_cells(sp_str, cell_w)
            line2_cells.append(f"{clipped_bot}{' ' * max(0, cell_w - visual_cell_width(clipped_bot))}")

        overall_sev, tag = _merge_snapshot_severity(worst if worst in ("warning", "error") else "normal", snap)
        content = [sep.join(line1_cells)]
        if height >= 4:
            content.append(sep.join(line2_cells))

        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            content,
            width=width,
            height=height,
            focused=focused,
            badge=tag or self._badge,
            severity=overall_sev,
            zoomed=zoomed,
        )


# ---------------------------------------------------------------------------
# 2. Time-Series Braille Chart & Capacity Gauge Tiles
# ---------------------------------------------------------------------------


def _fmt_axis_num(val: float) -> str:
    """Format Y-axis numbers into <= 5 chars (`250k`, `125k`, `1200`, `42.5`, `0`)."""
    av = abs(val)
    if av >= 1_000_000:
        return f"{val / 1_000_000:.1f}M"
    if av >= 10_000:
        return f"{val / 1_000:.0f}k"
    if av >= 100 or float(val).is_integer():
        return f"{val:.0f}"
    return f"{val:.1f}"


def _fmt_summary_num(val: float) -> str:
    """Format header summary numbers with clean thousands separators (`214,800`, `1,084`, `64.2`)."""
    av = abs(val)
    if av >= 100 or float(val).is_integer():
        return f"{int(round(val)):,}"
    return f"{val:.1f}"


class TimeSeriesTile(DashboardWidget):
    """Multi-row `2×4` Braille (with Block/ASCII fallback) oscilloscope time-series chart."""

    def __init__(
        self,
        title: str,
        series: MetricBuffer | DataSource[Sequence[float]] | Callable[[], Sequence[float]] | Sequence[float] | str,
        *,
        kanji: str = "波形",
        unit: str = "",
        min_val: float | None = None,
        max_val: float | None = None,
        warn_above: float | None = None,
        crit_above: float | None = None,
        fill: bool = False,
        role: str = "focus",
        focusable: bool = True,
        actions: Sequence[DashboardAction] = (),
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._series = series
        self.unit = unit
        self.min_val = min_val
        self.max_val = max_val
        self.warn_above = warn_above
        self.crit_above = crit_above
        self.fill = fill
        self.role = role
        self.focusable = focusable
        self._actions = tuple(actions)

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        del screen_ctx
        for act in self._actions:
            if act.key == key and act.is_enabled():
                return act
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        look = get_active_look_style()
        raw, snap = _resolve_provider(self._series, sources)
        vals = [float(x) for x in raw] if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []

        inner_w = max(10, width - 2)
        inner_h = max(1, height - 2)

        sev: TileSeverity = "normal"
        if vals:
            latest = vals[-1]
            if self.crit_above is not None and latest >= self.crit_above:
                sev = "error"
            elif self.warn_above is not None and latest >= self.warn_above:
                sev = "warning"
            else:
                sev = "ok"
        sev, snap_tag = _merge_snapshot_severity(sev if sev in ("warning", "error") else "normal", snap)

        if not vals:
            return render_dashboard_tile_box(
                self.kanji,
                self.title,
                [f"  {fg_hex(STATUS_GREY)}(no samples yet){ANSI_RESET}"],
                width=width,
                height=height,
                focused=focused,
                badge=snap_tag or self.unit,
                severity=sev,
                zoomed=zoomed,
            )

        lo = min(vals) if self.min_val is None else self.min_val
        hi = max(vals) if self.max_val is None else self.max_val
        if hi <= lo:
            hi = lo + 1.0
        mid = (hi + lo) * 0.5
        avg = sum(vals) / len(vals)
        cur = vals[-1]
        u = self.unit

        summary = (
            f" {fg_hex(TEXT_SECONDARY)}Now:{ANSI_RESET} {fg_hex(thm.cream)}{ANSI_BOLD}{_fmt_summary_num(cur)}{u}{ANSI_RESET}"
            f"  {fg_hex(STATUS_GREY)}Avg {_fmt_summary_num(avg)} · Peak {_fmt_summary_num(max(vals))} · Max {_fmt_axis_num(hi)}{ANSI_RESET}"
        )

        chart_h = max(1, inner_h - (1 if inner_h >= 3 else 0))
        axis_w = 7 if inner_w >= 28 else 0
        plot_w = max(4, inner_w - axis_w - 1)

        chart_lines = render_series_chart(
            vals,
            plot_w,
            chart_h,
            min_val=lo,
            max_val=hi,
            warn_above=self.warn_above,
            crit_above=self.crit_above,
            fill=self.fill,
            role=self.role,
        )

        rows: list[str] = []
        if inner_h >= 3:
            rows.append(summary)
        mid_idx = chart_h // 2 if chart_h >= 5 else -1
        for idx, cln in enumerate(chart_lines):
            if axis_w > 0:
                if idx == 0:
                    lbl = f"{_fmt_axis_num(hi):>5} {look.vert}"
                elif idx == chart_h - 1:
                    lbl = f"{_fmt_axis_num(lo):>5} {look.vert}"
                elif idx == mid_idx:
                    lbl = f"{_fmt_axis_num(mid):>5} {look.vert}"
                else:
                    lbl = f"      {look.vert}"
                rows.append(f"{fg_hex(STATUS_GREY)}{lbl}{ANSI_RESET}{cln}")
            else:
                rows.append(f" {cln}")

        badge_str = snap_tag or f"{_fmt_summary_num(cur)}{u}"
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            rows,
            width=width,
            height=height,
            focused=focused,
            badge=badge_str,
            severity=sev,
            zoomed=zoomed,
        )


def _pad_cells(text: str, width: int) -> str:
    """`text` cut or space-padded to exactly `width` cells."""
    cut = slice_visual_cells(text, 0, width)
    return cut + " " * max(0, width - visual_cell_width(cut))


@dataclass(frozen=True)
class GaugeItem:
    """Single resource/budget meter inside a `GaugeTile`."""

    label: str
    current: float
    maximum: float = 100.0
    unit: str = "%"
    warn_ratio: float = 0.75
    crit_ratio: float = 0.90
    group: str = ""  # consecutive items with the same group sit under one heading


class GaugeTile(DashboardWidget):
    """Multi-bar threshold meter tile for quotas, memory/CPU, queue depths, or token budgets."""

    def __init__(
        self,
        title: str,
        gauges: Sequence[GaugeItem] | DataSource[Sequence[GaugeItem]] | Callable[[], Sequence[GaugeItem]] | str,
        *,
        kanji: str = "容量",
        focusable: bool = False,
        actions: Sequence[DashboardAction] = (),
        row_gap: int = 0,
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._gauges = gauges
        self.row_gap = max(0, int(row_gap))  # blank rows between bars, dropped when room is short
        self._actions = tuple(actions)
        self.focusable = bool(focusable or self._actions)

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        del screen_ctx
        for act in self._actions:
            if act.key == key and act.is_enabled():
                return act
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        raw, snap = _resolve_provider(self._gauges, sources)
        items = list(raw) if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []

        inner_w = max(12, width - 2)
        inner_h = max(1, height - 2)
        worst: TileSeverity = "normal"

        blocks: list[list[str]] = []
        label_w = min(16, max((visual_cell_width(g.label) for g in items), default=8))
        use_two_line = inner_h >= len(items) * 2 and inner_w < 44

        for g in items:
            rows: list[str] = []
            blocks.append(rows)
            denom = g.maximum if g.maximum > 0 else 1.0
            ratio = max(0.0, g.current / denom)
            if ratio >= g.crit_ratio:
                role = "error"
                worst = "error"
            elif ratio >= g.warn_ratio:
                role = "warning"
                if worst != "error":
                    worst = "warning"
            else:
                role = "ok"

            pct = int(round(ratio * 100))
            if g.unit == "%":
                val_str = f"{pct:>3}%"
            else:
                cur_s = f"{int(g.current):,}" if float(g.current).is_integer() else f"{g.current:.1f}"
                max_s = f"{int(g.maximum):,}" if float(g.maximum).is_integer() else f"{g.maximum:.0f}"
                val_str = f"{cur_s}/{max_s}{g.unit}"

            lbl_padded = slice_visual_cells(g.label, 0, label_w)
            if use_two_line:
                rows.append(f" {fg_hex(thm.cream)}{lbl_padded}{ANSI_RESET}  {fg_hex(TEXT_SECONDARY)}{val_str}{ANSI_RESET}")
                rows.append(f" {render_meter_bar(ratio, max(6, inner_w - 2), role=role)}")
            else:
                stat_cells = visual_cell_width(val_str)
                bar_w = max(6, inner_w - label_w - stat_cells - 4)
                bar = render_meter_bar(ratio, bar_w, role=role)
                rows.append(
                    f" {fg_hex(thm.cream)}{lbl_padded}{ANSI_RESET} {bar} {fg_hex(TEXT_SECONDARY)}{val_str}{ANSI_RESET}"
                )

        rows = self._stack(items, blocks, inner_h, thm)
        sev, snap_tag = _merge_snapshot_severity(worst, snap)
        badge = snap_tag or (f"{len(items)} meters" if items else "")
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            rows or [f"  {fg_hex(STATUS_GREY)}(no gauges){ANSI_RESET}"],
            width=width,
            height=height,
            focused=focused,
            badge=badge,
            severity=sev,
            zoomed=zoomed,
        )


    def _stack(self, items: Sequence[GaugeItem], blocks: Sequence[list[str]], room: int, thm: Any) -> list[str]:
        """Bars with group headings and `row_gap` between them; gaps, then headings, go first when short."""
        headed = any(g.group for g in items)
        tries = [(self.row_gap, headed)] + ([(0, headed)] if self.row_gap else []) + ([(0, False)] if headed else [])
        rows: list[str] = []
        for gap, heads in tries:
            rows, prev = [], None
            for g, block in zip(items, blocks):
                if heads and g.group != prev:
                    if rows:
                        rows.extend([""] * max(1, gap))
                    rows.append(f" {fg_hex(thm.focus)}{ANSI_BOLD}{g.group}{ANSI_RESET}")
                elif rows:
                    rows.extend([""] * gap)
                rows.extend(block)
                prev = g.group
            if len(rows) <= room:
                break
        return rows


# ---------------------------------------------------------------------------
# 3. Interactive DataTable / Fleet Matrix Tile
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableColumn:
    """Column specification for `DataTableTile`."""

    key: str
    header: str
    width: int = 12
    flex: int = 0
    align: Literal["left", "right"] = "left"
    is_status: bool = False
    formatter: Callable[[Any, Mapping[str, Any]], str] | None = None


class DataTableTile(DashboardWidget):
    """Interactive sortable/scrollable fleet table with row cursor, `Enter` drill-down & hotkeys."""

    def __init__(
        self,
        title: str,
        columns: Sequence[TableColumn],
        rows_source: DataSource[Sequence[Mapping[str, Any]]] | Callable[[], Sequence[Mapping[str, Any]]] | Sequence[Mapping[str, Any]] | str,
        *,
        kanji: str = "一覧",
        row_rule: SeverityRule | None = None,
        on_select: Callable[[dict[str, Any], Any], None] | None = None,
        actions: Sequence[DashboardAction] = (),
    ) -> None:
        self.title = title
        self.kanji = kanji
        self.columns = tuple(columns)
        self._rows_source = rows_source
        self._row_rule = row_rule
        self._on_select = on_select
        self._actions = tuple(actions)
        self.focusable = True

        self._cursor = 0
        self._scroll = 0
        self._sort_col_idx: int | None = None
        self._sort_desc = False
        self._cached_rows: list[dict[str, Any]] = []

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def selected_target(self) -> dict[str, Any] | None:
        if 0 <= self._cursor < len(self._cached_rows):
            return self._cached_rows[self._cursor]
        return None

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        n = len(self._cached_rows)
        if key == Key.UP and n > 0:
            self._cursor = (self._cursor - 1) % n
            return True
        if key == Key.DOWN and n > 0:
            self._cursor = (self._cursor + 1) % n
            return True
        if key == Key.PAGE_UP and n > 0:
            self._cursor = max(0, self._cursor - 6)
            return True
        if key == Key.PAGE_DOWN and n > 0:
            self._cursor = min(n - 1, self._cursor + 6)
            return True
        if key == Key.HOME and n > 0:
            self._cursor = 0
            return True
        if key == Key.END and n > 0:
            self._cursor = n - 1
            return True
        if key == "s" and self.columns:
            if self._sort_col_idx is None:
                self._sort_col_idx = 0
                self._sort_desc = False
            elif not self._sort_desc:
                self._sort_desc = True
            else:
                nxt = self._sort_col_idx + 1
                self._sort_col_idx = nxt if nxt < len(self.columns) else None
                self._sort_desc = False
            return True

        target = self.selected_target()
        if key == Key.ENTER and target is not None and self._on_select is not None:
            self._on_select(target, screen_ctx)
            return True

        for act in self._actions:
            if act.key == key and act.is_enabled(target):
                return act
        return False

    def _resolve_col_widths(self, inner_w: int, pointer_w: int) -> list[int]:
        if not self.columns:
            return []
        gaps = max(0, len(self.columns) - 1) * 2
        avail = max(len(self.columns) * 4, inner_w - pointer_w - gaps - 1)
        widths = [max(4, c.width) for c in self.columns]
        total_base = sum(widths)
        total_flex = sum(max(0, c.flex) for c in self.columns)
        if avail > total_base and total_flex > 0:
            extra = avail - total_base
            for idx, col in enumerate(self.columns):
                if col.flex > 0:
                    widths[idx] += (extra * col.flex) // total_flex
        elif total_base > avail and total_flex > 0:
            # Too narrow: flex columns give their width back first (never below 4), so the
            # fixed ones on the right (a TEMP or STATUS column) are not the ones that get cut.
            over = total_base - avail
            for idx, col in enumerate(self.columns):
                if col.flex > 0 and over > 0:
                    give = min(over, widths[idx] - 4)
                    widths[idx] -= give
                    over -= give
        return widths

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        look = get_active_look_style()
        raw, snap = _resolve_provider(self._rows_source, sources)
        raw_list = [dict(r) for r in raw if isinstance(r, Mapping)] if isinstance(raw, Sequence) else []

        if self._sort_col_idx is not None and 0 <= self._sort_col_idx < len(self.columns):
            skey = self.columns[self._sort_col_idx].key
            raw_list.sort(key=lambda r: (r.get(skey) is None, str(r.get(skey, ""))), reverse=self._sort_desc)

        self._cached_rows = raw_list
        n = len(raw_list)
        if n == 0:
            self._cursor = 0
            self._scroll = 0
        else:
            self._cursor = max(0, min(self._cursor, n - 1))

        inner_w = max(12, width - 2)
        inner_h = max(2, height - 2)
        ptr_w = visual_cell_width(look.pointer)
        col_widths = self._resolve_col_widths(inner_w, ptr_w)

        # Header + divider
        hdr_cells: list[str] = []
        for c_idx, (col, cw) in enumerate(zip(self.columns, col_widths, strict=True)):
            sort_mark = ("▼" if self._sort_desc else "▲") if self._sort_col_idx == c_idx else ""
            htxt = f"{col.header}{sort_mark}"
            clipped_h = slice_visual_cells(htxt, 0, cw)
            if col.align == "right":
                clipped_h = f"{' ' * max(0, cw - visual_cell_width(htxt))}{htxt[:cw]}"
            hdr_cells.append(f"{fg_hex(TEXT_SECONDARY)}{ANSI_BOLD}{clipped_h}{ANSI_RESET}")

        header_line = f"{' ' * ptr_w}{'  '.join(hdr_cells)}"
        rule_line = f"{fg_hex(SLOT_DISABLED)}{look.inactive_horiz * inner_w}{ANSI_RESET}"

        data_budget = max(1, inner_h - (2 if inner_h >= 4 else 1))
        if self._cursor < self._scroll:
            self._scroll = self._cursor
        elif self._cursor >= self._scroll + data_budget:
            self._scroll = self._cursor - data_budget + 1
        self._scroll = max(0, min(self._scroll, max(0, n - data_budget)))

        worst: TileSeverity = "normal"
        rank = {"normal": 0, "ok": 1, "warning": 2, "error": 3}

        body_rows: list[str] = [header_line]
        if inner_h >= 4:
            body_rows.append(rule_line)

        if not raw_list:
            body_rows.append(f"  {fg_hex(STATUS_GREY)}(no rows){ANSI_RESET}")
        else:
            for r_idx in range(self._scroll, min(n, self._scroll + data_budget)):
                row = raw_list[r_idx]
                is_sel = focused and (r_idx == self._cursor)
                r_sev = self._row_rule.evaluate(row) if self._row_rule is not None else "normal"
                if rank.get(r_sev, 0) > rank.get(worst, 0):
                    worst = r_sev

                ptr = f"{fg_hex(thm.focus)}{ANSI_BOLD}{look.pointer}{ANSI_RESET}" if is_sel else (" " * ptr_w)
                formatted_cols: list[str] = []
                for col, cw in zip(self.columns, col_widths, strict=True):
                    val = row.get(col.key, "")
                    if col.formatter is not None:
                        cell_str = col.formatter(val, row)
                    elif col.is_status:
                        sv = str(val).lower()
                        dh = (
                            "ok"
                            if sv in ("ok", "online", "running", "healthy", "on", "active", "true")
                            else (
                                "warning"
                                if sv in ("warn", "warning", "degraded", "busy", "stale")
                                else ("error" if sv in ("err", "error", "down", "failed", "critical") else "off")
                            )
                        )
                        if dh == "error":
                            worst = "error"
                        elif dh == "warning" and worst != "error":
                            worst = "warning"
                        cell_str = f"{format_status_dot(dh)} {fg_hex(thm.cream if dh != 'off' else STATUS_GREY)}{val}{ANSI_RESET}"
                    else:
                        raw_s = str(val)
                        col_hex = thm.cream if is_sel else TEXT_SECONDARY
                        weight = ANSI_BOLD if is_sel else ""
                        if col.align == "right":
                            pad_l = " " * max(0, cw - visual_cell_width(raw_s))
                            cell_str = f"{pad_l}{weight}{fg_hex(col_hex)}{slice_visual_cells(raw_s, 0, cw).rstrip()}{ANSI_RESET}"
                        else:
                            cell_str = f"{weight}{fg_hex(col_hex)}{slice_visual_cells(raw_s, 0, cw)}{ANSI_RESET}"

                    clipped_c = truncate_ansi_cells(cell_str, cw)
                    pad_r = " " * max(0, cw - visual_cell_width(clipped_c))
                    formatted_cols.append(f"{clipped_c}{pad_r}")

                body_rows.append(f"{ptr}{'  '.join(formatted_cols)}")

        sev, snap_tag = _merge_snapshot_severity(worst, snap)
        pos_badge = f"{self._cursor + 1}/{n}" if n > 0 else "0"
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            body_rows,
            width=width,
            height=height,
            focused=focused,
            badge=snap_tag or pos_badge,
            severity=sev,
            zoomed=zoomed,
        )


# ---------------------------------------------------------------------------
# 4. Live Tailing Log / Event Stream Tile
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LogEntry:
    """Structured event or log record displayed in `LogStreamTile`."""

    timestamp: str
    level: str = "INFO"
    source: str = ""
    message: str = ""
    details: Any = None


_SEV_FILTERS: tuple[tuple[str, frozenset[str]], ...] = (
    ("ALL", frozenset({"DEBUG", "INFO", "OK", "WARN", "WARNING", "ERROR", "ERR", "CRIT", "CRITICAL"})),
    ("WARN+", frozenset({"WARN", "WARNING", "ERROR", "ERR", "CRIT", "CRITICAL"})),
    ("ERROR", frozenset({"ERROR", "ERR", "CRIT", "CRITICAL"})),
)


def _coerce_log_entry(raw: Any) -> LogEntry:
    if isinstance(raw, LogEntry):
        return raw
    if isinstance(raw, Mapping):
        return LogEntry(
            timestamp=str(raw.get("timestamp") or raw.get("ts") or raw.get("time") or ""),
            level=str(raw.get("level") or raw.get("severity") or "INFO").upper(),
            source=str(raw.get("source") or raw.get("topic") or raw.get("app_id") or ""),
            message=str(raw.get("message") or raw.get("msg") or raw.get("summary") or json.dumps(dict(raw))),
            details=raw.get("details", dict(raw)),
        )
    return LogEntry(timestamp="", level="INFO", message=str(raw))


class LogStreamTile(DashboardWidget):
    """Live tailing ring-buffer log/event feed with `v` severity filter, `/` search, follow & pager."""

    def __init__(
        self,
        title: str,
        stream: RingBuffer[Any] | DataSource[Sequence[Any]] | Callable[[], Sequence[Any]] | Sequence[Any] | str,
        *,
        kanji: str = "記録",
        actions: Sequence[DashboardAction] = (),
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._stream = stream
        self._actions = tuple(actions)
        self.focusable = True

        self._follow = True
        self._cursor = 0
        self._sev_idx = 0
        self._query = ""
        self._filtered: list[LogEntry] = []

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def selected_target(self) -> LogEntry | None:
        if 0 <= self._cursor < len(self._filtered):
            return self._filtered[self._cursor]
        return None

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        n = len(self._filtered)
        if key == "v":
            self._sev_idx = (self._sev_idx + 1) % len(_SEV_FILTERS)
            self._follow = True
            return True
        if key == "f":
            self._follow = not self._follow
            if self._follow and n > 0:
                self._cursor = n - 1
            return True
        if key == "/" and hasattr(screen_ctx, "prompt"):
            q = screen_ctx.prompt("Filter Logs (empty clears)", initial=self._query)
            if q is not None:
                self._query = q.strip()
                self._follow = True
            return True
        if key == Key.UP and n > 0:
            self._follow = False
            self._cursor = max(0, self._cursor - 1)
            return True
        if key == Key.DOWN and n > 0:
            self._cursor = min(n - 1, self._cursor + 1)
            if self._cursor == n - 1:
                self._follow = True
            return True
        if key == Key.PAGE_UP and n > 0:
            self._follow = False
            self._cursor = max(0, self._cursor - 6)
            return True
        if key == Key.PAGE_DOWN and n > 0:
            self._cursor = min(n - 1, self._cursor + 6)
            if self._cursor == n - 1:
                self._follow = True
            return True
        if key == Key.ENTER and n > 0 and hasattr(screen_ctx, "pager"):
            entry = self._filtered[self._cursor]
            payload = {
                "timestamp": entry.timestamp,
                "level": entry.level,
                "source": entry.source,
                "message": entry.message,
                "details": entry.details,
            }
            screen_ctx.pager(
                f"Event · {entry.source or entry.level}",
                json.dumps(payload, indent=2, default=str),
                allow_json_toggle=True,
            )
            return True

        target = self.selected_target()
        for act in self._actions:
            if act.key == key and act.is_enabled(target):
                return act
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        look = get_active_look_style()
        raw, snap = _resolve_provider(self._stream, sources)
        entries = [_coerce_log_entry(x) for x in raw] if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []

        sev_name, allowed = _SEV_FILTERS[self._sev_idx]
        q_low = self._query.lower()
        filtered = [
            e
            for e in entries
            if (sev_name == "ALL" or e.level.upper() in allowed)
            and (not q_low or q_low in e.message.lower() or q_low in e.source.lower())
        ]
        self._filtered = filtered
        n = len(filtered)

        inner_w = max(12, width - 2)
        inner_h = max(1, height - 2)

        if n == 0:
            self._cursor = 0
            start = 0
        else:
            if self._follow or self._cursor >= n:
                self._cursor = n - 1
            start = max(0, min(self._cursor - inner_h + 1, n - inner_h))
            if not self._follow and self._cursor < start:
                start = self._cursor

        has_err = any(e.level.upper() in ("ERROR", "ERR", "CRIT", "CRITICAL") for e in entries[-10:])
        has_warn = any(e.level.upper() in ("WARN", "WARNING") for e in entries[-10:])
        base_sev: TileSeverity = "error" if has_err else ("warning" if has_warn else "normal")
        sev, snap_tag = _merge_snapshot_severity(base_sev, snap)

        rows: list[str] = []
        shown = filtered[start : start + inner_h]
        ts_w = max((visual_cell_width(e.timestamp) for e in shown), default=0)
        src_w = min(14, max((visual_cell_width(e.source) + 2 for e in shown if e.source), default=0))
        if not filtered:
            rows.append(f"  {fg_hex(STATUS_GREY)}(no matching events){ANSI_RESET}")
        else:
            for idx in range(start, min(n, start + inner_h)):
                ent = filtered[idx]
                is_sel = focused and (idx == self._cursor)
                lvl = ent.level.upper()
                if lvl in ("ERROR", "ERR", "CRIT", "CRITICAL"):
                    lvl_col = STATUS_RED
                elif lvl in ("WARN", "WARNING"):
                    lvl_col = STATUS_YELLOW
                elif lvl == "OK":
                    lvl_col = STATUS_GREEN
                else:
                    lvl_col = thm.focus

                ptr = f"{fg_hex(thm.focus)}{ANSI_BOLD}{look.pointer.strip()} " if is_sel else "  "
                # Fixed, left-aligned columns: time · level · [tag] · details line up row to row.
                ts_part = f"{fg_hex(STATUS_GREY)}{_pad_cells(ent.timestamp, ts_w)} " if ts_w else ""
                src_part = f"{fg_hex(thm.secondary)}{_pad_cells(f'[{ent.source}]' if ent.source else '', src_w)} " if src_w else ""
                msg_col = thm.cream if is_sel else TEXT_SECONDARY
                msg_w = ANSI_BOLD if is_sel else ""
                line = (
                    f"{ptr}{ts_part}{fg_hex(lvl_col)}{lvl:<5}{ANSI_RESET} "
                    f"{src_part}{msg_w}{fg_hex(msg_col)}{ent.message}{ANSI_RESET}"
                )
                rows.append(truncate_ansi_cells(line, inner_w))

        mode_tag = "FOLLOW" if self._follow else f"{self._cursor + 1}/{n}"
        flt_tag = f"{sev_name}·/{self._query}" if self._query else sev_name
        badge = snap_tag or f"{flt_tag} {mode_tag}"
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            rows,
            width=width,
            height=height,
            focused=focused,
            badge=badge,
            severity=sev,
            zoomed=zoomed,
        )


# ---------------------------------------------------------------------------
# 5. Service / Worker / Node Topology Heartbeat Grid
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TopologyNode:
    """Single node, service, agent, or worker entry in `TopologyTile`."""

    id: str
    name: str
    status: Literal["ok", "warning", "error", "off"] = "ok"
    metric: str = ""
    subtitle: str = ""
    meta: Mapping[str, Any] = field(default_factory=dict)


def _coerce_topology_node(raw: Any) -> TopologyNode:
    if isinstance(raw, TopologyNode):
        return raw
    if isinstance(raw, Mapping):
        st_raw = str(raw.get("status") or ("ok" if raw.get("online") else "off")).lower()
        st: Literal["ok", "warning", "error", "off"] = (
            "ok"
            if st_raw in ("ok", "online", "healthy", "active")
            else ("warning" if st_raw in ("warn", "warning", "degraded") else ("error" if st_raw in ("error", "err", "down") else "off"))
        )
        return TopologyNode(
            id=str(raw.get("id") or raw.get("app_id") or raw.get("name") or ""),
            name=str(raw.get("name") or raw.get("app_id") or "node"),
            status=st,
            metric=str(raw.get("metric") or (f"{raw['latency_ms']}ms" if raw.get("latency_ms") is not None else "")),
            subtitle=str(raw.get("subtitle") or raw.get("role") or ""),
            meta=dict(raw),
        )
    return TopologyNode(id=str(raw), name=str(raw))


class TopologyTile(DashboardWidget):
    """Multi-column service/worker/node status & heartbeat matrix with 2D cursor navigation."""

    def __init__(
        self,
        title: str,
        nodes_source: DataSource[Sequence[Any]] | Callable[[], Sequence[Any]] | Sequence[Any] | str,
        *,
        kanji: str = "構成",
        on_select: Callable[[TopologyNode, Any], None] | None = None,
        actions: Sequence[DashboardAction] = (),
    ) -> None:
        self.title = title
        self.kanji = kanji
        self._nodes_source = nodes_source
        self._on_select = on_select
        self._actions = tuple(actions)
        self.focusable = True

        self._cursor = 0
        self._cols_last = 1
        self._cached_nodes: list[TopologyNode] = []

    def active_actions(self) -> Sequence[DashboardAction]:
        return self._actions

    def selected_target(self) -> TopologyNode | None:
        if 0 <= self._cursor < len(self._cached_nodes):
            return self._cached_nodes[self._cursor]
        return None

    def handle_key(self, key: str, screen_ctx: Any) -> DashboardAction | bool:
        n = len(self._cached_nodes)
        cols = max(1, self._cols_last)
        if key == Key.LEFT and n > 0:
            self._cursor = (self._cursor - 1) % n
            return True
        if key == Key.RIGHT and n > 0:
            self._cursor = (self._cursor + 1) % n
            return True
        if key == Key.UP and n > 0:
            self._cursor = max(0, self._cursor - cols)
            return True
        if key == Key.DOWN and n > 0:
            self._cursor = min(n - 1, self._cursor + cols)
            return True

        node = self.selected_target()
        if key == Key.ENTER and node is not None and self._on_select is not None:
            self._on_select(node, screen_ctx)
            return True
        for act in self._actions:
            if act.key == key and act.is_enabled(node.meta if node else None):
                return act
        return False

    def render_tile(
        self,
        width: int,
        height: int,
        *,
        focused: bool,
        zoomed: bool,
        sources: Mapping[str, DataSource[Any]],
    ) -> list[str]:
        thm = get_active_theme()
        look = get_active_look_style()
        raw, snap = _resolve_provider(self._nodes_source, sources)
        nodes = [_coerce_topology_node(x) for x in raw] if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []
        self._cached_nodes = nodes

        n = len(nodes)
        if n == 0:
            self._cursor = 0
        else:
            self._cursor = max(0, min(self._cursor, n - 1))

        inner_w = max(12, width - 2)
        inner_h = max(1, height - 2)

        cols = max(1, min(4, inner_w // 26))
        self._cols_last = cols
        cell_w = max(12, (inner_w - (cols - 1) * 2) // cols)

        has_err = any(nd.status == "error" for nd in nodes)
        has_warn = any(nd.status == "warning" for nd in nodes)
        online_cnt = sum(1 for nd in nodes if nd.status in ("ok", "warning"))
        base_sev: TileSeverity = "error" if has_err else ("warning" if has_warn else "normal")
        sev, snap_tag = _merge_snapshot_severity(base_sev, snap)

        total_grid_rows = (n + cols - 1) // cols if n > 0 else 0
        cur_row = self._cursor // cols if n > 0 else 0
        use_sub = inner_h >= total_grid_rows * 2 and total_grid_rows > 0
        lines_per_row = 2 if use_sub else 1
        vis_grid_rows = max(1, inner_h // lines_per_row)
        start_row = max(0, min(cur_row - vis_grid_rows + 1, max(0, total_grid_rows - vis_grid_rows)))

        rows_out: list[str] = []
        if not nodes:
            rows_out.append(f"  {fg_hex(STATUS_GREY)}(no topology nodes){ANSI_RESET}")
        else:
            for gr in range(start_row, min(total_grid_rows, start_row + vis_grid_rows)):
                line1_parts: list[str] = []
                line2_parts: list[str] = []
                for gc in range(cols):
                    idx = gr * cols + gc
                    if idx >= n:
                        line1_parts.append(" " * cell_w)
                        line2_parts.append(" " * cell_w)
                        continue
                    nd = nodes[idx]
                    is_sel = focused and (idx == self._cursor)
                    dot = format_status_dot(nd.status)
                    ptr = f"{fg_hex(thm.focus)}{ANSI_BOLD}{look.pointer.strip()}" if is_sel else " "
                    name_col = thm.cream if (is_sel or nd.status != "off") else STATUS_GREY
                    weight = ANSI_BOLD if is_sel else ""
                    met = f" {fg_hex(TEXT_SECONDARY)}{nd.metric}{ANSI_RESET}" if nd.metric else ""
                    c1 = f"{ptr}{dot} {weight}{fg_hex(name_col)}{nd.name}{ANSI_RESET}{met}"
                    c1_clip = truncate_ansi_cells(c1, cell_w)
                    line1_parts.append(f"{c1_clip}{' ' * max(0, cell_w - visual_cell_width(c1_clip))}")

                    if use_sub:
                        sub = f"   {fg_hex(STATUS_GREY)}{nd.subtitle[: max(1, cell_w - 4)]}{ANSI_RESET}" if nd.subtitle else ""
                        c2_clip = truncate_ansi_cells(sub, cell_w)
                        line2_parts.append(f"{c2_clip}{' ' * max(0, cell_w - visual_cell_width(c2_clip))}")

                rows_out.append("  ".join(line1_parts))
                if use_sub:
                    rows_out.append("  ".join(line2_parts))

        badge = snap_tag or f"{online_cnt}/{n} up"
        return render_dashboard_tile_box(
            self.kanji,
            self.title,
            rows_out,
            width=width,
            height=height,
            focused=focused,
            badge=badge,
            severity=sev,
            zoomed=zoomed,
        )


ScreenContextLike = Any
