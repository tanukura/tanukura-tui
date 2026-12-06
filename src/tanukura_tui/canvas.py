"""`BrailleCanvas` (`2×4` subpixel grid) + first-class `Block` & `ASCII` fallbacks (`tanukura-tui`).

Key properties:
- Zero runtime dependencies (`bytearray` bitgrid, integer Bresenham lines, threshold coloring).
- Color is per terminal cell (`2×4` dots share one foreground SGR), handled cleanly via a per-cell
  semantic role buffer (`""`, `"ok"`, `"warning"`, `"error"`, `"focus"`, `"primary"`, `"muted"`).
- Every sparkline, chart, and meter bar supports `"braille"`, `"block"` (`▁▂▃▄▅▆▇█`), and `"ascii"` (` .:-=+*#`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from tanukura_tui.capabilities import GlyphMode, get_active_capabilities
from tanukura_tui.ui import (
    ANSI_RESET,
    SLOT_DISABLED,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    STATUS_YELLOW,
    fg_hex,
    get_active_theme,
)

# _BIT[dx][dy]: left column dx=0 (rows 0..3), right column dx=1 (rows 0..3)
_BIT: tuple[tuple[int, int, int, int], tuple[int, int, int, int]] = (
    (0x01, 0x02, 0x04, 0x40),
    (0x08, 0x10, 0x20, 0x80),
)

# Bottom-up vertical fill masks for 2-samples-per-cell Braille sparklines (0..4 dots high)
_SPARK_LEFT_FILL: tuple[int, ...] = (0x00, 0x40, 0x44, 0x46, 0x47)
_SPARK_RIGHT_FILL: tuple[int, ...] = (0x00, 0x80, 0xA0, 0xB0, 0xB8)

_BLOCK_VERTICAL: tuple[str, ...] = (" ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█")
_BLOCK_HORIZONTAL: tuple[str, ...] = (" ", "▏", "▎", "▍", "▌", "▋", "▊", "▉", "█")
_ASCII_RAMP: tuple[str, ...] = (" ", ".", ":", "-", "=", "+", "*", "#")

_ROLE_PRIORITY: dict[str, int] = {
    "": 0,
    "muted": 1,
    "primary": 2,
    "secondary": 2,
    "focus": 3,
    "ok": 3,
    "warning": 4,
    "error": 5,
}


def role_for_percent(value: float) -> str:
    """The role a percentage is painted in: calm, then warning, then error."""
    if value >= 90:
        return "error"
    if value >= 75:
        return "warning"
    return "ok"


def default_role_sgr(role: str) -> str:
    """Resolve semantic canvas role to active `BentoTheme` foreground SGR."""
    thm = get_active_theme()
    mapping = {
        "": thm.focus,
        "focus": thm.focus,
        "primary": thm.primary,
        "secondary": thm.secondary,
        "action": thm.action,
        "cream": thm.cream,
        "ok": STATUS_GREEN,
        "warning": STATUS_YELLOW,
        "error": STATUS_RED,
        "muted": STATUS_GREY,
        "track": SLOT_DISABLED,
    }
    return fg_hex(mapping.get(role, thm.focus))


class BrailleCanvas:
    """`2×4` subpixel Unicode Braille canvas (`cols * 2` dots wide × `rows * 4` dots tall)."""

    def __init__(self, cols: int, rows: int) -> None:
        self.cols = max(1, int(cols))
        self.rows = max(1, int(rows))
        self.dot_width = self.cols * 2
        self.dot_height = self.rows * 4
        self.bits = bytearray(self.cols * self.rows)
        self.roles: list[str] = [""] * (self.cols * self.rows)

    def clear(self) -> None:
        self.bits[:] = b"\x00" * (self.cols * self.rows)
        for i in range(len(self.roles)):
            self.roles[i] = ""

    def set_dot(self, x: int, y: int, role: str = "") -> None:
        """Set dot at `(x, y)` where `y=0` is top edge and `y=dot_height-1` is bottom edge."""
        if x < 0 or x >= self.dot_width or y < 0 or y >= self.dot_height:
            return
        cell_idx = (y >> 2) * self.cols + (x >> 1)
        self.bits[cell_idx] |= _BIT[x & 1][y & 3]
        if role and _ROLE_PRIORITY.get(role, 1) >= _ROLE_PRIORITY.get(self.roles[cell_idx], 0):
            self.roles[cell_idx] = role

    def set_cartesian(self, x: int, y_up: int, role: str = "") -> None:
        """Set dot using bottom-up Cartesian Y (`y_up=0` is bottom baseline)."""
        self.set_dot(x, self.dot_height - 1 - y_up, role=role)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int, role: str = "") -> None:
        """Rasterize a continuous 1-dot line from `(x0, y0)` to `(x1, y1)` via integer Bresenham."""
        dx = abs(x1 - x0)
        sx = 1 if x0 < x1 else -1
        dy = -abs(y1 - y0)
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        cx, cy = x0, y0
        while True:
            self.set_dot(cx, cy, role=role)
            if cx == x1 and cy == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                cx += sx
            if e2 <= dx:
                err += dx
                cy += sy

    def draw_hline_cartesian(self, y_up: int, *, step: int = 3, role: str = "muted") -> None:
        """Draw a horizontal (optionally dotted) reference threshold line at `y_up`."""
        y_top = self.dot_height - 1 - y_up
        if y_top < 0 or y_top >= self.dot_height:
            return
        stride = max(1, step)
        for x in range(0, self.dot_width, stride):
            self.set_dot(x, y_top, role=role)

    def plot_series(
        self,
        values: Sequence[float],
        *,
        min_val: float | None = None,
        max_val: float | None = None,
        fill: bool = False,
        role: str = "focus",
        warn_above: float | None = None,
        crit_above: float | None = None,
    ) -> tuple[float, float]:
        """Plot `values` across `0..dot_width-1`, returning `(resolved_min, resolved_max)`."""
        if not values:
            return (0.0, 1.0)
        lo = min(values) if min_val is None else float(min_val)
        hi = max(values) if max_val is None else float(max_val)
        if hi <= lo:
            hi = lo + 1.0
        span = hi - lo
        max_y = self.dot_height - 1

        n = len(values)
        w_dots = self.dot_width

        def _sample(dx: int) -> float:
            if n == 1:
                return float(values[0])
            pos = (dx * (n - 1)) / max(1, w_dots - 1)
            i0 = int(pos)
            i1 = min(n - 1, i0 + 1)
            frac = pos - i0
            return float(values[i0]) * (1.0 - frac) + float(values[i1]) * frac

        def _role_for(v: float) -> str:
            if crit_above is not None and v >= crit_above:
                return "error"
            if warn_above is not None and v >= warn_above:
                return "warning"
            return role

        prev_x = 0
        prev_y_top = max_y
        for dx in range(w_dots):
            val = _sample(dx)
            norm = max(0.0, min(1.0, (val - lo) / span))
            y_up = int(round(norm * max_y))
            y_top = max_y - y_up
            pt_role = _role_for(val)

            if fill:
                for fy in range(y_top + 1, max_y + 1):
                    self.set_dot(dx, fy, role=pt_role)
            if dx == 0:
                self.set_dot(dx, y_top, role=pt_role)
            else:
                self.draw_line(prev_x, prev_y_top, dx, y_top, role=pt_role)
            prev_x, prev_y_top = dx, y_top

        if warn_above is not None and lo < warn_above < hi:
            wy = int(round(((warn_above - lo) / span) * max_y))
            self.draw_hline_cartesian(wy, step=4, role="warning")
        if crit_above is not None and lo < crit_above < hi:
            cy = int(round(((crit_above - lo) / span) * max_y))
            self.draw_hline_cartesian(cy, step=3, role="error")

        return (lo, hi)

    def glyph(self, index: int) -> str:
        mask = self.bits[index]
        return chr(0x2800 + mask) if mask else " "

    def render_rows(self, color_resolver: Callable[[str], str] | None = None) -> list[str]:
        """Render the `cols × rows` canvas into compact SGR-coalesced lines."""
        resolve = color_resolver or default_role_sgr
        out: list[str] = []
        for r in range(self.rows):
            row_off = r * self.cols
            parts: list[str] = []
            cur_sgr = ""
            for c in range(self.cols):
                idx = row_off + c
                mask = self.bits[idx]
                if mask == 0:
                    if cur_sgr:
                        parts.append(ANSI_RESET)
                        cur_sgr = ""
                    parts.append(" ")
                    continue
                target_sgr = resolve(self.roles[idx])
                if target_sgr != cur_sgr:
                    if cur_sgr:
                        parts.append(ANSI_RESET)
                    if target_sgr:
                        parts.append(target_sgr)
                    cur_sgr = target_sgr
                parts.append(chr(0x2800 + mask))
            if cur_sgr:
                parts.append(ANSI_RESET)
            out.append("".join(parts))
        return out


def _resample_series(values: Sequence[float], count: int) -> list[float]:
    if count <= 0 or not values:
        return []
    if len(values) == count:
        return [float(v) for v in values]
    if len(values) > count:
        # Take the most recent `count` samples so live sparklines scroll cleanly
        return [float(v) for v in values[-count:]]
    # Left-pad or interpolate when fewer samples than width
    n = len(values)
    if n == 1:
        return [float(values[0])] * count
    return [
        float(values[int((i * (n - 1)) / max(1, count - 1))])
        for i in range(count)
    ]


def render_sparkline(
    values: Sequence[float],
    width: int,
    *,
    glyph_mode: GlyphMode | None = None,
    min_val: float | None = None,
    max_val: float | None = None,
    role: str = "focus",
) -> str:
    """Render a 1-row `width`-cell sparkline in `braille` (2x horizontal density), `block`, or `ascii`."""
    w = max(1, int(width))
    mode = get_active_capabilities().glyph_mode if glyph_mode is None else glyph_mode
    if not values:
        empty_ch = "·" if mode != "ascii" else "."
        return f"{default_role_sgr('muted')}{empty_ch * w}{ANSI_RESET}"

    lo = min(values) if min_val is None else float(min_val)
    hi = max(values) if max_val is None else float(max_val)
    span = (hi - lo) if hi > lo else 1.0
    col_sgr = default_role_sgr(role)

    if mode == "braille":
        samples = _resample_series(values, w * 2)
        chars: list[str] = []
        for c in range(w):
            v_l = max(0.0, min(1.0, (samples[2 * c] - lo) / span))
            v_r = max(0.0, min(1.0, (samples[2 * c + 1] - lo) / span))
            lvl_l = max(1 if values else 0, int(round(v_l * 4)))
            lvl_r = max(1 if values else 0, int(round(v_r * 4)))
            chars.append(chr(0x2800 + (_SPARK_LEFT_FILL[lvl_l] | _SPARK_RIGHT_FILL[lvl_r])))
        return f"{col_sgr}{''.join(chars)}{ANSI_RESET}"

    samples = _resample_series(values, w)
    ramp = _BLOCK_VERTICAL[1:] if mode == "block" else _ASCII_RAMP[1:]
    top_idx = len(ramp) - 1
    glyphs = [
        ramp[max(0, min(top_idx, int(round(max(0.0, min(1.0, (v - lo) / span)) * top_idx))))]
        for v in samples
    ]
    return f"{col_sgr}{''.join(glyphs)}{ANSI_RESET}"


def render_series_chart(
    values: Sequence[float],
    width: int,
    height: int,
    *,
    glyph_mode: GlyphMode | None = None,
    min_val: float | None = None,
    max_val: float | None = None,
    warn_above: float | None = None,
    crit_above: float | None = None,
    fill: bool = True,
    role: str = "focus",
    color_resolver: Callable[[str], str] | None = None,
) -> list[str]:
    """Render a `width × height` multi-row series chart with `braille`, `block`, or `ascii` glyph modes."""
    w = max(2, int(width))
    h = max(1, int(height))
    mode = get_active_capabilities().glyph_mode if glyph_mode is None else glyph_mode
    resolve = color_resolver or default_role_sgr

    if not values:
        blank = " " * w
        return [blank for _ in range(h)]

    if mode == "braille":
        canvas = BrailleCanvas(w, h)
        canvas.plot_series(
            values,
            min_val=min_val,
            max_val=max_val,
            fill=fill,
            role=role,
            warn_above=warn_above,
            crit_above=crit_above,
        )
        return canvas.render_rows(color_resolver=resolve)

    lo = min(values) if min_val is None else float(min_val)
    hi = max(values) if max_val is None else float(max_val)
    span = (hi - lo) if hi > lo else 1.0
    samples = _resample_series(values, w)

    def _col_role(v: float) -> str:
        if crit_above is not None and v >= crit_above:
            return "error"
        if warn_above is not None and v >= warn_above:
            return "warning"
        return role

    rows_out: list[str] = []
    sub_levels = 8
    total_units = h * sub_levels
    for r in range(h):
        row_from_bottom = h - 1 - r
        cell_floor = row_from_bottom * sub_levels
        parts: list[str] = []
        for v in samples:
            norm = max(0.0, min(1.0, (v - lo) / span))
            units = int(round(norm * total_units))
            rem = max(0, min(sub_levels, units - cell_floor))
            if rem == 0:
                parts.append(" ")
            else:
                sgr = resolve(_col_role(v))
                if mode == "block":
                    ch = _BLOCK_VERTICAL[rem]
                else:
                    ch = "#" if rem >= 6 else ("=" if rem >= 3 else ".")
                parts.append(f"{sgr}{ch}{ANSI_RESET}" if sgr else ch)
        rows_out.append("".join(parts))
    return rows_out


def render_meter_bar(
    ratio: float,
    width: int,
    *,
    glyph_mode: GlyphMode | None = None,
    role: str = "ok",
) -> str:
    """Render a horizontal progress/quota bar of exact `width` cells across `braille`/`block`/`ascii`."""
    w = max(2, int(width))
    clamped = max(0.0, min(1.0, float(ratio)))
    mode = get_active_capabilities().glyph_mode if glyph_mode is None else glyph_mode
    fill_sgr = default_role_sgr(role)
    track_sgr = default_role_sgr("track")

    if mode == "ascii":
        filled = int(round(clamped * w))
        empty = w - filled
        return f"{fill_sgr}{'#' * filled}{track_sgr}{'-' * empty}{ANSI_RESET}"

    total_eighths = int(round(clamped * w * 8))
    full_cells = min(w, total_eighths // 8)
    rem_eighths = total_eighths % 8
    partial = _BLOCK_HORIZONTAL[rem_eighths] if (full_cells < w and rem_eighths > 0) else ""
    used_cells = full_cells + (1 if partial else 0)
    empty_cells = max(0, w - used_cells)
    track_ch = "─"
    return f"{fill_sgr}{'█' * full_cells}{partial}{track_sgr}{track_ch * empty_cells}{ANSI_RESET}"


def _coalesce_cells(cells: Sequence[tuple[str, str]]) -> str:
    """Join `(sgr, glyph)` cells, emitting one SGR per run so a bar is not 40 escapes long."""
    parts: list[str] = []
    current = ""
    for sgr, glyph in cells:
        if sgr != current:
            if current:
                parts.append(ANSI_RESET)
            if sgr:
                parts.append(sgr)
            current = sgr
        parts.append(glyph)
    if current:
        parts.append(ANSI_RESET)
    return "".join(parts)


def _fill_glyphs(ratio: float, width: int) -> tuple[list[str], int]:
    """`width` bar glyphs for `ratio`, and how many of them are filled."""
    total_eighths = int(round(max(0.0, min(1.0, float(ratio))) * width * 8))
    full = min(width, total_eighths // 8)
    rem = total_eighths % 8
    glyphs = ["█"] * full
    if rem and full < width:
        glyphs.append(_BLOCK_HORIZONTAL[rem])
    filled = len(glyphs)
    return glyphs + ["─"] * (width - len(glyphs)), filled


def render_threshold_meter(
    ratio: float,
    width: int,
    *,
    warn_ratio: float | None = None,
    crit_ratio: float | None = None,
    role: str = "ok",
) -> str:
    """A meter bar with the warning and critical marks drawn into it (`│`), not beside it.

    A threshold beside a bar tells you where the line is but not whether you crossed it; a
    mark inside the bar sits exactly where the fill has to reach, which is the whole point of
    an SLO. The mark replaces the cell it lands on, so the bar stays `width` cells wide.
    """
    w = max(2, int(width))
    glyphs, filled = _fill_glyphs(max(0.0, min(1.0, float(ratio))), w)
    marks: dict[int, str] = {}
    for mark_ratio, mark_role in ((warn_ratio, "warning"), (crit_ratio, "error")):
        if mark_ratio is None:
            continue
        pos = min(w - 1, int(round(max(0.0, min(1.0, float(mark_ratio))) * (w - 1))))
        marks[pos] = mark_role
    fill_sgr = default_role_sgr(role)
    track_sgr = default_role_sgr("track")
    cells: list[tuple[str, str]] = []
    for index, glyph in enumerate(glyphs):
        if index in marks:
            cells.append((default_role_sgr(marks[index]), "│"))
        else:
            cells.append((fill_sgr if index < filled else track_sgr, glyph))
    return _coalesce_cells(cells)


def render_stacked_bar(
    values: Sequence[float],
    width: int,
    *,
    roles: Sequence[str] | None = None,
) -> str:
    """A 100%-stacked bar: each value's share of the total, one colour per segment.

    Rounding is done on the cumulative share rather than per segment, so the segments always
    add up to `width` cells instead of drifting a cell short or long.
    """
    w = max(2, int(width))
    parts = [max(0.0, float(value)) for value in values]
    total = sum(parts)
    track_sgr = default_role_sgr("track")
    if total <= 0:
        return _coalesce_cells([(track_sgr, "─")] * w)
    palette = tuple(roles or ("primary", "secondary", "focus", "action", "ok", "warning"))
    cells: list[tuple[str, str]] = []
    for index, value in enumerate(parts):
        start = int(round(sum(parts[:index]) / total * w))
        edge = int(round(sum(parts[: index + 1]) / total * w))
        sgr = default_role_sgr(palette[index % len(palette)])
        cells.extend((sgr, "█") for _ in range(max(0, min(w, edge) - start)))
    cells.extend((track_sgr, "─") for _ in range(max(0, w - len(cells))))
    return _coalesce_cells(cells[:w])


def render_diverging_bar(value: float, span: float, width: int, *, role: str = "focus") -> str:
    """A zero-centred bar: positive grows right of the middle, negative left of it.

    This is the one shape a waterfall needs — a cost that adds to the total and a saving that
    takes away from it read as direction, not as two different numbers.
    """
    w = max(3, int(width))
    mid = w // 2
    limit = max(abs(float(span)), 1e-9)
    length = min(mid, int(round(abs(float(value)) / limit * mid)))
    bar_sgr = default_role_sgr(role)
    cells: list[tuple[str, str]] = [(default_role_sgr("track"), "─")] * w
    cells[mid] = (default_role_sgr("muted"), "│")
    slots = range(mid + 1, mid + 1 + length) if float(value) >= 0 else range(mid - length, mid)
    for slot in slots:
        if 0 <= slot < w:
            cells[slot] = (bar_sgr, "█")
    return _coalesce_cells(cells)


def render_multi_series_chart(
    series: Mapping[str, Sequence[float]],
    width: int,
    height: int,
    *,
    roles: Sequence[str] | None = None,
    min_val: float | None = 0.0,
    max_val: float | None = 100.0,
    warn_above: float | None = None,
    crit_above: float | None = None,
    glyph_mode: GlyphMode | None = None,
    color_resolver: Callable[[str], str] | None = None,
) -> list[str]:
    """Overlay one line per series on a shared canvas — a device per colour, thresholds dotted.

    Only the braille canvas can hold several series at once: `block` and `ascii` draw one
    series per row, so they degrade to the longest series rather than pretending to overlay.
    """
    w = max(2, int(width))
    h = max(1, int(height))
    named = [(name, tuple(values)) for name, values in series.items() if values]
    if not named:
        return [" " * w for _ in range(h)]
    mode = get_active_capabilities().glyph_mode if glyph_mode is None else glyph_mode
    if mode != "braille":
        longest = max(named, key=lambda item: len(item[1]))[1]
        return render_series_chart(
            longest,
            w,
            h,
            glyph_mode=mode,
            min_val=min_val,
            max_val=max_val,
            warn_above=warn_above,
            crit_above=crit_above,
            color_resolver=color_resolver,
        )

    palette = tuple(roles or ("primary", "secondary", "focus", "action", "ok", "warning"))
    canvas = BrailleCanvas(w, h)
    for index, (_, values) in enumerate(named):
        canvas.plot_series(values, min_val=min_val, max_val=max_val, role=palette[index % len(palette)])
    lo = 0.0 if min_val is None else float(min_val)
    hi = 100.0 if max_val is None else float(max_val)
    for threshold, role in ((warn_above, "warning"), (crit_above, "error")):
        if threshold is None or not lo < threshold < hi:
            continue
        y_up = int(round(((threshold - lo) / (hi - lo)) * (canvas.dot_height - 1)))
        canvas.draw_hline_cartesian(y_up, step=4, role=role)
    return canvas.render_rows(color_resolver=color_resolver or default_role_sgr)
