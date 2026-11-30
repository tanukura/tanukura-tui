"""Tests for mouse wheel decoding: wheel events become scroll keys."""

from __future__ import annotations

import pytest

from tanukura_tui.engine import Key, parse_key_char


@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        ("[<64;12;5M", Key.SCROLL_UP),
        ("[<65;12;5M", Key.SCROLL_DOWN),
        ("[<66;12;5M", "scroll-left"),
        ("[<67;12;5M", "scroll-right"),
        ("[<0;12;5M", Key.MOUSE),
        ("[<32;12;5M", Key.MOUSE),
        ("[<64;12;5m", Key.SCROLL_UP),
        ("[<68;12;5M", Key.MOUSE),
    ],
)
def test_sgr_mouse_reports_decode(tail: str, expected: str) -> None:
    assert parse_key_char("\x1b", tail) == expected


@pytest.mark.parametrize(
    ("button", "expected"),
    [(64, Key.SCROLL_UP), (65, Key.SCROLL_DOWN), (0, Key.MOUSE), (32, Key.MOUSE)],
)
def test_x10_mouse_reports_decode(button: int, expected: str) -> None:
    tail = "[M" + chr(button + 32) + chr(42) + chr(37)
    assert parse_key_char("\x1b", tail) == expected


def test_wheel_direction_is_not_confused() -> None:
    assert parse_key_char("\x1b", "[<64;1;1M") != parse_key_char("\x1b", "[<65;1;1M")


def test_a_bare_escape_is_still_escape() -> None:
    assert parse_key_char("\x1b") == Key.ESCAPE
    assert parse_key_char("\x1b", "") == Key.ESCAPE


def test_known_sequences_still_decode() -> None:
    assert parse_key_char("\x1b", "[A") == Key.UP
    assert parse_key_char("\x1b", "[5~") == Key.PAGE_UP
    assert parse_key_char("\x1b", "[6~") == Key.PAGE_DOWN


def test_ctrl_keys_still_decode() -> None:
    assert parse_key_char("\x04") == "ctrl-d"
    assert parse_key_char("+") == "+"
    assert parse_key_char("-") == "-"
