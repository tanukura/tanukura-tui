"""Functional dashboard actions, non-blocking `ActionRunner`, confirm modal & dry-run (`tanukura-tui`)."""

from __future__ import annotations

import concurrent.futures
import textwrap
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.rules import check_predicate
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    _parse_ansi_row_cells,
    fg_hex,
    get_active_look_style,
    get_active_theme,
    visual_cell_width,
)

ActionState = Literal["idle", "running", "ok", "error", "cancelled"]


@dataclass(frozen=True)
class ActionContext:
    """Execution context supplied to every `DashboardAction` handler."""

    screen_ctx: Any
    target: Any
    cancel_event: threading.Event
    dry_run: bool = False


@dataclass(frozen=True)
class DashboardAction:
    """Declarative interactive command-center action bound to a hotkey on a tile or row."""

    id: str
    key: str
    label: str
    handler: Callable[[ActionContext], str | None]
    confirm: str | Callable[[Any], str] | None = None
    dry_run_fn: Callable[[Any], str] | None = None
    guard: str | Callable[[Mapping[str, Any]], bool] | None = None
    run_in_background: bool = False

    def is_enabled(self, target: Any = None) -> bool:
        if self.guard is None:
            return True
        ctx_map: Mapping[str, Any]
        if isinstance(target, Mapping):
            ctx_map = target
        elif hasattr(target, "__dict__"):
            ctx_map = vars(target)
        else:
            ctx_map = {"value": target}
        return check_predicate(self.guard, ctx_map)

    def format_confirm_prompt(self, target: Any = None) -> str | None:
        if self.confirm is None:
            return None
        if callable(self.confirm):
            return str(self.confirm(target))
        if isinstance(target, Mapping):
            try:
                return self.confirm.format_map({k: str(v) for k, v in target.items()})
            except Exception:
                return self.confirm
        return self.confirm


@dataclass(frozen=True)
class ActionStatus:
    """Latest execution status emitted by `ActionRunner` for dashboard header/footer toasts."""

    action_id: str = ""
    state: ActionState = "idle"
    message: str = ""
    updated_at: float = 0.0


class ActionRunner:
    """Worker-thread executor for `run_in_background=True` dashboard actions with cancellation."""

    def __init__(
        self,
        *,
        on_update: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._on_update = on_update
        self._clock = clock
        self._lock = threading.Lock()
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._cancel_event: threading.Event | None = None
        self._status = ActionStatus()

    def status(self) -> ActionStatus:
        with self._lock:
            return self._status

    def set_toast(self, action_id: str, state: ActionState, message: str) -> None:
        with self._lock:
            self._status = ActionStatus(
                action_id=action_id,
                state=state,
                message=message,
                updated_at=self._clock(),
            )
        if self._on_update is not None:
            self._on_update()

    def cancel_active(self) -> bool:
        with self._lock:
            ev = self._cancel_event
            if ev is None or self._status.state != "running":
                return False
            ev.set()
            self._status = ActionStatus(
                action_id=self._status.action_id,
                state="cancelled",
                message=f"Cancelling {self._status.action_id}...",
                updated_at=self._clock(),
            )
        if self._on_update is not None:
            self._on_update()
        return True

    def submit(self, action: DashboardAction, screen_ctx: Any, target: Any) -> None:
        """Dispatch `action` on a background thread (or inline if `run_in_background=False`)."""
        cancel_ev = threading.Event()
        act_ctx = ActionContext(screen_ctx=screen_ctx, target=target, cancel_event=cancel_ev, dry_run=False)

        if not action.run_in_background:
            try:
                msg = action.handler(act_ctx)
                if msg:
                    self.set_toast(action.id, "ok", msg)
            except Exception as exc:
                self.set_toast(action.id, "error", f"{action.label} failed: {exc}")
            return

        with self._lock:
            if self._pool is None:
                self._pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=2,
                    thread_name_prefix="tanukura-dash-act",
                )
            self._cancel_event = cancel_ev
            self._status = ActionStatus(
                action_id=action.id,
                state="running",
                message=f"Running {action.label}...",
                updated_at=self._clock(),
            )
            pool = self._pool

        if self._on_update is not None:
            self._on_update()

        def _worker() -> None:
            try:
                out = action.handler(act_ctx)
                if cancel_ev.is_set():
                    self.set_toast(action.id, "cancelled", f"Cancelled {action.label}")
                else:
                    self.set_toast(action.id, "ok", out or f"{action.label} complete")
            except Exception as exc:
                self.set_toast(action.id, "error", f"{action.label} failed: {exc}")

        pool.submit(_worker)

    def shutdown(self) -> None:
        with self._lock:
            if self._cancel_event is not None:
                self._cancel_event.set()
            pool = self._pool
            self._pool = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)


def format_action_toast(status: ActionStatus, now: float, *, ttl_s: float = 6.0) -> str:
    """Format a compact status pill for the dashboard header when an action is active or recently finished."""
    if status.state == "idle":
        return ""
    if status.state != "running" and status.updated_at > 0.0 and (now - status.updated_at) > ttl_s:
        return ""
    if status.state == "running":
        return f"{fg_hex(STATUS_YELLOW)}⟳ {status.message}{ANSI_RESET}"
    if status.state == "ok":
        return f"{fg_hex(STATUS_GREEN)}✓ {status.message}{ANSI_RESET}"
    if status.state == "cancelled":
        return f"{fg_hex(STATUS_GREY)}⊘ {status.message}{ANSI_RESET}"
    return f"{fg_hex(STATUS_RED)}✗ {status.message}{ANSI_RESET}"


def _splice_modal_line(bg_line: str, modal_line: str, x0: int, modal_w: int, total_cols: int) -> str:
    """Overlay `modal_line` (`modal_w` cells) onto `bg_line` at column `x0`, preserving outer ANSI cells."""
    cells = _parse_ansi_row_cells(bg_line, total_cols)
    left_parts: list[str] = []
    cur_sgr = ""
    for cx in range(min(x0, total_cols)):
        ch, sgr, cw = cells[cx]
        if cw == 0:
            continue
        if cx + cw > x0:
            left_parts.append(" ")
            continue
        if sgr != cur_sgr:
            if cur_sgr:
                left_parts.append(ANSI_RESET)
            if sgr:
                left_parts.append(sgr)
            cur_sgr = sgr
        left_parts.append(ch)
    if cur_sgr:
        left_parts.append(ANSI_RESET)

    right_parts: list[str] = []
    cur_sgr = ""
    x1 = min(total_cols, x0 + modal_w)
    for cx in range(x1, total_cols):
        ch, sgr, cw = cells[cx]
        if cw == 0:
            if cx == x1:
                right_parts.append(" ")
            continue
        if sgr != cur_sgr:
            if cur_sgr:
                right_parts.append(ANSI_RESET)
            if sgr:
                right_parts.append(sgr)
            cur_sgr = sgr
        right_parts.append(ch)
    if cur_sgr:
        right_parts.append(ANSI_RESET)

    clipped_modal = truncate_ansi_cells(modal_line, modal_w)
    pad_modal = " " * max(0, modal_w - visual_cell_width(clipped_modal))
    return f"{''.join(left_parts)}{clipped_modal}{pad_modal}{ANSI_RESET}{''.join(right_parts)}"


def render_confirm_modal_overlay(
    body_lines: Sequence[str],
    body_cols: int,
    body_rows: int,
    *,
    title: str,
    prompt_text: str,
    dry_run_output: str | None = None,
    has_dry_run: bool = False,
) -> tuple[list[str], tuple[int, int, int, int]]:
    """Composite a centered LookStyle confirmation modal onto `body_lines` and return `(lines, modal_rect)`."""
    thm = get_active_theme()
    look = get_active_look_style()
    safe_cols = max(28, int(body_cols))
    safe_rows = max(6, int(body_rows))

    modal_w = min(max(42, safe_cols - 8), 68)
    inner_w = modal_w - 2
    bc = fg_hex(STATUS_YELLOW)
    cc = fg_hex(thm.cream)
    tc = fg_hex(TEXT_SECONDARY)

    head = f" {fg_hex(STATUS_YELLOW)}確認 {cc}{ANSI_BOLD}{title}{ANSI_NORMAL_INTENSITY}{bc} "
    dashes = max(1, inner_w - 1 - visual_cell_width(head))
    top_ln = f"{bc}{look.tl}{look.horiz}{head}{look.horiz * dashes}{look.tr}{ANSI_RESET}"
    div_ln = f"{bc}{look.mid_l}{look.horiz * inner_w}{look.mid_r}{ANSI_RESET}"
    bot_ln = f"{bc}{look.bl}{look.horiz * inner_w}{look.br}{ANSI_RESET}"

    wrapped_prompt = textwrap.wrap(prompt_text, width=max(24, inner_w - 4)) or [prompt_text]
    interior: list[str] = [""]
    for pln in wrapped_prompt[:4]:
        interior.append(f"  {cc}{pln}{ANSI_RESET}")
    interior.append("")

    if dry_run_output is not None:
        interior.append(div_ln)
        interior.append(f"  {fg_hex(thm.focus)}{ANSI_BOLD}Dry-Run Preview:{ANSI_RESET}")
        for dln in (dry_run_output.splitlines() or ["(no changes)"])[:4]:
            interior.append(f"  {tc}{dln[: inner_w - 4]}{ANSI_RESET}")

    interior.append(div_ln)
    dry_hint = f"  ·  {cc}{ANSI_BOLD}d{ANSI_NORMAL_INTENSITY} {tc}dry-run" if has_dry_run else ""
    controls = (
        f"  {fg_hex(STATUS_GREEN)}{ANSI_BOLD}Enter/y{ANSI_NORMAL_INTENSITY} {tc}confirm"
        f"{dry_hint}  ·  {cc}{ANSI_BOLD}Esc/n{ANSI_NORMAL_INTENSITY} {tc}cancel{ANSI_RESET}"
    )
    interior.append(controls)

    box_lines: list[str] = [top_ln]
    for row_txt in interior:
        if row_txt == div_ln:
            box_lines.append(div_ln)
        else:
            clipped = truncate_ansi_cells(row_txt, inner_w)
            pad = " " * max(0, inner_w - visual_cell_width(clipped))
            box_lines.append(f"{bc}{look.vert}{ANSI_RESET}{clipped}{pad}{bc}{look.vert}{ANSI_RESET}")
    box_lines.append(bot_ln)

    modal_h = len(box_lines)
    x0 = max(0, (safe_cols - modal_w) // 2)
    y0 = max(0, (safe_rows - modal_h) // 2)

    out = list(body_lines)
    while len(out) < safe_rows:
        out.append("")
    for dy, mline in enumerate(box_lines):
        ry = y0 + dy
        if 0 <= ry < len(out):
            out[ry] = _splice_modal_line(out[ry], mline, x0, modal_w, safe_cols)

    return out, (x0, y0, modal_w, modal_h)
