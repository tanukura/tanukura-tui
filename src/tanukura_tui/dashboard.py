"""Unified Command Center Dashboard runner, view tabs, focus model & snapshot renderer (`tanukura-tui`)."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import IO, Any

from tanukura_tui.actions import (
    ActionRunner,
    DashboardAction,
    format_action_toast,
    render_confirm_modal_overlay,
)
from tanukura_tui.datasource import DashboardScheduler, DataSource
from tanukura_tui.engine import (
    ANIM_POLL_S,
    DEFAULT_POLL_S,
    FrameDiffer,
    Key,
    LiveFramePacer,
    compose_framed_screen,
    get_terminal_size,
    read_key,
    trigger_wave_selection_pulse,
)
from tanukura_tui.layout import GridItemSpec, TileRect, composite_tile_canvas, solve_bento_grid
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    BORDER_ZINC,
    SLOT_DISABLED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    fg_hex,
    format_branded_heading,
    format_fixed_footer_bar,
    get_active_background_id,
    get_active_look_id,
    get_active_theme,
    get_wave_animator,
    visual_cell_width,
)
from tanukura_tui.widgets import DashboardWidget

DASHBOARD_FOOTER_SLOTS: tuple[tuple[str, str, str], ...] = (
    ("tab", "Tab", "tile"),
    ("move", "↑/↓", "nav"),
    ("select", "Enter", "inspect"),
    ("zoom", "z", "zoom"),
    ("refresh", "r", "refresh"),
    ("pause", "p", "pause"),
    ("theme", "t", "style"),
    ("back", "Esc", "back"),
    ("exit", "Ctrl+Q", "exit"),
)


@dataclass(frozen=True)
class TileSpec:
    """Placement & widget binding for one Bento tile inside a `DashboardView`."""

    id: str
    widget: DashboardWidget
    col_span: int = 6
    min_height: int = 6
    flex_height: int = 1
    focusable: bool | None = None
    max_height: int | None = None

    @property
    def is_focusable(self) -> bool:
        return self.widget.focusable if self.focusable is None else bool(self.focusable)

    def to_grid_item(self) -> GridItemSpec:
        return GridItemSpec(
            id=self.id,
            col_span=self.col_span,
            min_height=self.min_height,
            flex_height=self.flex_height,
            focusable=self.is_focusable,
            max_height=self.max_height,
        )


@dataclass(frozen=True)
class DashboardView:
    """Named tab view inside a `DashboardSpec` (switched via `1..9` or `[` / `]`)."""

    name: str
    tiles: Sequence[TileSpec]
    kanji: str = "監視"


@dataclass(frozen=True)
class DashboardSpec:
    """Declarative multi-view Command Center Dashboard specification."""

    views: Sequence[DashboardView]
    sources: Sequence[DataSource[Any]] = field(default_factory=tuple)
    global_actions: Sequence[DashboardAction] = field(default_factory=tuple)


@dataclass
class DashboardCursorState:
    """Persisted view/focus/zoom state across screen pushes and pops."""

    view_index: int = 0
    focused_tile_id: str | None = None
    zoomed_tile_id: str | None = None
    scroll_y: int = 0


@dataclass
class _PendingConfirm:
    action: DashboardAction
    target: Any
    prompt_text: str
    dry_run_output: str | None = None


class BentoDashboardRunner:
    """Interactive & headless multi-tile Bento Command Center engine used by `TuiApp`."""

    def __init__(
        self,
        title: str,
        spec: DashboardSpec,
        *,
        screen_ctx: Any,
        extra_sources: Sequence[DataSource[Any]] = (),
        brand_glyph: str = "狸",
        enable_appearance_studio: bool = True,
        can_go_back: bool = False,
        on_open_studio: Callable[[], None] | None = None,
        should_yield: Callable[[], bool] | None = None,
        state_holder: DashboardCursorState | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._spec = spec
        self._ctx = screen_ctx
        self._brand_glyph = brand_glyph
        self._enable_studio = enable_appearance_studio
        self._can_go_back = can_go_back
        self._on_open_studio = on_open_studio
        self._should_yield = should_yield
        self._output = output
        self._custom_key_source = key_source is not None
        self._key_source = key_source
        self._size = size or get_terminal_size
        self._clock = clock
        self._pacer = LiveFramePacer(clock)

        all_sources: list[DataSource[Any]] = [*extra_sources, *spec.sources]
        self._scheduler = DashboardScheduler(all_sources, clock=clock)
        self._action_runner = ActionRunner(
            on_update=lambda: self._scheduler._wake_event.set(),
            clock=clock,
        )
        self._differ = FrameDiffer()

        self._state = state_holder or DashboardCursorState()
        self._pending_confirm: _PendingConfirm | None = None
        self._epoch = clock()
        # Per-tile render cache: tile_id -> (cache_key_tuple, rendered_lines)
        self._tile_cache: dict[str, tuple[tuple[Any, ...], list[str]]] = {}

        self._normalize_focus()

    def _active_view(self) -> DashboardView | None:
        if not self._spec.views:
            return None
        idx = max(0, min(self._state.view_index, len(self._spec.views) - 1))
        self._state.view_index = idx
        return self._spec.views[idx]

    def _focusable_tiles(self, view: DashboardView | None) -> list[TileSpec]:
        if view is None:
            return []
        return [t for t in view.tiles if t.is_focusable]

    def _normalize_focus(self) -> None:
        view = self._active_view()
        focusable = self._focusable_tiles(view)
        if not focusable:
            self._state.focused_tile_id = None
            self._state.zoomed_tile_id = None
            return
        valid_ids = {t.id for t in focusable}
        if self._state.focused_tile_id not in valid_ids:
            self._state.focused_tile_id = focusable[0].id
        if self._state.zoomed_tile_id is not None and self._state.zoomed_tile_id not in {t.id for t in (view.tiles if view else ())}:
            self._state.zoomed_tile_id = None

    def _focused_tile(self) -> TileSpec | None:
        view = self._active_view()
        if view is None or self._state.focused_tile_id is None:
            return None
        return next((t for t in view.tiles if t.id == self._state.focused_tile_id), None)

    def _cycle_focus(self, delta: int) -> None:
        view = self._active_view()
        focusable = self._focusable_tiles(view)
        if not focusable:
            return
        ids = [t.id for t in focusable]
        cur_idx = ids.index(self._state.focused_tile_id) if self._state.focused_tile_id in ids else 0
        nxt_id = ids[(cur_idx + delta) % len(ids)]
        self._state.focused_tile_id = nxt_id
        if self._state.zoomed_tile_id is not None:
            self._state.zoomed_tile_id = nxt_id
        self._tile_cache.clear()

    def _switch_view(self, new_index: int) -> None:
        if not self._spec.views:
            return
        clamped = max(0, min(new_index, len(self._spec.views) - 1))
        if clamped != self._state.view_index:
            self._state.view_index = clamped
            self._state.focused_tile_id = None
            self._state.zoomed_tile_id = None
            self._state.scroll_y = 0
            self._tile_cache.clear()
            self._normalize_focus()

    def _compose_header(self, usable_cols: int, now: float) -> str:
        thm = get_active_theme()
        left = format_branded_heading(self._title, brand_glyph=self._brand_glyph)

        tabs_parts: list[str] = []
        if len(self._spec.views) > 1:
            for idx, v in enumerate(self._spec.views):
                active = idx == self._state.view_index
                if active:
                    tabs_parts.append(
                        f"{fg_hex(thm.primary)}[{fg_hex(thm.cream)}{ANSI_BOLD}{idx + 1}:{v.kanji} {v.name}{ANSI_NORMAL_INTENSITY}{fg_hex(thm.primary)}]{ANSI_RESET}"
                    )
                else:
                    tabs_parts.append(f"{fg_hex(SLOT_DISABLED)} {idx + 1}:{v.name} {ANSI_RESET}")
        tabs_str = f"  {''.join(tabs_parts)}" if tabs_parts else ""

        right_pills: list[str] = []
        if self._scheduler.paused:
            right_pills.append(f"{fg_hex(STATUS_YELLOW)}{ANSI_BOLD}[⏸ PAUSED]{ANSI_RESET}")
        toast = format_action_toast(self._action_runner.status(), now)
        if toast:
            right_pills.append(toast)
        right_str = "  ".join(right_pills)

        left_full = f"{left}{tabs_str}"
        if not right_str:
            return left_full
        gap = usable_cols - visual_cell_width(left_full) - visual_cell_width(right_str)
        if gap >= 2:
            return f"{left_full}{' ' * gap}{right_str}"
        return left_full

    def _compose_footer(self, now: float) -> str:
        thm = get_active_theme()
        view = self._active_view()
        ft = self._focused_tile()
        sec_label = f"{view.name} · {ft.widget.title}" if (view and ft and hasattr(ft.widget, "title")) else (view.name if view else self._title)

        active_slots = {"move", "select", "zoom", "refresh", "pause", "exit"}
        if len(self._focusable_tiles(view)) > 1:
            active_slots.add("tab")
        if self._can_go_back or self._state.zoomed_tile_id is not None:
            active_slots.add("back")
        if self._enable_studio:
            active_slots.add("theme")

        # Prepend focused tile's custom row/tile hotkeys if any are enabled
        extra_slots: list[tuple[str, str, str]] = []
        if ft is not None:
            target = ft.widget.selected_target()
            for act in ft.widget.active_actions():
                if act.is_enabled(target):
                    sid = f"act_{act.id}"
                    extra_slots.append((sid, "Space" if act.key == " " else act.key, act.label))
                    active_slots.add(sid)

        slots = (*extra_slots[:2], *DASHBOARD_FOOTER_SLOTS)
        elapsed = max(0.0, now - self._epoch)
        if self._pending_confirm is not None:
            return (
                f"{fg_hex(thm.primary)}{self._brand_glyph} "
                f"{fg_hex(BORDER_ZINC)}[{fg_hex(STATUS_YELLOW)}{ANSI_BOLD}{'Confirm Action':<24}{ANSI_NORMAL_INTENSITY}{fg_hex(BORDER_ZINC)}]  "
                f"{fg_hex(thm.cream)}{ANSI_BOLD}Enter/y{ANSI_NORMAL_INTENSITY} {fg_hex(TEXT_SECONDARY)}confirm · "
                f"{fg_hex(thm.cream)}{ANSI_BOLD}Esc/n{ANSI_NORMAL_INTENSITY} {fg_hex(TEXT_SECONDARY)}cancel{ANSI_RESET}"
            )
        return format_fixed_footer_bar(
            sec_label,
            active_slots,
            elapsed_sec=elapsed,
            slots=slots,
            brand_glyph=self._brand_glyph,
        )

    def render_frame(self, cols: int | None = None, rows: int | None = None) -> list[str]:
        """Compose a single complete `(cols, rows)` dashboard frame (used for both live UI & snapshots)."""
        if cols is None or rows is None:
            c_sz, r_sz = self._size()
            cols = cols or c_sz
            rows = rows or r_sz
        usable_cols = max(24, int(cols) - 1)
        rows_avail = max(6, int(rows))
        body_rows = max(4, rows_avail - 4)
        now = self._clock()

        view = self._active_view()
        if view is None or not view.tiles:
            return compose_framed_screen(
                self._compose_header(usable_cols, now),
                ["  (empty dashboard view)"],
                self._compose_footer(now),
                usable_cols=usable_cols,
                rows_avail=rows_avail,
                now_ts=now,
            )

        self._normalize_focus()
        grid_items = [t.to_grid_item() for t in view.tiles]
        sol = solve_bento_grid(
            grid_items,
            usable_cols,
            body_rows,
            zoomed_id=self._state.zoomed_tile_id,
            focused_id=self._state.focused_tile_id,
            scroll_y=self._state.scroll_y,
        )
        self._state.scroll_y = sol.scroll_y

        tile_by_id = {t.id: t for t in view.tiles}
        sources_map = self._scheduler.sources
        rev_token = self._scheduler.combined_revision()
        look_id = get_active_look_id()
        thm_id = get_active_theme().id
        bg_id = get_active_background_id()

        rendered_pairs: list[tuple[TileRect, Sequence[str]]] = []
        for rect in sol.visible_rects:
            tspec = tile_by_id[rect.id]
            is_focused = (self._pending_confirm is None) and (rect.id == self._state.focused_tile_id) and tspec.is_focusable
            is_zoomed = rect.id == self._state.zoomed_tile_id
            # Focused tiles skip cache on key actions; unfocused tiles cache across Wagara wave frames!
            cache_key = (rect.width, rect.height, is_focused, is_zoomed, rev_token, look_id, thm_id, bg_id)
            cached = self._tile_cache.get(rect.id)
            if not is_focused and cached is not None and cached[0] == cache_key:
                box_lines = cached[1]
            else:
                box_lines = tspec.widget.render_tile(
                    rect.width,
                    rect.height,
                    focused=is_focused,
                    zoomed=is_zoomed,
                    sources=sources_map,
                )
                self._tile_cache[rect.id] = (cache_key, box_lines)
            rendered_pairs.append((rect, box_lines))

        body_lines, protected_rects = composite_tile_canvas(rendered_pairs, usable_cols, body_rows)

        if self._pending_confirm is not None:
            body_lines, modal_rect = render_confirm_modal_overlay(
                body_lines,
                usable_cols,
                body_rows,
                title=self._pending_confirm.action.label.title(),
                prompt_text=self._pending_confirm.prompt_text,
                dry_run_output=self._pending_confirm.dry_run_output,
                has_dry_run=(self._pending_confirm.action.dry_run_fn is not None),
            )
            protected_rects.append(modal_rect)

        return compose_framed_screen(
            self._compose_header(usable_cols, now),
            body_lines,
            self._compose_footer(now),
            usable_cols=usable_cols,
            rows_avail=rows_avail,
            protected_rects=protected_rects,
            now_ts=now,
        )

    def _trigger_action(self, action: DashboardAction, target: Any) -> None:
        prompt_txt = action.format_confirm_prompt(target)
        if prompt_txt is not None:
            self._pending_confirm = _PendingConfirm(action=action, target=target, prompt_text=prompt_txt)
            return
        self._execute_confirmed_action(action, target)

    def _execute_confirmed_action(self, action: DashboardAction, target: Any) -> None:
        trigger_wave_selection_pulse(self._clock())
        self._tile_cache.clear()
        self._action_runner.submit(action, self._ctx, target)
        if not action.run_in_background:
            self._differ.reset()
        self._scheduler.refresh_all()

    def _read_next_key(self) -> str:
        if self._key_source is not None:
            return self._key_source()
        anim_needed = get_wave_animator().needs_live_repaint(self._clock())
        if anim_needed:
            poll_budget = self._pacer.poll_timeout(animating=True)
        else:
            poll_budget = min(DEFAULT_POLL_S * 2.0, self._scheduler.next_deadline_delay(0.18))
        return read_key(timeout=max(0.015, poll_budget))

    def run(self) -> str:
        """Run the live dashboard loop until back/exit/navigation; returns exit reason."""
        import sys

        out_stream = self._output if self._output is not None else sys.stdout
        self._scheduler.start(prime_synchronously=self._custom_key_source)
        self._differ.reset()
        last_size = self._size()

        try:
            while True:
                if self._should_yield is not None and self._should_yield():
                    return "yield"

                self._scheduler.tick()
                self._scheduler.consume_wakeup()
                # Keep the canvas cadence on the clock even when keys or sources repaint early.
                self._pacer.frame_due()
                frame = self.render_frame()
                self._differ.write_frame(out_stream, frame)

                key = self._read_next_key()
                if not key:
                    cur_size = self._size()
                    if cur_size != last_size:
                        last_size = cur_size
                        self._differ.reset()
                    if self._custom_key_source:
                        # A host key source returns at once; yield so an idle dashboard is not a busy spin.
                        time.sleep(ANIM_POLL_S)
                    continue

                # 1. Modal Confirmation Intercept
                if self._pending_confirm is not None:
                    pend = self._pending_confirm
                    if key in (Key.ENTER, "y", "Y"):
                        self._pending_confirm = None
                        self._execute_confirmed_action(pend.action, pend.target)
                    elif key in ("d", "D") and pend.action.dry_run_fn is not None:
                        try:
                            pend.dry_run_output = pend.action.dry_run_fn(pend.target)
                        except Exception as exc:
                            pend.dry_run_output = f"Dry-run error: {exc}"
                    elif key in (Key.ESCAPE, "n", "N", "q", "ctrl-c"):
                        self._pending_confirm = None
                    continue

                # 2. Global Exit / Back / Cancel Active Background Action
                if key == "ctrl-q":
                    return "exit"
                if key == "ctrl-c":
                    if self._action_runner.cancel_active():
                        continue
                    return "back"
                if key in (Key.ESCAPE, "q"):
                    if self._state.zoomed_tile_id is not None and key == Key.ESCAPE:
                        self._state.zoomed_tile_id = None
                        self._tile_cache.clear()
                        continue
                    if key == "q" and self._can_go_back:
                        return "back"
                    return "back"

                # 3. View Tab Switching (`1..9`, `[`, `]`)
                if len(key) == 1 and "1" <= key <= "9":
                    idx = ord(key) - ord("1")
                    if idx < len(self._spec.views):
                        self._switch_view(idx)
                        continue
                if key == "]" and len(self._spec.views) > 1:
                    self._switch_view((self._state.view_index + 1) % len(self._spec.views))
                    continue
                if key == "[" and len(self._spec.views) > 1:
                    self._switch_view((self._state.view_index - 1) % len(self._spec.views))
                    continue

                # 4. Tile Focus Cycling (`Tab` / `Shift+Tab`) & Zoom (`z`)
                if key == Key.TAB:
                    self._cycle_focus(1)
                    continue
                if key == Key.SHIFT_TAB:
                    self._cycle_focus(-1)
                    continue
                if key == "z":
                    ft = self._focused_tile()
                    if ft is not None:
                        self._state.zoomed_tile_id = None if self._state.zoomed_tile_id == ft.id else ft.id
                        self._tile_cache.clear()
                    continue

                # 5. Live Polling Controls (`p` pause, `r` refresh) & Studio (`t`)
                if key == "p":
                    self._scheduler.set_paused(not self._scheduler.paused)
                    self._tile_cache.clear()
                    continue
                if key == "r":
                    self._scheduler.refresh_all()
                    if self._custom_key_source:
                        self._scheduler.prime_all()
                    self._action_runner.set_toast("refresh", "ok", "Refreshed feeds")
                    self._tile_cache.clear()
                    continue
                if key == "t" and self._enable_studio and self._on_open_studio is not None:
                    self._on_open_studio()
                    self._tile_cache.clear()
                    self._differ.reset()
                    continue

                # 6. Delegate Key to Focused Tile Widget
                ft = self._focused_tile()
                if ft is not None:
                    prev_stack_check = self._should_yield() if self._should_yield is not None else False
                    outcome = ft.widget.handle_key(key, self._ctx)
                    self._tile_cache.pop(ft.id, None)
                    if isinstance(outcome, DashboardAction):
                        self._trigger_action(outcome, ft.widget.selected_target())
                        continue
                    if outcome is True:
                        # Sub-modals like `ctx.pager` or `ctx.prompt` may have painted to stdout
                        self._differ.reset()
                        if not prev_stack_check and self._should_yield is not None and self._should_yield():
                            return "yield"
                        continue

                # 7. Global Dashboard Actions
                for g_act in self._spec.global_actions:
                    if g_act.key == key and g_act.is_enabled(None):
                        self._trigger_action(g_act, None)
                        break
        finally:
            self._scheduler.stop()
            self._action_runner.shutdown()
