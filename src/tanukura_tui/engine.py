"""Self-contained zero-dependency VT100/ANSI TUI engine owned by `tanukura-bento-suite`.

Provides:
- Active theme structural T-junction rules (`───┬───` top, continuous `│` center, `───┴───` bottom above footer)
- Traditional Japanese Wagara canvas with 1-character near-black fade around lines & Bentos
- **Independent Right-Pane Scrolling** (`PgUp`/`PgDn`, `←`/`→`, `J`/`K`, or `Tab` into Right Pane + `↑`/`↓`)
  with a live proportional scrollbar thumb on the right edge while the left pane stays completely fixed!
- `BentoSectionMenu`, `BentoMenu`, `BentoPager`, and `BentoTextInput`
"""

from __future__ import annotations

import atexit
import contextlib
import os
import re
import shutil
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import IO, Any

from tanukura_tui.capabilities import get_active_capabilities
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_RESET,
    LEFT_BENTO_MARGIN,
    SLOT_DISABLED,
    STATUS_GREY,
    TEXT_SECONDARY,
    apply_canvas_circle_pattern,
    char_cell_width,
    compose_sticky_footer_row,
    compute_pane_gutter,
    fg_hex,
    get_active_look_style,
    get_active_theme,
    get_wave_animator,
    pane_divider,
    render_horizontal_red_rule,
    render_section_container_box,
    strip_ansi,
    trigger_wave_selection_pulse,
    visual_cell_width,
)

try:
    import select as _select

    _HAS_SELECT = True
except ImportError:
    _HAS_SELECT = False

try:
    import msvcrt as _msvcrt  # type: ignore[import-not-found]

    _HAS_MSVCRT = True
except ImportError:
    _HAS_MSVCRT = False

try:
    import termios as _termios
    import tty as _tty

    _HAS_TERMIOS = True
except ImportError:
    _HAS_TERMIOS = False

ALT_SCREEN_ON = "\x1b[?1049h"
ALT_SCREEN_OFF = "\x1b[?1049l"
CURSOR_HIDE = "\x1b[?25l"
CURSOR_SHOW = "\x1b[?25h"
CURSOR_HOME = "\x1b[H"
CLEAR_SCREEN = "\x1b[2J"
CLEAR_TO_EOL = "\x1b[K"
SYNC_OUTPUT_ON = "\x1b[?2026h"
SYNC_OUTPUT_OFF = "\x1b[?2026l"
DIM_ON = "\x1b[2m"
REVERSE_ON = "\x1b[7m"
REVERSE_OFF = "\x1b[27m"

COLLAPSE_PREVIEW_BELOW = 76
DEFAULT_POLL_S = 0.08
"""Idle key poll: long enough to stay off the CPU while nothing is moving."""
ANIM_POLL_S = 0.012
"""Key-poll slice while the Wagara canvas is live, so frames land on the clock instead of after a full poll."""
ANIM_FRAME_S = 1.0 / 30.0
"""Wall-clock cadence of live canvas frames; the sweep runs real-time whether or not anyone is typing."""


class Key:
    """Normalized key identifiers."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    ENTER = "enter"
    ESCAPE = "escape"
    BACKSPACE = "backspace"
    DELETE = "delete"
    TAB = "tab"
    SHIFT_TAB = "shift-tab"
    HOME = "home"
    END = "end"
    PAGE_UP = "page-up"
    PAGE_DOWN = "page-down"
    SCROLL_UP = "scroll-up"
    SCROLL_DOWN = "scroll-down"
    MOUSE = "mouse"


_ESC_SEQS: dict[str, str] = {
    "[A": Key.UP,
    "[B": Key.DOWN,
    "[C": Key.RIGHT,
    "[D": Key.LEFT,
    "[H": Key.HOME,
    "[F": Key.END,
    "[Z": Key.SHIFT_TAB,
    "[1~": Key.HOME,
    "[3~": Key.DELETE,
    "[4~": Key.END,
    "[5~": Key.PAGE_UP,
    "[6~": Key.PAGE_DOWN,
    "OA": Key.UP,
    "OB": Key.DOWN,
    "OC": Key.RIGHT,
    "OD": Key.LEFT,
    "OH": Key.HOME,
    "OF": Key.END,
}

_WIN_SCANS: dict[str, str] = {
    "\x0f": Key.SHIFT_TAB,
    "H": Key.UP,
    "P": Key.DOWN,
    "K": Key.LEFT,
    "M": Key.RIGHT,
    "G": Key.HOME,
    "O": Key.END,
    "I": Key.PAGE_UP,
    "Q": Key.PAGE_DOWN,
    "S": Key.DELETE,
}


def _win_is_shift_held() -> bool:
    """Detect physical `VK_SHIFT` state on Windows when Console Host collapses `Shift+Tab` to `\\t`."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000)
    except Exception:
        return False


MOUSE_ON = "\x1b[?1000h\x1b[?1006h"
"""Normal tracking + SGR coordinates, so wheel events arrive as `\\x1b[<64;x;yM`."""
MOUSE_OFF = "\x1b[?1006l\x1b[?1000l"

_SGR_MOUSE = re.compile(r"\[<(\d+);(\d+);(\d+)[Mm]")
_WHEEL_KEYS = {64: Key.SCROLL_UP, 65: Key.SCROLL_DOWN, 66: "scroll-left", 67: "scroll-right"}


def _read_mouse_tail(fd: int, tail: str) -> str:
    """Finish an SGR mouse report, whose `M`/`m` terminator lands past the first read."""
    deadline = time.monotonic() + 0.02
    extra = ""
    while not (tail + extra).endswith(("M", "m")) and len(tail + extra) < 24:
        if time.monotonic() >= deadline:
            break
        ready, _, _ = _select.select([fd], [], [], 0.005)
        if not ready:
            break
        chunk = os.read(fd, 8).decode("utf-8", errors="replace")
        if not chunk:
            break
        extra += chunk
    return extra


def _mouse_key(tail: str) -> str | None:
    """Decode a mouse report into a wheel key, or `Key.MOUSE` for clicks and drags."""
    match = _SGR_MOUSE.match(tail)
    if match:
        return _WHEEL_KEYS.get(int(match.group(1)) & 0b11000111, Key.MOUSE)
    if tail.startswith("[M") and len(tail) >= 5:
        return _WHEEL_KEYS.get(ord(tail[2]) - 32, Key.MOUSE)
    return None


def parse_key_char(ch: str, escape_tail: str = "") -> str | None:
    """Translate raw char (+ optional escape sequence tail) into a normalized key token."""
    if ch == "\x1b":
        if escape_tail.startswith(("[<", "[M")):
            return _mouse_key(escape_tail)
        return Key.ESCAPE if not escape_tail else _ESC_SEQS.get(escape_tail)
    if ch in ("\r", "\n"):
        return Key.ENTER
    if ch in ("\x7f", "\x08"):
        return Key.BACKSPACE
    if ch == "\t":
        return Key.TAB
    if ch < " ":
        code = ord(ch)
        if 1 <= code <= 26:
            return f"ctrl-{chr(code + 96)}"
        return None
    return ch


def read_key(timeout: float = DEFAULT_POLL_S) -> str:
    """Read a single keypress with timeout (returns `""` on timeout for marquee/resize ticks)."""
    if _HAS_MSVCRT and os.name == "nt":
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if _msvcrt.kbhit():
                wch = _msvcrt.getwch()
                if wch in ("\x00", "\xe0"):
                    scan = _msvcrt.getwch()
                    return _WIN_SCANS.get(scan, "")
                if wch == "\x1b":
                    tail = ""
                    t_end = time.monotonic() + 0.015
                    while time.monotonic() < t_end:
                        if _msvcrt.kbhit():
                            c2 = _msvcrt.getwch()
                            tail += c2
                            if c2.isalpha() or c2 == "~":
                                break
                        else:
                            time.sleep(0.002)
                    return parse_key_char("\x1b", tail) or ""
                if wch == "\t" and _win_is_shift_held():
                    return Key.SHIFT_TAB
                return parse_key_char(wch) or ""
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return ""
            time.sleep(remaining if remaining < 0.01 else 0.01)

    if _HAS_SELECT:
        try:
            fd = sys.stdin.fileno()
            ready, _, _ = _select.select([fd], [], [], max(0.0, timeout))
            if not ready:
                return ""
            b = os.read(fd, 1)
            if not b:
                return ""
            ch = b.decode("utf-8", errors="replace")
            if ch == "\x1b":
                r2, _, _ = _select.select([fd], [], [], 0.02)
                tail = os.read(fd, 8).decode("utf-8", errors="replace") if r2 else ""
                if tail.startswith("[<"):
                    tail += _read_mouse_tail(fd, tail)
                return parse_key_char("\x1b", tail) or ""
            return parse_key_char(ch) or ""
        except Exception:
            return ""
    return ""


def get_terminal_size(fallback: tuple[int, int] = (120, 30)) -> tuple[int, int]:
    sz = shutil.get_terminal_size(fallback=fallback)
    return sz.columns, sz.lines


class KeyPoller:
    """Read one key: a host-supplied source verbatim, or the terminal with a caller-chosen timeout.

    `pydantic-ai-pax` hands us its own key source, which ignores timeouts, so we must never assume
    a `poll()` call blocked for the budget we asked for.
    """

    def __init__(self, source: Callable[[], str] | None = None) -> None:
        self._source = source

    @property
    def is_custom(self) -> bool:
        """True when the host owns the keyboard, so `poll()` may return instantly."""
        return self._source is not None

    def poll(self, timeout: float) -> str:
        if self._source is not None:
            return self._source()
        return read_key(timeout=max(0.0, timeout))


class LiveFramePacer:
    """Wall-clock cadence for live Wagara frames, so canvas speed never depends on key polling.

    A loop that blocks a whole poll window before painting advances at `poll + render`, which makes
    the canvas crawl the moment nobody is typing. Pacing frames on the clock keeps the sweep real-time.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._next_frame_ts = clock()

    def poll_timeout(self, *, animating: bool) -> float:
        """How long a key read may block: up to the next frame while live, else the idle poll."""
        if not animating:
            return DEFAULT_POLL_S
        remaining = self._next_frame_ts - self._clock()
        return max(ANIM_POLL_S, min(ANIM_FRAME_S, remaining))

    def frame_due(self) -> bool:
        """True when a live frame is due, scheduling the following one when it is."""
        now = self._clock()
        if now < self._next_frame_ts:
            return False
        self._next_frame_ts = now + ANIM_FRAME_S
        return True


def wait_for_key(
    poller: KeyPoller,
    *,
    clock: Callable[[], float],
    size: Callable[[], tuple[int, int]],
    footer: Callable[[], str],
    repaint: Callable[[], None],
    reset_frame: Callable[[], None],
    pacer: LiveFramePacer,
) -> str:
    """Block until a key arrives, repainting on resize, footer marquee ticks & live Wagara frames.

    Every widget loop shares this, so the canvas cadence is identical in menus, pagers and text input.
    """
    last_size = size()
    last_footer = footer()
    while True:
        animating = get_wave_animator().needs_live_repaint(clock())
        key = poller.poll(pacer.poll_timeout(animating=animating))
        if key:
            return key
        cur_size = size()
        if cur_size != last_size:
            reset_frame()
        cur_footer = footer()
        animating = get_wave_animator().needs_live_repaint(clock())
        if cur_size != last_size or cur_footer != last_footer or (animating and pacer.frame_due()):
            last_size = cur_size
            last_footer = cur_footer
            repaint()
        elif poller.is_custom:
            # A host key source returns at once; yield so an idle loop is not a busy spin.
            time.sleep(ANIM_POLL_S)


_ANSI_SPLIT_RE = re.compile(r"(\x1b\[[0-9;?]*[a-zA-Z])")


def truncate_ansi_cells(line: str, max_cells: int) -> str:
    """Clip an ANSI-styled string to at most `max_cells` visible terminal columns."""
    if max_cells <= 0:
        return ""
    if visual_cell_width(line) <= max_cells:
        return line

    parts = _ANSI_SPLIT_RE.split(line)
    out: list[str] = []
    used = 0
    done = False
    for part in parts:
        if not part:
            continue
        if _ANSI_SPLIT_RE.fullmatch(part):
            out.append(part)
            continue
        if done:
            continue
        rem = max_cells - used
        acc: list[str] = []
        acc_w = 0
        for ch in part:
            cw = char_cell_width(ch)
            if acc_w + cw > rem:
                done = True
                break
            acc.append(ch)
            acc_w += cw
        out.append("".join(acc))
        used += acc_w
        if used >= max_cells:
            done = True
    out.append(ANSI_RESET)
    return "".join(out)


def _style_header_title(title: str) -> str:
    """Ensure header title renders in active theme Cream when unstyled."""
    if "\x1b[" in title:
        return title
    return f"{ANSI_BOLD}{fg_hex(get_active_theme().cream)}{title}{ANSI_RESET}"


def slice_scrollable_right_pane(
    raw_right: list[str],
    *,
    viewport_rows: int,
    right_width: int,
    scroll_offset: int,
    top_pad: int,
    right_focused: bool,
) -> tuple[list[str], int, int]:
    """Viewport-slice `raw_right` independently of the left pane and attach a proportional scrollbar when overflowing.

    Returns `(sliced_lines_with_top_pad, clamped_scroll, max_scroll)`.
    """
    avail_vp = max(1, viewport_rows - top_pad)
    total = len(raw_right)
    if total <= avail_vp or right_width < 16:
        return [*([""] * top_pad), *raw_right[:avail_vp]], 0, 0

    thm = get_active_theme()
    max_scroll = max(0, total - avail_vp)
    clamped = max(0, min(scroll_offset, max_scroll))
    window = raw_right[clamped : clamped + avail_vp]

    # Reserve 2 rightmost columns for ` <scrollbar>` so card borders stay untouched
    content_w = max(8, right_width - 2)
    thumb_h = max(2, int(round((avail_vp / total) * avail_vp)))
    track_travel = max(1, avail_vp - thumb_h)
    thumb_top = int(round((clamped / max_scroll) * track_travel)) if max_scroll > 0 else 0

    thumb_col = fg_hex(thm.primary if right_focused else thm.focus)
    track_col = fg_hex(SLOT_DISABLED)

    out: list[str] = []
    if top_pad > 0:
        focus_tag = (
            f"{fg_hex(thm.primary)}{ANSI_BOLD}↕ RIGHT PANE SCROLL ({clamped + 1}–{clamped + len(window)}/{total}) · ↑/↓{ANSI_RESET}"
            if right_focused
            else f"{fg_hex(TEXT_SECONDARY)}↕ {clamped + 1}–{clamped + len(window)}/{total} (PgDn/PgUp · ←/→){ANSI_RESET}"
        )
        tag_w = visual_cell_width(focus_tag)
        tag_line = f"{' ' * max(0, right_width - tag_w)}{focus_tag}" if tag_w <= right_width else truncate_ansi_cells(focus_tag, right_width)
        out.append(tag_line)
        for _ in range(top_pad - 1):
            out.append("")

    for idx, rline in enumerate(window):
        clipped = truncate_ansi_cells(rline, content_w)
        pad = " " * max(0, content_w - visual_cell_width(clipped))
        in_thumb = thumb_top <= idx < thumb_top + thumb_h
        bar_glyph = f"{thumb_col}┃{ANSI_RESET}" if in_thumb else f"{track_col}┆{ANSI_RESET}"
        out.append(f"{clipped}{pad} {bar_glyph}")

    return out, clamped, max_scroll


def _resolve_dynamic_left_width(
    base_lw: int,
    usable_cols: int,
    gutter: int,
    natural_needed: int,
) -> int:
    """Dynamically expand left pane so Left Bentos never clip while preserving a healthy right pane."""
    min_right = 68 if usable_cols >= 175 else (60 if usable_cols >= 145 else (52 if usable_cols >= 120 else 42))
    max_lw = max(42, usable_cols - 2 * gutter - 1 - min_right)
    return max(42, min(max(base_lw, natural_needed), max_lw))


def join_two_columns(
    left: list[str],
    right: list[str],
    left_width: int,
    total_width: int,
    *,
    body_height: int | None = None,
    gutter: int | None = None,
) -> tuple[list[str], int]:
    """Join left pane and right preview pane with symmetric `gutter` margins around the LookStyle divider."""
    g = compute_pane_gutter(total_width) if gutter is None else max(1, gutter)
    divider_col = left_width + g
    divider = pane_divider(total_width, gutter=g)
    right_width = max(0, total_width - divider_col - 1 - g)
    total_rows = max(len(left), len(right), body_height or 0)
    merged: list[str] = []
    for i in range(total_rows):
        lline = truncate_ansi_cells(left[i], left_width) if i < len(left) else ""
        rline = truncate_ansi_cells(right[i], right_width) if i < len(right) else ""
        pad = " " * max(0, left_width - visual_cell_width(lline))
        merged.append(f"{lline}{pad}{divider}{rline}")
    return merged, divider_col


def compose_framed_screen(
    title: str,
    body_lines: Sequence[str],
    footer: str,
    *,
    usable_cols: int,
    rows_avail: int,
    divider_col: int | None = None,
    protected_rects: Sequence[tuple[int, int, int, int]] | None = None,
    now_ts: float | None = None,
    footer_lines: Sequence[str] = (),
) -> list[str]:
    """Assemble the framed screen using the active LookStyle, Theme, Wagara background & sticky version footer.

    `footer_lines` are extra rows drawn between the bottom rule and the sticky footer,
    top-first: the chat screen puts its spinner line there, so the conversation ends
    exactly where the footer begins.
    """
    thm = get_active_theme()
    look = get_active_look_style()
    header_row = truncate_ansi_cells(_style_header_title(title), usable_cols)
    footer_row = truncate_ansi_cells(compose_sticky_footer_row(footer, usable_cols), usable_cols)
    extra_footer = [truncate_ansi_cells(line, usable_cols) for line in footer_lines]

    if rows_avail < 5:
        raw = [header_row, *list(body_lines), *extra_footer, footer_row]
        return [truncate_ansi_cells(ln, usable_cols) for ln in raw[: max(1, rows_avail)]]

    body_height = max(0, rows_avail - 4 - len(extra_footer))
    padded_body = list(body_lines[:body_height])
    if len(padded_body) < body_height:
        if divider_col is not None and 0 <= divider_col < usable_cols:
            empty_div = f"{' ' * divider_col}{fg_hex(thm.primary)}{look.rule_divider}{ANSI_RESET}"
            padded_body.extend([empty_div] * (body_height - len(padded_body)))
        else:
            padded_body.extend([""] * (body_height - len(padded_body)))

    textured_body = apply_canvas_circle_pattern(
        padded_body,
        usable_cols,
        divider_col=divider_col,
        protected_rects=protected_rects,
        now_ts=now_ts,
    )

    top_rule = render_horizontal_red_rule(usable_cols, junction_col=divider_col, is_bottom=False)
    bot_rule = render_horizontal_red_rule(usable_cols, junction_col=divider_col, is_bottom=True)

    frame = [header_row, top_rule, *textured_body, bot_rule, *extra_footer, footer_row]
    return [truncate_ansi_cells(ln, usable_cols) for ln in frame]


def write_pinned_frame(output: IO[str], frame: list[str], *, sync: bool | None = None) -> None:
    """Paint `frame` without a trailing newline on the bottom row so Row 1 never scrolls off."""
    use_sync = get_active_capabilities().sync_output if sync is None else sync
    joined = "\r\n".join(f"{line}{CLEAR_TO_EOL}" for line in frame)
    core = f"{CURSOR_HOME}{joined}\x1b[J"
    payload = f"{SYNC_OUTPUT_ON}{core}{SYNC_OUTPUT_OFF}" if use_sync else core
    with contextlib.suppress(Exception):
        output.write(payload)
        output.flush()


class FrameDiffer:
    """Row-level frame diff renderer emitting only dirty rows inside DEC `?2026` synchronized output."""

    def __init__(self) -> None:
        self._last_frame: list[str] | None = None

    def reset(self) -> None:
        self._last_frame = None

    def write_frame(self, output: IO[str], frame: list[str], *, sync: bool | None = None) -> int:
        """Emit only rows that changed since the previous frame; returns count of rows written."""
        use_sync = get_active_capabilities().sync_output if sync is None else sync
        prev = self._last_frame
        if prev is None or len(prev) != len(frame):
            write_pinned_frame(output, frame, sync=use_sync)
            self._last_frame = list(frame)
            return len(frame)

        dirty_indices = [idx for idx, line in enumerate(frame) if line != prev[idx]]
        if not dirty_indices:
            return 0
        if len(dirty_indices) == len(frame):
            write_pinned_frame(output, frame, sync=use_sync)
            self._last_frame = list(frame)
            return len(frame)

        chunks = [f"\x1b[{idx + 1};1H{frame[idx]}{CLEAR_TO_EOL}" for idx in dirty_indices]
        core = "".join(chunks)
        payload = f"{SYNC_OUTPUT_ON}{core}{SYNC_OUTPUT_OFF}" if use_sync else core
        with contextlib.suppress(Exception):
            output.write(payload)
            output.flush()
        self._last_frame = list(frame)
        return len(dirty_indices)


_session_lock = threading.Lock()
_session_depth = 0
_saved_termios: Any = None
_saved_win_modes: tuple[tuple[int, int], tuple[int, int]] | None = None
_active_session_stream: IO[str] | None = None
_atexit_registered = False


def _emergency_restore_terminal() -> None:
    """Idempotent `atexit` / signal safety net so crashed sessions never leave a broken terminal."""
    global _session_depth, _saved_termios, _saved_win_modes, _active_session_stream
    if _session_depth <= 0 and _saved_termios is None and _saved_win_modes is None:
        return
    _restore_win_vt_modes(_saved_win_modes)
    _saved_win_modes = None
    if _HAS_TERMIOS and _saved_termios is not None:
        with contextlib.suppress(Exception):
            _termios.tcsetattr(sys.stdin.fileno(), _termios.TCSADRAIN, _saved_termios)
        _saved_termios = None
    stream = _active_session_stream or sys.stdout
    with contextlib.suppress(Exception):
        stream.write(SYNC_OUTPUT_OFF + CURSOR_SHOW + ALT_SCREEN_OFF)
        stream.flush()
    _active_session_stream = None
    _session_depth = 0


def _enable_win_vt_modes() -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Enable `ENABLE_VIRTUAL_TERMINAL_INPUT` (`\\x1b[Z` on Shift+Tab) & VT output on Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        h_in = k32.GetStdHandle(-10)
        h_out = k32.GetStdHandle(-11)
        in_mode = ctypes.c_uint32()
        out_mode = ctypes.c_uint32()
        if not k32.GetConsoleMode(h_in, ctypes.byref(in_mode)):
            return None
        if not k32.GetConsoleMode(h_out, ctypes.byref(out_mode)):
            return None
        saved = ((h_in, int(in_mode.value)), (h_out, int(out_mode.value)))
        # ENABLE_VIRTUAL_TERMINAL_INPUT = 0x0200; clear ENABLE_LINE_INPUT (0x0002) & ENABLE_ECHO_INPUT (0x0004)
        new_in = (int(in_mode.value) | 0x0200) & ~(0x0002 | 0x0004)
        # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        new_out = int(out_mode.value) | 0x0004
        k32.SetConsoleMode(h_in, new_in)
        k32.SetConsoleMode(h_out, new_out)
        return saved
    except Exception:
        return None


def _restore_win_vt_modes(saved: tuple[tuple[int, int], tuple[int, int]] | None) -> None:
    if saved is None or os.name != "nt":
        return
    with contextlib.suppress(Exception):
        import ctypes

        k32 = ctypes.windll.kernel32
        (h_in, in_val), (h_out, out_val) = saved
        k32.SetConsoleMode(h_in, in_val)
        k32.SetConsoleMode(h_out, out_val)


@contextlib.contextmanager
def bento_terminal_session(output: IO[str] | None = None, *, mouse: bool = False) -> Iterator[None]:
    """Reentrant alternate-screen + raw-mode session with crash-safe `atexit` & signal restoration.

    `mouse=True` also turns on SGR mouse tracking, so `read_key` reports wheel events as
    `scroll-up` / `scroll-down`; tracking is turned off again on exit.
    """
    global _session_depth, _saved_termios, _saved_win_modes, _active_session_stream, _atexit_registered
    stream = output if output is not None else sys.stdout
    prev_sigterm: Any = None
    installed_sigterm = False
    with _session_lock:
        if not _atexit_registered:
            atexit.register(_emergency_restore_terminal)
            _atexit_registered = True
        _session_depth += 1
        if _session_depth == 1:
            _active_session_stream = stream
            _saved_win_modes = _enable_win_vt_modes()
            if _HAS_TERMIOS:
                with contextlib.suppress(Exception):
                    fd = sys.stdin.fileno()
                    _saved_termios = _termios.tcgetattr(fd)
                    _tty.setraw(fd)
            if threading.current_thread() is threading.main_thread():
                with contextlib.suppress(Exception):
                    prev_sigterm = signal.getsignal(signal.SIGTERM)

                    def _on_sigterm(signum: int, frame_obj: Any) -> None:
                        _emergency_restore_terminal()
                        if callable(prev_sigterm):
                            prev_sigterm(signum, frame_obj)
                        else:
                            raise SystemExit(128 + signum)

                    signal.signal(signal.SIGTERM, _on_sigterm)
                    installed_sigterm = True
            with contextlib.suppress(Exception):
                stream.write(ALT_SCREEN_ON + CLEAR_SCREEN + CURSOR_HOME + CURSOR_HIDE + (MOUSE_ON if mouse else ""))
                stream.flush()
    try:
        yield
    finally:
        with _session_lock:
            _session_depth = max(0, _session_depth - 1)
            if _session_depth == 0:
                if installed_sigterm and threading.current_thread() is threading.main_thread():
                    with contextlib.suppress(Exception):
                        signal.signal(signal.SIGTERM, prev_sigterm)
                _restore_win_vt_modes(_saved_win_modes)
                _saved_win_modes = None
                if _HAS_TERMIOS and _saved_termios is not None:
                    with contextlib.suppress(Exception):
                        _termios.tcsetattr(sys.stdin.fileno(), _termios.TCSADRAIN, _saved_termios)
                    _saved_termios = None
                with contextlib.suppress(Exception):
                    stream.write(SYNC_OUTPUT_OFF + CURSOR_SHOW + (MOUSE_OFF if mouse else "") + ALT_SCREEN_OFF)
                    stream.flush()
                _active_session_stream = None


@dataclass
class BentoMenuItem:
    """One selectable row in `BentoMenu` or `BentoSectionMenu`."""

    label: str
    value: Any = None
    description: str = ""
    disabled: bool = False

    def __post_init__(self) -> None:
        if self.value is None:
            self.value = self.label


@dataclass
class BentoSection:
    """A titled group container in `BentoSectionMenu` (e.g. `薬莢 BENTO CARTRIDGES`)."""

    kanji: str
    heading: str
    items: list[BentoMenuItem] = field(default_factory=list)


@dataclass
class BentoMenuResult:
    """Outcome of `BentoMenu.run()` or `BentoSectionMenu.run()`."""

    cancelled: bool = False
    item: BentoMenuItem | None = None
    section_index: int = 0
    cursor_index: int = 0


@dataclass
class BentoPagerResult:
    """Outcome of `BentoPager.run()`."""

    key: str | None = None
    cancelled: bool = False


@dataclass
class BentoTextInputResult:
    """Outcome of `BentoTextInput.run()`."""

    value: str | None = None
    cancelled: bool = False
    key: str | None = None


def _allocate_section_layout(item_counts: list[int], body_budget: int) -> tuple[int, int, list[int]]:
    """Compute `(top_pad, inter_box_gap, caps)` so stacked Bentos breathe cleanly when space permits."""
    n = len(item_counts)
    if n == 0:
        return 0, 0, []
    full_boxes_height = sum(max(1, c) for c in item_counts) + 2 * n
    top_pad = 1 if body_budget >= full_boxes_height + 1 else 0
    inter_gap = 1 if (n > 1 and body_budget >= full_boxes_height + top_pad + (n - 1)) else 0

    avail_for_items = max(n, body_budget - top_pad - inter_gap * max(0, n - 1) - 2 * n)
    caps = [max(1, c) for c in item_counts]
    while sum(caps) > avail_for_items:
        tallest_idx = max(range(n), key=lambda i: caps[i])
        if caps[tallest_idx] <= 1:
            break
        caps[tallest_idx] -= 1
    return top_pad, inter_gap, caps


class BentoSectionMenu:
    """Multi-container left-pane menu with `Tab` navigation & independent Right-Pane Scrolling."""

    def __init__(
        self,
        title: str,
        sections: Sequence[BentoSection],
        *,
        footer_fn: Callable[[BentoMenuItem | None, int, float], str],
        list_width: int = 68,
        initial_section: int = 0,
        initial_cursors: Sequence[int] | None = None,
        preview: Callable[[BentoMenuItem, int], str] | None = None,
        key_handlers: dict[str, Callable[[BentoSectionMenu, BentoMenuItem], BentoMenuResult | None]] | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._sections = [s for s in sections if s.items]
        self._footer_fn = footer_fn
        self._list_width = list_width
        self._preview = preview
        self._key_handlers = dict(key_handlers or {})
        self._output = output if output is not None else sys.stdout
        self._poller = KeyPoller(key_source)
        self._size = size or get_terminal_size
        self._clock = clock
        self._pacer = LiveFramePacer(clock)

        num_sec = max(1, len(self._sections))
        self._sec_idx = max(0, min(initial_section, num_sec - 1))
        self._cursors: list[int] = []
        for i, sec in enumerate(self._sections):
            init_c = initial_cursors[i] if initial_cursors and i < len(initial_cursors) else 0
            self._cursors.append(max(0, min(init_c, max(0, len(sec.items) - 1))))

        self._right_scroll = 0
        self._max_right_scroll = 0
        self._right_pane_focused = False

        self._marquee_epoch = self._clock()
        self._footer_hint = self._compute_footer()
        self._differ = FrameDiffer()

    @property
    def section_index(self) -> int:
        return self._sec_idx

    @property
    def cursors(self) -> list[int]:
        return list(self._cursors)

    @property
    def right_scroll(self) -> int:
        return self._right_scroll

    @property
    def max_right_scroll(self) -> int:
        return self._max_right_scroll

    @property
    def right_pane_focused(self) -> bool:
        return self._right_pane_focused

    def scroll_right_pane(self, delta: int) -> None:
        """Scroll ONLY the right preview pane by `delta` lines (left pane stays completely fixed)."""
        self._right_scroll = max(0, min(self._max_right_scroll, self._right_scroll + delta))

    @property
    def highlighted(self) -> BentoMenuItem | None:
        if not self._sections:
            return None
        sec = self._sections[self._sec_idx]
        if not sec.items:
            return None
        return sec.items[self._cursors[self._sec_idx]]

    def _compute_footer(self) -> str:
        elapsed = max(0.0, self._clock() - self._marquee_epoch)
        txt = self._footer_fn(self.highlighted, self._sec_idx, elapsed)
        self._footer_hint = txt
        return txt

    def _switch_section(self, delta: int) -> None:
        """Move forward (`Tab`, `delta=+1`) or backward (`Shift+Tab`, `delta=-1`) across Bentos in order."""
        n_sec = len(self._sections)
        if n_sec == 0:
            return
        self._right_pane_focused = False
        if n_sec > 1:
            self._sec_idx = (self._sec_idx + delta) % n_sec
            self._right_scroll = 0
        self._marquee_epoch = self._clock()

    def _move_in_section(self, delta: int) -> None:
        if not self._sections:
            return
        sec = self._sections[self._sec_idx]
        if not sec.items:
            return
        n = len(sec.items)
        pos = self._cursors[self._sec_idx]
        for _ in range(n):
            pos = (pos + delta) % n
            if not sec.items[pos].disabled:
                if pos != self._cursors[self._sec_idx]:
                    self._cursors[self._sec_idx] = pos
                    self._right_scroll = 0
                    self._marquee_epoch = self._clock()
                return

    def _render_item_inside_box(self, item: BentoMenuItem, *, active: bool) -> str:
        """Render item inside container using active LookStyle pointer (`> `, `▸ `, `◆ `, `› `)."""
        thm = get_active_theme()
        look = get_active_look_style()
        if item.disabled:
            return f"{DIM_ON}  {item.label}{ANSI_RESET}"
        pointer = f"{fg_hex(thm.focus)}{ANSI_BOLD}{look.pointer}" if active else "  "
        desc = f"  {fg_hex(STATUS_GREY)}{item.description}{ANSI_RESET}" if item.description else ""
        if active:
            return f"{pointer}{ANSI_BOLD}{item.label}{ANSI_RESET}{desc}"
        return f"{pointer}{item.label}{desc}"

    def _frame(self) -> list[str]:
        cols, rows_avail = self._size()
        usable_cols = max(20, cols - 1)
        footer = self._compute_footer()

        body_budget = max(6, rows_avail - 4)
        show_preview = self._preview is not None and usable_cols >= COLLAPSE_PREVIEW_BELOW
        gutter = compute_pane_gutter(usable_cols) if usable_cols >= 80 else 0
        box_left_margin = gutter

        if show_preview:
            req_heading = max(
                (box_left_margin + 8 + visual_cell_width(s.kanji) + visual_cell_width(s.heading) for s in self._sections),
                default=self._list_width,
            )
            req_items = max(
                (
                    box_left_margin
                    + 6
                    + visual_cell_width(it.label)
                    + (2 + min(26, visual_cell_width(it.description)) if it.description else 0)
                    for s in self._sections
                    for it in s.items
                ),
                default=self._list_width,
            )
            lw = _resolve_dynamic_left_width(self._list_width, usable_cols, gutter, max(req_heading, req_items))
        else:
            lw = usable_cols

        top_pad, inter_gap, caps = _allocate_section_layout(
            [len(s.items) for s in self._sections],
            body_budget,
        )
        left_lines: list[str] = [""] * top_pad
        for s_idx, sec in enumerate(self._sections):
            if s_idx > 0 and inter_gap > 0:
                left_lines.extend([""] * inter_gap)
            is_sec_selected = (not self._right_pane_focused) and (s_idx == self._sec_idx)
            is_item_active = s_idx == self._sec_idx
            cur = self._cursors[s_idx]
            cap = caps[s_idx]
            if len(sec.items) <= cap:
                win_start = 0
            else:
                win_start = max(0, min(cur - cap // 2, len(sec.items) - cap))
            visible_items = list(enumerate(sec.items))[win_start : win_start + cap]
            rendered_rows = [
                self._render_item_inside_box(it, active=(is_item_active and r_idx == cur))
                for r_idx, it in visible_items
            ]
            box_lines = render_section_container_box(
                sec.kanji,
                sec.heading,
                rendered_rows,
                outer_width=lw,
                selected=is_sec_selected,
                truncate_fn=truncate_ansi_cells,
                left_margin=box_left_margin,
            )
            left_lines.extend(box_lines)

        divider_col: int | None = None
        if show_preview and self.highlighted is not None and self._preview is not None:
            right_width = max(0, usable_cols - lw - 1 - 2 * gutter)
            try:
                raw_right = self._preview(self.highlighted, self._sec_idx).splitlines()
            except Exception:
                raw_right = []
            right_lines, self._right_scroll, self._max_right_scroll = slice_scrollable_right_pane(
                raw_right,
                viewport_rows=body_budget,
                right_width=right_width,
                scroll_offset=self._right_scroll,
                top_pad=top_pad,
                right_focused=self._right_pane_focused,
            )
            if self._max_right_scroll == 0 and self._right_pane_focused:
                self._right_pane_focused = False
            body, divider_col = join_two_columns(
                left_lines,
                right_lines,
                lw,
                usable_cols,
                body_height=body_budget,
                gutter=gutter,
            )
        else:
            self._max_right_scroll = 0
            self._right_pane_focused = False
            body = left_lines

        return compose_framed_screen(
            self._title,
            body,
            footer,
            usable_cols=usable_cols,
            rows_avail=rows_avail,
            divider_col=divider_col,
            now_ts=self._clock(),
        )

    def _paint(self) -> None:
        self._differ.write_frame(self._output, self._frame())

    def _wait_key(self) -> str:
        return wait_for_key(
            self._poller,
            clock=self._clock,
            size=self._size,
            footer=self._compute_footer,
            repaint=self._paint,
            reset_frame=self._differ.reset,
            pacer=self._pacer,
        )

    def run(self) -> BentoMenuResult:
        self._differ.reset()
        while True:
            self._paint()
            key = self._wait_key()
            if key == Key.TAB:
                self._switch_section(1)
                continue
            if key == Key.SHIFT_TAB:
                self._switch_section(-1)
                continue

            # Dedicated Right-Pane Scroll keys (scroll ONLY the right pane from anywhere!)
            if key == Key.PAGE_DOWN:
                self.scroll_right_pane(6)
                continue
            if key == Key.PAGE_UP:
                self.scroll_right_pane(-6)
                continue
            if key in (Key.RIGHT, "J"):
                self.scroll_right_pane(3)
                continue
            if key in (Key.LEFT, "K"):
                self.scroll_right_pane(-3)
                continue

            if self._right_pane_focused:
                if key == Key.DOWN:
                    self.scroll_right_pane(1)
                    continue
                if key == Key.UP:
                    self.scroll_right_pane(-1)
                    continue
                if key == Key.HOME:
                    self._right_scroll = 0
                    continue
                if key == Key.END:
                    self._right_scroll = self._max_right_scroll
                    continue

            handler = self._key_handlers.get(key)
            if handler is not None and self.highlighted is not None:
                if key in (" ", "e", "a"):
                    trigger_wave_selection_pulse(self._clock())
                res = handler(self, self.highlighted)
                if res is not None:
                    res.section_index = self._sec_idx
                    res.cursor_index = self._cursors[self._sec_idx]
                    return res
                continue
            if key in (Key.ESCAPE, "ctrl-c"):
                self._right_pane_focused = False
                return BentoMenuResult(
                    cancelled=True,
                    section_index=self._sec_idx,
                    cursor_index=self._cursors[self._sec_idx] if self._cursors else 0,
                )
            if key == Key.ENTER:
                trigger_wave_selection_pulse(self._clock())
                return BentoMenuResult(
                    item=self.highlighted,
                    section_index=self._sec_idx,
                    cursor_index=self._cursors[self._sec_idx] if self._cursors else 0,
                )
            if key == Key.UP:
                self._move_in_section(-1)
            elif key == Key.DOWN:
                self._move_in_section(1)


class BentoMenu:
    """Single-box split-pane Menu with independent Right-Pane Scrolling."""

    def __init__(
        self,
        title: str,
        items: Sequence[BentoMenuItem],
        *,
        footer_fn: Callable[[BentoMenuItem | None, float], str],
        list_width: int = 64,
        initial_index: int = 0,
        box_kanji: str = "項目",
        box_heading: str = "OPTIONS",
        preview: Callable[[BentoMenuItem], str] | None = None,
        key_handlers: dict[str, Callable[[BentoMenu, BentoMenuItem], BentoMenuResult | None]] | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._items = list(items)
        self._footer_fn = footer_fn
        self._list_width = list_width
        self._box_kanji = box_kanji
        self._box_heading = box_heading
        self._preview = preview
        self._key_handlers = dict(key_handlers or {})
        self._output = output if output is not None else sys.stdout
        self._poller = KeyPoller(key_source)
        self._size = size or get_terminal_size
        self._clock = clock
        self._pacer = LiveFramePacer(clock)
        self._cursor = max(0, min(initial_index, max(len(self._items) - 1, 0)))
        self._right_scroll = 0
        self._max_right_scroll = 0
        self._right_pane_focused = False
        self._marquee_epoch = self._clock()
        self._footer_hint = self._compute_footer()
        self._differ = FrameDiffer()

    @property
    def highlighted(self) -> BentoMenuItem | None:
        return self._items[self._cursor] if self._items else None

    @property
    def right_scroll(self) -> int:
        return self._right_scroll

    @property
    def max_right_scroll(self) -> int:
        return self._max_right_scroll

    @property
    def right_pane_focused(self) -> bool:
        return self._right_pane_focused

    def scroll_right_pane(self, delta: int) -> None:
        self._right_scroll = max(0, min(self._max_right_scroll, self._right_scroll + delta))

    def _compute_footer(self) -> str:
        elapsed = max(0.0, self._clock() - self._marquee_epoch)
        txt = self._footer_fn(self.highlighted, elapsed)
        self._footer_hint = txt
        return txt

    def _move(self, delta: int) -> None:
        if not self._items:
            return
        n = len(self._items)
        pos = self._cursor
        for _ in range(n):
            pos = (pos + delta) % n
            if not self._items[pos].disabled:
                if pos != self._cursor:
                    self._cursor = pos
                    self._right_scroll = 0
                    self._marquee_epoch = self._clock()
                return

    def _render_row(self, idx: int, item: BentoMenuItem) -> str:
        thm = get_active_theme()
        look = get_active_look_style()
        if item.disabled:
            return f"{DIM_ON}  {item.label}{ANSI_RESET}"
        selected = idx == self._cursor
        pointer = f"{fg_hex(thm.focus)}{ANSI_BOLD}{look.pointer}" if selected else "  "
        desc = f"  {fg_hex(STATUS_GREY)}{item.description}{ANSI_RESET}" if item.description else ""
        if selected:
            return f"{pointer}{ANSI_BOLD}{item.label}{ANSI_RESET}{desc}"
        return f"{pointer}{item.label}{desc}"

    def _frame(self) -> list[str]:
        cols, rows_avail = self._size()
        usable_cols = max(20, cols - 1)
        footer = self._compute_footer()

        body_budget = max(4, rows_avail - 4)
        top_pad = 1 if body_budget >= 8 else 0
        max_box_items = max(1, body_budget - top_pad - 2)
        page_start = max(0, min(self._cursor - max_box_items // 2, max(0, len(self._items) - max_box_items)))
        visible_slice = list(enumerate(self._items))[page_start : page_start + max_box_items]

        show_preview = self._preview is not None and usable_cols >= COLLAPSE_PREVIEW_BELOW
        gutter = compute_pane_gutter(usable_cols) if usable_cols >= 80 else 0
        box_left_margin = gutter
        if show_preview:
            req_heading = box_left_margin + 8 + visual_cell_width(self._box_kanji) + visual_cell_width(self._box_heading)
            req_items = max(
                (
                    box_left_margin
                    + 6
                    + visual_cell_width(it.label)
                    + (2 + min(26, visual_cell_width(it.description)) if it.description else 0)
                    for it in self._items
                ),
                default=self._list_width,
            )
            lw = _resolve_dynamic_left_width(self._list_width, usable_cols, gutter, max(req_heading, req_items))
        else:
            lw = usable_cols
        rendered_rows = [self._render_row(idx, it) for idx, it in visible_slice]
        if not rendered_rows:
            rendered_rows = [f"  {fg_hex(STATUS_GREY)}(empty){ANSI_RESET}"]

        box_lines = render_section_container_box(
            self._box_kanji,
            self._box_heading,
            rendered_rows,
            outer_width=lw,
            selected=not self._right_pane_focused,
            truncate_fn=truncate_ansi_cells,
            left_margin=box_left_margin,
        )
        left_lines = [*([""] * top_pad), *box_lines]

        divider_col: int | None = None
        if show_preview and self.highlighted is not None and self._preview is not None:
            right_width = max(0, usable_cols - lw - 1 - 2 * gutter)
            try:
                raw_right = self._preview(self.highlighted).splitlines()
            except Exception:
                raw_right = []
            right_lines, self._right_scroll, self._max_right_scroll = slice_scrollable_right_pane(
                raw_right,
                viewport_rows=body_budget,
                right_width=right_width,
                scroll_offset=self._right_scroll,
                top_pad=top_pad,
                right_focused=self._right_pane_focused,
            )
            if self._max_right_scroll == 0 and self._right_pane_focused:
                self._right_pane_focused = False
            body, divider_col = join_two_columns(
                left_lines,
                right_lines,
                lw,
                usable_cols,
                body_height=body_budget,
                gutter=gutter,
            )
        else:
            self._max_right_scroll = 0
            self._right_pane_focused = False
            body = left_lines

        return compose_framed_screen(
            self._title,
            body,
            footer,
            usable_cols=usable_cols,
            rows_avail=rows_avail,
            divider_col=divider_col,
            now_ts=self._clock(),
        )

    def _paint(self) -> None:
        self._differ.write_frame(self._output, self._frame())

    def _wait_key(self) -> str:
        return wait_for_key(
            self._poller,
            clock=self._clock,
            size=self._size,
            footer=self._compute_footer,
            repaint=self._paint,
            reset_frame=self._differ.reset,
            pacer=self._pacer,
        )

    def run(self) -> BentoMenuResult:
        self._differ.reset()
        if self._items and self._items[self._cursor].disabled:
            self._move(1)
        while True:
            self._paint()
            key = self._wait_key()
            if key in (Key.TAB, Key.SHIFT_TAB) and self._max_right_scroll > 0:
                self._right_pane_focused = not self._right_pane_focused
                continue
            if key == Key.PAGE_DOWN:
                self.scroll_right_pane(6)
                continue
            if key == Key.PAGE_UP:
                self.scroll_right_pane(-6)
                continue
            if key in (Key.RIGHT, "J"):
                self.scroll_right_pane(3)
                continue
            if key in (Key.LEFT, "K"):
                self.scroll_right_pane(-3)
                continue

            if self._right_pane_focused:
                if key == Key.DOWN:
                    self.scroll_right_pane(1)
                    continue
                if key == Key.UP:
                    self.scroll_right_pane(-1)
                    continue

            handler = self._key_handlers.get(key)
            if handler is not None and self.highlighted is not None:
                if key in (" ", "s"):
                    trigger_wave_selection_pulse(self._clock())
                res = handler(self, self.highlighted)
                if res is not None:
                    res.cursor_index = self._cursor
                    return res
                continue
            if key in (Key.ESCAPE, "ctrl-c"):
                self._right_pane_focused = False
                return BentoMenuResult(cancelled=True, cursor_index=self._cursor)
            if key == Key.ENTER:
                trigger_wave_selection_pulse(self._clock())
                return BentoMenuResult(item=self.highlighted, cursor_index=self._cursor)
            if key == Key.UP:
                self._move(-1)
            elif key == Key.DOWN:
                self._move(1)


class BentoPager:
    """Self-contained scrollable Pager supporting live `j` Formatted <-> Raw JSON toggle."""

    def __init__(
        self,
        title: str,
        lines: Sequence[str],
        *,
        footer_fn: Callable[[float, bool], str],
        json_lines: Sequence[str] | None = None,
        start_in_json: bool = False,
        key_handlers: dict[str, Callable[[BentoPager], BentoPagerResult | None]] | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._formatted_lines = list(lines) or ["(empty)"]
        self._json_lines = list(json_lines) if json_lines is not None else None
        self._in_json = bool(start_in_json and self._json_lines is not None)
        self._footer_fn = footer_fn
        self._key_handlers = dict(key_handlers or {})
        self._output = output if output is not None else sys.stdout
        self._poller = KeyPoller(key_source)
        self._size = size or get_terminal_size
        self._clock = clock
        self._pacer = LiveFramePacer(clock)
        self._epoch = self._clock()
        self._top = 0
        self._differ = FrameDiffer()

    @property
    def in_json_mode(self) -> bool:
        return self._in_json

    def _active_lines(self) -> list[str]:
        if self._in_json and self._json_lines is not None:
            return self._json_lines
        return self._formatted_lines

    def toggle_json_mode(self) -> None:
        if self._json_lines is not None:
            self._in_json = not self._in_json
            self._top = 0

    def _viewport(self) -> int:
        body_budget = max(1, self._size()[1] - 4)
        return max(1, body_budget - (1 if body_budget >= 6 else 0))

    def _max_top(self) -> int:
        return max(0, len(self._active_lines()) - self._viewport())

    def scroll(self, delta: int) -> None:
        self._top = max(0, min(self._max_top(), self._top + delta))

    def _footer(self) -> str:
        return self._footer_fn(max(0.0, self._clock() - self._epoch), self._in_json)

    def _frame(self) -> list[str]:
        cols, height = self._size()
        usable_cols = max(10, cols - 1)
        body_budget = max(1, height - 4)
        top_pad = 1 if body_budget >= 6 else 0
        vp = self._viewport()
        indent = "  " if usable_cols >= 80 else ""
        active = self._active_lines()
        sliced = [f"{indent}{ln}" if ln else "" for ln in active[self._top : self._top + vp]]
        body = [*([""] * top_pad), *sliced]
        return compose_framed_screen(
            self._title,
            body,
            self._footer(),
            usable_cols=usable_cols,
            rows_avail=height,
            divider_col=None,
            now_ts=self._clock(),
        )

    def _paint(self) -> None:
        self._differ.write_frame(self._output, self._frame())

    def _wait_key(self) -> str:
        return wait_for_key(
            self._poller,
            clock=self._clock,
            size=self._size,
            footer=self._footer,
            repaint=self._paint,
            reset_frame=self._differ.reset,
            pacer=self._pacer,
        )

    def run(self) -> BentoPagerResult:
        self._differ.reset()
        while True:
            self._paint()
            key = self._wait_key()
            if key == "j" and self._json_lines is not None:
                self.toggle_json_mode()
                continue
            handler = self._key_handlers.get(key)
            if handler is not None:
                res = handler(self)
                if res is not None:
                    return res
                continue
            if key in ("q", Key.ENTER):
                return BentoPagerResult(key=key)
            if key in (Key.ESCAPE, "ctrl-c"):
                return BentoPagerResult(key=key, cancelled=True)
            if key in (Key.UP, "k"):
                self.scroll(-1)
            elif key in (Key.DOWN, "j"):
                self.scroll(1)
            elif key in (Key.PAGE_DOWN, " ", "f"):
                self.scroll(self._viewport())
            elif key in (Key.PAGE_UP, "b"):
                self.scroll(-self._viewport())
            elif key in (Key.HOME, "g"):
                self._top = 0
            elif key in (Key.END, "G"):
                self._top = self._max_top()


class BentoTextInput:
    """Self-contained single-line TextInput with active theme structural rules & Wagara canvas."""

    def __init__(
        self,
        title: str,
        *,
        footer_fn: Callable[[float], str],
        prompt: str = "> ",
        initial: str = "",
        placeholder: str = "",
        key_handlers: dict[str, Callable[[BentoTextInput], BentoTextInputResult | None]] | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._footer_fn = footer_fn
        self._prompt = prompt
        self._placeholder = placeholder
        self._key_handlers = dict(key_handlers or {})
        self._output = output if output is not None else sys.stdout
        self._poller = KeyPoller(key_source)
        self._size = size or get_terminal_size
        self._clock = clock
        self._pacer = LiveFramePacer(clock)
        self._epoch = self._clock()
        self._chars: list[str] = list(initial)
        self._cursor = len(self._chars)
        self._differ = FrameDiffer()

    def _footer(self) -> str:
        return self._footer_fn(max(0.0, self._clock() - self._epoch))

    def _render_input_box(self, width: int) -> list[str]:
        thm = get_active_theme()
        box_w = min(max(36, width - 4), 88)
        margin = LEFT_BENTO_MARGIN if width >= 80 else 0
        prompt_styled = f"{fg_hex(thm.focus)}{ANSI_BOLD}{self._prompt}{ANSI_RESET}"
        avail = max(8, box_w - margin - visual_cell_width(self._prompt) - 6)
        if not self._chars and self._placeholder:
            ghost = strip_ansi(self._placeholder)[: avail - 1]
            row = f"  {prompt_styled}{REVERSE_ON} {REVERSE_OFF}{fg_hex(STATUS_GREY)}{ghost}{ANSI_RESET}"
        else:
            before = "".join(self._chars[: self._cursor])
            cur_ch = self._chars[self._cursor] if self._cursor < len(self._chars) else " "
            after = "".join(self._chars[self._cursor + 1 :]) if self._cursor < len(self._chars) else ""
            row = (
                f"  {prompt_styled}{fg_hex(thm.cream)}{before}"
                f"{REVERSE_ON}{cur_ch}{REVERSE_OFF}{after}{ANSI_RESET}"
            )
        return render_section_container_box(
            "入力",
            "INPUT",
            [row],
            outer_width=box_w,
            selected=True,
            truncate_fn=truncate_ansi_cells,
            left_margin=margin,
        )

    def _frame(self) -> list[str]:
        cols, height = self._size()
        usable_cols = max(10, cols - 1)
        body = ["", *self._render_input_box(usable_cols)]
        return compose_framed_screen(
            self._title,
            body,
            self._footer(),
            usable_cols=usable_cols,
            rows_avail=height,
            divider_col=None,
            now_ts=self._clock(),
        )

    def _paint(self) -> None:
        self._differ.write_frame(self._output, self._frame())

    def _wait_key(self) -> str:
        return wait_for_key(
            self._poller,
            clock=self._clock,
            size=self._size,
            footer=self._footer,
            repaint=self._paint,
            reset_frame=self._differ.reset,
            pacer=self._pacer,
        )

    def run(self) -> BentoTextInputResult:
        self._differ.reset()
        while True:
            self._paint()
            key = self._wait_key()
            handler = self._key_handlers.get(key)
            if handler is not None:
                res = handler(self)
                if res is not None:
                    return res
                continue
            if key in (Key.ESCAPE, "ctrl-c"):
                return BentoTextInputResult(cancelled=True, key=key)
            if key == Key.ENTER:
                return BentoTextInputResult(value="".join(self._chars), key=key)
            if key == Key.BACKSPACE:
                if self._cursor > 0:
                    del self._chars[self._cursor - 1]
                    self._cursor -= 1
            elif key == Key.DELETE:
                if self._cursor < len(self._chars):
                    del self._chars[self._cursor]
            elif key == Key.LEFT:
                self._cursor = max(0, self._cursor - 1)
            elif key == Key.RIGHT:
                self._cursor = min(len(self._chars), self._cursor + 1)
            elif key in (Key.HOME, "ctrl-a"):
                self._cursor = 0
            elif key in (Key.END, "ctrl-e"):
                self._cursor = len(self._chars)
            elif key == "ctrl-u":
                del self._chars[: self._cursor]
                self._cursor = 0
            elif len(key) == 1 and key >= " ":
                self._chars.insert(self._cursor, key)
                self._cursor += 1
