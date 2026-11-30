"""GPU / remote-spark telemetry for the chat drawer.

`GpuPanel` is the hook: anything that can produce `GpuSample`s — a local collector, a
remote "spark" poller, a fake — pushes them in and the drawer graphs them. The panel
never talks to hardware itself, so the same code works for GPUs and remote nodes.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tanukura_tui.canvas import render_meter_bar, render_sparkline, role_for_percent
from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.ui import ANSI_RESET, fg_hex, get_active_theme, visual_cell_width

__all__ = ["GpuPanel", "GpuSample", "GpuSource", "clamp_percent"]

GpuSource = Callable[[], Sequence["GpuSample"]]
"""A poller: called once per frame to fetch fresh samples."""

_LOCAL_MARK = "▌"
_REMOTE_MARK = "◈"


def clamp_percent(value: float) -> float:
    """Hold a percentage inside 0–100."""
    return max(0.0, min(100.0, float(value)))


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - visual_cell_width(text))


@dataclass(frozen=True)
class GpuSample:
    """One reading from one device; `remote=True` marks a remote spark."""

    name: str
    utilisation: float = 0.0
    memory: float = 0.0
    temperature: float | None = None
    remote: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "utilisation", clamp_percent(self.utilisation))
        object.__setattr__(self, "memory", clamp_percent(self.memory))


class GpuPanel:
    """Rolling utilisation history per device, drawn as sparkline + meters."""

    def __init__(self, *, history: int = 60) -> None:
        self._history = max(2, int(history))
        self._series: dict[str, deque[float]] = {}
        self._latest: dict[str, GpuSample] = {}
        self._order: list[str] = []

    # -- hooks ---------------------------------------------------------------

    def push(self, *samples: GpuSample) -> None:
        """Record one reading per device; order of first sighting is kept."""
        for sample in samples:
            if sample.name not in self._series:
                self._series[sample.name] = deque(maxlen=self._history)
                self._order.append(sample.name)
            self._series[sample.name].append(sample.utilisation)
            self._latest[sample.name] = sample

    def poll(self, source: GpuSource | None) -> int:
        """Fetch from a poller and record it; a raising poller is simply skipped."""
        if source is None:
            return 0
        try:
            fresh = tuple(source())
        except Exception:  # noqa: BLE001 - telemetry must never break the chat screen
            return 0
        self.push(*fresh)
        return len(fresh)

    def devices(self) -> tuple[str, ...]:
        return tuple(self._order)

    def series(self, name: str) -> tuple[float, ...]:
        return tuple(self._series.get(name, ()))

    def latest(self, name: str) -> GpuSample | None:
        return self._latest.get(name)

    # -- drawing -------------------------------------------------------------

    def render(self, width: int, height: int) -> list[str]:
        """Draw at most `height` device rows, each exactly `width` cells wide."""
        w = max(8, int(width))
        h = max(1, int(height))
        theme = get_active_theme()
        muted = fg_hex(theme.cream)
        if not self._order:
            return [
                _pad(f"{muted}no GPU samples yet{ANSI_RESET}", w),
                _pad(f"{muted}push_gpu(GpuSample(...)){ANSI_RESET}", w),
            ][:h]

        with_temp = any(s.temperature is not None for s in self._latest.values())
        overflow = len(self._order) > h
        shown = self._order[: h - 1] if overflow and h >= 2 else self._order[:h]
        rows = [self._device_row(name, w, with_temp) for name in shown]
        hidden = len(self._order) - len(shown)
        if hidden > 0 and len(rows) < h:
            rows.append(_pad(f"{muted}+{hidden} more{ANSI_RESET}", w))
        return rows[:h]

    def _device_row(self, name: str, width: int, with_temp: bool) -> str:
        """One device line, shedding detail until it fits the drawer."""
        theme = get_active_theme()
        muted = fg_hex(theme.cream)
        sample = self._latest[name]
        mark = _REMOTE_MARK if sample.remote else _LOCAL_MARK
        mark_colour = fg_hex(theme.secondary if sample.remote else theme.primary)
        name_w = min(10, max(4, width // 4))
        prefix = f"{mark_colour}{mark}{ANSI_RESET} {muted}{name[:name_w]:<{name_w}}{ANSI_RESET} "
        room = width - (2 + name_w + 1)

        util = render_meter_bar(sample.utilisation / 100.0, 6, role=role_for_percent(sample.utilisation))
        mem = render_meter_bar(sample.memory / 100.0, 6, role="focus")
        temp = "  —°C" if sample.temperature is None else f"{sample.temperature:3.0f}°C"
        # Each variant is (sparkline, memory, temperature) and costs separators + parts.
        variants = ((True, True, with_temp), (True, True, False), (True, False, False),
                    (False, True, with_temp), (False, True, False), (False, False, False),
                    (False, False, True))
        for use_spark, use_mem, use_temp in variants:
            overhead = 11 + (11 if use_mem else 0) + (6 if use_temp else 0)
            spark_w = room - overhead if use_spark else 0
            if use_spark and spark_w < 3:
                continue
            if room < overhead:
                continue
            parts: list[str] = []
            if use_spark:
                parts.append(render_sparkline(self.series(name), spark_w, role="primary"))
            parts.append(f"{util}{muted}{sample.utilisation:3.0f}%{ANSI_RESET}")
            if use_mem:
                parts.append(f"{mem}{muted}{sample.memory:3.0f}%{ANSI_RESET}")
            if use_temp:
                parts.append(f"{muted}{temp}{ANSI_RESET}")
            return _pad(truncate_ansi_cells(prefix + " ".join(parts), width), width)
        return _pad(truncate_ansi_cells(prefix, width), width)
