"""12-column responsive Bento grid layout solver, tile framing & compositor (`tanukura-tui`).

Supports:
- Wide (`>= 112` cols): 12-column Bento grid with Wagara gutters & proportional row normalization
- Medium (`78..111` cols): 2-column responsive reflow
- Narrow (`< 78` cols): 1-column scrollable stack
- Full-screen single-tile Zoom (`z`)
- O(1) `protected_rects` output for `apply_canvas_circle_pattern` so Wagara shaders never bleed inside tiles
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.themes import scale_hex_brightness
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    fg_hex,
    get_active_look_style,
    get_active_theme,
    slice_visual_cells,
    visual_cell_width,
)

LayoutMode = Literal["wide", "medium", "narrow", "zoom"]
TileSeverity = Literal["normal", "ok", "warning", "error", "stale", "paused"]

GRID_COLUMNS = 12


@dataclass(frozen=True)
class TileRect:
    """Concrete 0-indexed bounding box `(x, y, width, height)` inside the framed screen body."""

    id: str
    x: int
    y: int
    width: int
    height: int

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)


@dataclass(frozen=True)
class GridItemSpec:
    """Declarative sizing & responsiveness rules for a single tile in a Bento grid."""

    id: str
    col_span: int = 6
    min_height: int = 6
    flex_height: int = 1
    focusable: bool = True
    max_height: int | None = None


@dataclass(frozen=True)
class GridSolution:
    """Resolved positions and viewport window for a Bento dashboard view."""

    rects: dict[str, TileRect]
    visible_rects: tuple[TileRect, ...]
    scroll_y: int
    max_scroll_y: int
    mode: LayoutMode


def _effective_span(raw_span: int, mode: LayoutMode) -> int:
    clamped = max(1, min(GRID_COLUMNS, int(raw_span)))
    if mode == "narrow":
        return GRID_COLUMNS
    if mode == "medium":
        return GRID_COLUMNS if clamped >= 7 else 6
    return clamped


def _pack_rows(items: Sequence[GridItemSpec], mode: LayoutMode) -> list[list[tuple[GridItemSpec, int]]]:
    rows: list[list[tuple[GridItemSpec, int]]] = []
    cur_row: list[tuple[GridItemSpec, int]] = []
    cur_used = 0
    for it in items:
        span = _effective_span(it.col_span, mode)
        if cur_row and cur_used + span > GRID_COLUMNS:
            rows.append(cur_row)
            cur_row = [(it, span)]
            cur_used = span
        else:
            cur_row.append((it, span))
            cur_used += span
    if cur_row:
        rows.append(cur_row)
    return rows


def solve_bento_grid(
    items: Sequence[GridItemSpec],
    body_cols: int,
    body_rows: int,
    *,
    zoomed_id: str | None = None,
    focused_id: str | None = None,
    scroll_y: int = 0,
) -> GridSolution:
    """Solve 2D `TileRect` coordinates for `items` within `body_cols × body_rows`."""
    safe_cols = max(20, int(body_cols))
    safe_rows = max(4, int(body_rows))

    if not items:
        return GridSolution({}, (), 0, 0, "wide")

    if zoomed_id is not None:
        target = next((it for it in items if it.id == zoomed_id), None)
        if target is not None:
            mx = 4 if safe_cols >= 100 else (2 if safe_cols >= 84 else 0)
            my = 2 if safe_rows >= 20 else (1 if safe_rows >= 12 else 0)
            zr = TileRect(
                id=target.id,
                x=mx,
                y=my,
                width=max(16, safe_cols - 2 * mx),
                height=max(4, safe_rows - 2 * my),
            )
            return GridSolution({zr.id: zr}, (zr,), 0, 0, "zoom")

    mode: LayoutMode = "wide" if safe_cols >= 112 else ("medium" if safe_cols >= 78 else "narrow")
    # Intentional *Ma* (negative space) channels (`>= 5` cols on wide screens) so `dist >= 3`
    # Wagara background patterns & procedural wave/raindrop shaders shine around & between tiles!
    if mode == "wide":
        margin_x = 6 if safe_cols >= 136 else 4
        gap_x = 6 if safe_cols >= 136 else 4
    elif mode == "medium":
        margin_x = 3
        gap_x = 4
    else:
        margin_x = 0
        gap_x = 0

    packed = _pack_rows(items, mode)
    num_rows = len(packed)

    row_mins = [max(max(4, it.min_height) for it, _sp in r) for r in packed]
    row_flexes = [max(max(0, it.flex_height) for it, _sp in r) for r in packed]
    row_maxes: list[int | None] = []
    for r_idx, r in enumerate(packed):
        explicit_caps = [it.max_height for it, _sp in r if it.max_height is not None]
        if explicit_caps:
            row_maxes.append(max(row_mins[r_idx], max(explicit_caps)))
        elif row_flexes[r_idx] == 0:
            row_maxes.append(row_mins[r_idx])
        else:
            # Default breathable cap so cards float on the Wagara canvas instead of swallowing 100% of tall screens
            row_maxes.append(row_mins[r_idx] + 3)

    min_sum = sum(row_mins)
    if num_rows > 1 and safe_rows >= min_sum + (num_rows - 1) * 3 + 6:
        gap_y = 3
    elif num_rows > 1 and safe_rows >= min_sum + (num_rows - 1) * 2 + 4:
        gap_y = 2
    else:
        gap_y = 1

    total_gaps = gap_y * max(0, num_rows - 1)
    min_total_no_pad = min_sum + total_gaps
    min_pad_y = 2 if safe_rows >= min_total_no_pad + 6 else (1 if safe_rows >= min_total_no_pad + 2 else 0)
    avail_rows = safe_rows - 2 * min_pad_y - total_gaps

    # Gently compress min heights (never below 4) if slightly taller than terminal on wide/medium
    heights = list(row_mins)
    if sum(heights) > avail_rows and mode != "narrow":
        while sum(heights) > avail_rows and any(h > 4 for h in heights):
            tallest = max(range(num_rows), key=lambda idx: heights[idx])
            if heights[tallest] <= 4:
                break
            heights[tallest] -= 1

    # Distribute surplus vertical rows up to each row's `row_maxes` cap, leaving the rest as open Wagara canvas!
    surplus = avail_rows - sum(heights)
    total_flex = sum(row_flexes)
    if surplus > 0 and total_flex > 0:
        for idx, flex_val in enumerate(row_flexes):
            if flex_val <= 0 or surplus <= 0:
                continue
            share = max(1, (surplus * flex_val) // total_flex)
            cap_h = row_maxes[idx]
            room = (cap_h - heights[idx]) if cap_h is not None else share
            add = max(0, min(surplus, share, room))
            heights[idx] += add
            surplus -= add

    used_block_h = sum(heights) + total_gaps
    pad_top = max(min_pad_y, (safe_rows - used_block_h) // 2) if safe_rows > used_block_h else 0
    pad_bot = max(0, safe_rows - used_block_h - pad_top)

    inner_total_w = max(16, safe_cols - 2 * margin_x)
    all_rects: dict[str, TileRect] = {}
    ordered_rects: list[TileRect] = []

    cur_y = pad_top
    for r_idx, row_entries in enumerate(packed):
        r_h = heights[r_idx]
        n_cols = len(row_entries)
        row_avail_w = max(n_cols * 10, inner_total_w - gap_x * max(0, n_cols - 1))
        span_sum = max(1, sum(sp for _it, sp in row_entries))

        widths: list[int] = []
        used_w = 0
        for c_idx, (_it, sp) in enumerate(row_entries):
            if c_idx == n_cols - 1:
                w_cell = max(10, row_avail_w - used_w)
            else:
                w_cell = max(10, int(round((row_avail_w * sp) / span_sum)))
                used_w += w_cell
            widths.append(w_cell)

        cur_x = margin_x
        for (it, _sp), w_cell in zip(row_entries, widths, strict=True):
            rect = TileRect(id=it.id, x=cur_x, y=cur_y, width=w_cell, height=r_h)
            all_rects[it.id] = rect
            ordered_rects.append(rect)
            cur_x += w_cell + gap_x

        cur_y += r_h + (gap_y if r_idx < num_rows - 1 else 0)

    virtual_height = cur_y + pad_bot
    max_scroll = max(0, virtual_height - safe_rows)
    eff_scroll = max(0, min(scroll_y, max_scroll))

    # Ensure focused tile stays inside vertical scroll window when overflowing
    if max_scroll > 0 and focused_id and focused_id in all_rects:
        fr = all_rects[focused_id]
        if fr.y < eff_scroll:
            eff_scroll = fr.y
        elif fr.y + fr.height > eff_scroll + safe_rows:
            eff_scroll = min(max_scroll, max(0, fr.y + fr.height - safe_rows))

    visible: list[TileRect] = []
    for r in ordered_rects:
        vy0 = r.y - eff_scroll
        vy1 = vy0 + r.height
        if vy1 <= 0 or vy0 >= safe_rows:
            continue
        # Only include tiles whose top and bottom fit or clip cleanly within viewport
        clipped_y = max(0, vy0)
        clipped_h = min(safe_rows, vy1) - clipped_y
        if clipped_h >= 2:
            visible.append(TileRect(id=r.id, x=r.x, y=clipped_y, width=r.width, height=clipped_h))

    return GridSolution(
        rects=all_rects,
        visible_rects=tuple(visible),
        scroll_y=eff_scroll,
        max_scroll_y=max_scroll,
        mode=mode,
    )


def render_dashboard_tile_box(
    kanji: str,
    title: str,
    content_rows: Sequence[str],
    *,
    width: int,
    height: int,
    focused: bool = False,
    badge: str = "",
    severity: TileSeverity = "normal",
    zoomed: bool = False,
) -> list[str]:
    """Render a LookStyle-framed Bento tile padded/clipped to exact `width × height` cells."""
    thm = get_active_theme()
    look = get_active_look_style()
    outer_w = max(12, width)
    outer_h = max(2, height)
    inner_w = max(8, outer_w - 2)
    inner_h = max(0, outer_h - 2)

    if severity == "error":
        border_hex = STATUS_RED
    elif severity == "warning":
        border_hex = STATUS_YELLOW
    elif focused:
        border_hex = thm.primary
    else:
        # Tint unfocused tiles with the active Craft Theme's primary lacquer shade so switching themes transforms the whole dash!
        border_hex = scale_hex_brightness(thm.primary, 0.56)

    tl = look.tl if (focused or severity in ("warning", "error")) else look.inactive_tl
    tr = look.tr if (focused or severity in ("warning", "error")) else look.inactive_tr
    bl = look.bl if (focused or severity in ("warning", "error")) else look.inactive_bl
    br = look.br if (focused or severity in ("warning", "error")) else look.inactive_br
    hz = look.horiz if (focused or severity in ("warning", "error")) else look.inactive_horiz
    vt = look.vert if (focused or severity in ("warning", "error")) else look.inactive_vert

    bc = fg_hex(border_hex)
    title_col = thm.cream if focused else scale_hex_brightness(thm.cream, 0.82)
    title_weight = ANSI_BOLD if focused else ""

    badge_parts: list[str] = []
    if zoomed:
        badge_parts.append(f"{fg_hex(thm.focus)}[ZOOM]{bc}")
    if badge:
        if severity == "error":
            b_col = fg_hex(STATUS_RED)
        elif severity == "warning":
            b_col = fg_hex(STATUS_YELLOW)
        elif severity == "ok":
            b_col = fg_hex(STATUS_GREEN)
        elif severity in ("stale", "paused"):
            b_col = fg_hex(STATUS_GREY)
        else:
            b_col = fg_hex(thm.secondary if focused else TEXT_SECONDARY)
        badge_parts.append(f"{b_col}{look.pill_open}{badge}{look.pill_close}{bc}")
    right_span = f" {' '.join(badge_parts)} " if badge_parts else ""
    right_cells = visual_cell_width(right_span)

    kanji_prefix = f"{fg_hex(thm.primary)}{kanji} " if kanji else ""
    kanji_cells = visual_cell_width(kanji_prefix)
    max_title_w = max(3, inner_w - 4 - kanji_cells - right_cells)
    safe_title = title
    if visual_cell_width(safe_title) > max_title_w:
        safe_title = slice_visual_cells(safe_title, 0, max(1, max_title_w - 1)).rstrip() + "…"

    left_span = f" {kanji_prefix}{title_weight}{fg_hex(title_col)}{safe_title}{ANSI_NORMAL_INTENSITY}{bc} "
    left_cells = visual_cell_width(left_span)
    mid_dashes = max(1, inner_w - 1 - left_cells - right_cells)
    used_top = 1 + left_cells + mid_dashes + right_cells
    tail_dashes = max(0, inner_w - used_top)

    top_line = f"{bc}{tl}{hz}{left_span}{hz * mid_dashes}{right_span}{hz * tail_dashes}{tr}{ANSI_RESET}"
    bot_line = f"{bc}{bl}{hz * inner_w}{br}{ANSI_RESET}"

    rows_out: list[str] = [top_line]
    for idx in range(inner_h):
        raw_line = content_rows[idx] if idx < len(content_rows) else ""
        clipped = truncate_ansi_cells(raw_line, inner_w)
        pad = " " * max(0, inner_w - visual_cell_width(clipped))
        rows_out.append(f"{bc}{vt}{ANSI_RESET}{clipped}{pad}{bc}{vt}{ANSI_RESET}")
    rows_out.append(bot_line)
    return rows_out


def composite_tile_canvas(
    rendered_tiles: Sequence[tuple[TileRect, Sequence[str]]],
    body_cols: int,
    body_rows: int,
) -> tuple[list[str], list[tuple[int, int, int, int]]]:
    """Composite multiple `TileRect` boxes onto a `body_rows × body_cols` canvas.

    Returns `(body_lines, protected_rects)` ready for `compose_framed_screen(..., protected_rects=...)`.
    """
    safe_cols = max(1, int(body_cols))
    safe_rows = max(1, int(body_rows))

    row_segments: list[list[tuple[int, int, str]]] = [[] for _ in range(safe_rows)]
    protected_rects: list[tuple[int, int, int, int]] = []

    for rect, lines in rendered_tiles:
        if rect.width <= 0 or rect.height <= 0:
            continue
        protected_rects.append(rect.as_tuple())
        for dy in range(rect.height):
            ry = rect.y + dy
            if ry < 0 or ry >= safe_rows:
                continue
            raw_ln = lines[dy] if dy < len(lines) else ""
            max_w = min(rect.width, max(0, safe_cols - rect.x))
            if max_w <= 0:
                continue
            clipped = truncate_ansi_cells(raw_ln, max_w)
            pad = " " * max(0, max_w - visual_cell_width(clipped))
            row_segments[ry].append((rect.x, max_w, f"{clipped}{pad}{ANSI_RESET}"))

    body_lines: list[str] = []
    for ry in range(safe_rows):
        segs = sorted(row_segments[ry], key=lambda item: item[0])
        if not segs:
            body_lines.append("")
            continue
        parts: list[str] = []
        cursor_x = 0
        for sx, sw, text in segs:
            if sx < cursor_x:
                continue
            if sx > cursor_x:
                parts.append(" " * (sx - cursor_x))
            parts.append(text)
            cursor_x = sx + sw
        body_lines.append("".join(parts))

    return body_lines, protected_rects
