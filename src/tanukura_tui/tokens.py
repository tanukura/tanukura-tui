"""Live token telemetry for the chat drawer.

`TokenPanel` mirrors `GpuPanel`: anything that can read the agent's token counters pushes a
`TokenSample` in and the drawer graphs it. Context pressure, streaming throughput and the
last turn's totals come from pax's own `Status`, which counts streamed *characters* while a
turn runs and settles its output tokens when the turn ends.

The panel never reads the model itself, so the same code works for a live session, a
replayed transcript or a fake.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from tanukura_tui.canvas import render_meter_bar, render_sparkline, role_for_percent
from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.ui import ANSI_RESET, fg_hex, get_active_theme, visual_cell_width

__all__ = ["CHARS_PER_TOKEN", "TokenPanel", "TokenSample", "TokenSource"]

TokenSource = Callable[[], "TokenSample | None"]
"""A poller: called once per frame, returning the live counters or `None` when unknown."""

CHARS_PER_TOKEN = 4
"""pax counts streamed characters; four of them make a rough token until the turn settles."""

_RATE_DECAY_S = 2.0
"""Throughput reads as zero once nothing has streamed for this long."""

_MAX_RATE = 999.0


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - visual_cell_width(text))


def _compact(count: int) -> str:
    """`950`, `12.4k`, `1.2M` — a token count short enough for a drawer row."""
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 10_000:
        return f"{count / 1_000:.0f}k"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


@dataclass(frozen=True)
class TokenSample:
    """One reading of the agent's token counters."""

    context_tokens: int = 0
    context_window: int = 0
    output_tokens: int = 0
    streamed_chars: int = 0
    cost: float = 0.0
    model: str = ""
    activity: str = "ready"

    @property
    def context_ratio(self) -> float:
        """Share of the context window in use; 0 while the window is unknown."""
        return min(1.0, self.context_tokens / self.context_window) if self.context_window > 0 else 0.0

    @property
    def streamed_tokens(self) -> int:
        """~tokens streamed in the current turn, from pax's live character count."""
        return self.streamed_chars // CHARS_PER_TOKEN


class TokenPanel:
    """Context pressure, a throughput history and the last turn's totals."""

    def __init__(self, *, history: int = 60, clock: Callable[[], float] = time.monotonic) -> None:
        self._history = max(2, int(history))
        self._clock = clock
        self._series: deque[float] = deque(maxlen=self._history)
        self._latest: TokenSample | None = None
        self._streamed = 0
        self._rate = 0.0
        self._measured_at = 0.0
        self._last_at = 0.0
        self._started = False

    # -- hooks ---------------------------------------------------------------

    def push(self, sample: TokenSample | None) -> bool:
        """Record a reading, measuring throughput from the streamed-character delta."""
        if sample is None:
            return False
        now = self._clock()
        if not self._started:
            self._started = True
        elif sample.streamed_chars > self._streamed:
            elapsed = now - self._last_at
            if elapsed > 0:
                self._rate = min(_MAX_RATE, (sample.streamed_chars - self._streamed) / elapsed / CHARS_PER_TOKEN)
                self._measured_at = now
                self._series.append(self._rate)
        elif sample.streamed_chars < self._streamed:
            self._series.append(0.0)  # a new turn began: the last burst is over
        self._streamed = sample.streamed_chars
        self._last_at = now
        self._latest = sample
        return True

    def poll(self, source: TokenSource | None) -> bool:
        """Fetch from a poller and record it; a raising poller is simply skipped."""
        if source is None:
            return False
        try:
            return self.push(source())
        except Exception:  # noqa: BLE001 - telemetry must never break the chat screen
            return False

    def latest(self) -> TokenSample | None:
        return self._latest

    def rate(self) -> float:
        """~tokens per second over the last interval, 0 once nothing has streamed for a while."""
        if self._latest is None or self._clock() - self._measured_at > _RATE_DECAY_S:
            return 0.0
        return self._rate

    def series(self) -> tuple[float, ...]:
        return tuple(self._series)

    # -- drawing -------------------------------------------------------------

    def render(self, width: int, height: int) -> list[str]:
        """Draw at most `height` rows: context pressure, throughput, then the turn's totals."""
        w = max(8, int(width))
        h = max(1, int(height))
        if self._latest is None:
            muted = fg_hex(get_active_theme().cream)
            return [_pad(f"{muted}no token reading yet{ANSI_RESET}", w)][:h]
        return [self._context_row(w), self._rate_row(w), self._turn_row(w)][:h]

    def _context_row(self, width: int) -> str:
        """`ctx ████████ 62% 124k/200k`, shedding the window when the drawer is narrow."""
        theme = get_active_theme()
        muted = fg_hex(theme.cream)
        sample = self._latest
        assert sample is not None
        meter = render_meter_bar(sample.context_ratio, 6, role=role_for_percent(sample.context_ratio * 100))
        used = _compact(sample.context_tokens)
        label = f"{muted}ctx{ANSI_RESET} {meter}"
        if sample.context_window:
            return _pad(truncate_ansi_cells(f"{label} {muted}{used}/{_compact(sample.context_window)}{ANSI_RESET}", width), width)
        return _pad(truncate_ansi_cells(f"{label} {muted}{used}{ANSI_RESET}", width), width)

    def _rate_row(self, width: int) -> str:
        """`~38 tok/s ▂▃▅▇`, or just the number when the drawer has no room to graph."""
        theme = get_active_theme()
        muted = fg_hex(theme.cream)
        rate = f"~{self.rate():.0f} tok/s"
        spark_w = width - visual_cell_width(rate) - 1
        if spark_w >= 3 and self._series:
            spark = render_sparkline(self.series(), spark_w, role="focus")
            return _pad(f"{muted}{rate}{ANSI_RESET} {spark}", width)
        return _pad(f"{muted}{rate}{ANSI_RESET}", width)

    def _turn_row(self, width: int) -> str:
        """`out 4.2k · $0.03 · sonnet`, shedding the model and then the cost."""
        theme = get_active_theme()
        muted = fg_hex(theme.cream)
        sample = self._latest
        assert sample is not None
        out = _compact(sample.output_tokens or sample.streamed_tokens)
        variants = (
            f"out {out} · ${sample.cost:.2f} · {sample.model}" if sample.cost and sample.model else "",
            f"out {out} · ${sample.cost:.2f}" if sample.cost else "",
            f"out {out} · {sample.model}" if sample.model else "",
            f"out {out}",
        )
        for text in variants:
            if text and visual_cell_width(text) <= width:
                return _pad(f"{muted}{text}{ANSI_RESET}", width)
        return _pad(f"{muted}out {out}{ANSI_RESET}", width)
