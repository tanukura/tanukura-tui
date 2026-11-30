"""Tests for the chat drawer: 33% by default, held between 20% and 50%, moved by chords."""

from __future__ import annotations

import pytest

from tanukura_tui.drawer import (
    DRAWER_DEFAULT_RATIO,
    DRAWER_MAX_RATIO,
    DRAWER_MIN_COLUMNS,
    DRAWER_MIN_RATIO,
    DRAWER_NARROW_KEY,
    DRAWER_STEP,
    DRAWER_TOGGLE_KEY,
    DRAWER_WIDEN_KEY,
    Drawer,
    clamp_ratio,
    drawer_key,
)


def test_the_default_is_a_third() -> None:
    drawer = Drawer()
    assert drawer.ratio == DRAWER_DEFAULT_RATIO == 0.33
    assert drawer.visible is True


@pytest.mark.parametrize("ratio", [0.0, 0.05, 0.19, 0.51, 0.9, -1])
def test_the_ratio_is_clamped_on_construction(ratio: float) -> None:
    drawer = Drawer(ratio=ratio)
    assert DRAWER_MIN_RATIO <= drawer.ratio <= DRAWER_MAX_RATIO


def test_clamp_ratio_holds_the_band() -> None:
    assert clamp_ratio(0.0) == DRAWER_MIN_RATIO
    assert clamp_ratio(1.0) == DRAWER_MAX_RATIO
    assert clamp_ratio(0.4) == 0.4


def test_toggling_flips_visibility() -> None:
    drawer = Drawer()
    assert drawer.toggle() is False
    assert drawer.toggle() is True


def test_widening_stops_at_half() -> None:
    drawer = Drawer(ratio=DRAWER_MAX_RATIO - 0.01)
    assert drawer.widen() == DRAWER_MAX_RATIO
    assert drawer.widen() == DRAWER_MAX_RATIO


def test_narrowing_stops_at_a_fifth() -> None:
    drawer = Drawer(ratio=DRAWER_MIN_RATIO + 0.01)
    assert drawer.narrow() == DRAWER_MIN_RATIO
    assert drawer.narrow() == DRAWER_MIN_RATIO


def test_resizing_reopens_a_closed_drawer() -> None:
    drawer = Drawer()
    drawer.close()
    drawer.widen()
    assert drawer.visible is True
    drawer.close()
    drawer.narrow()
    assert drawer.visible is True


def test_steps_move_by_five_percent() -> None:
    drawer = Drawer()
    assert drawer.widen() == pytest.approx(DRAWER_DEFAULT_RATIO + DRAWER_STEP)
    assert drawer.narrow() == pytest.approx(DRAWER_DEFAULT_RATIO)


@pytest.mark.parametrize(
    ("total", "expected"),
    [(120, 40), (79, 26), (46, 15)],
)
def test_columns_are_a_third_of_the_width(total: int, expected: int) -> None:
    assert Drawer().columns(total) == expected


def test_columns_never_go_below_the_floor_or_above_the_ceiling() -> None:
    for total in (24, 46, 79, 120, 200, 400):
        drawer = Drawer(ratio=DRAWER_MAX_RATIO)
        assert drawer.columns(total) <= max(DRAWER_MIN_COLUMNS, int(total * DRAWER_MAX_RATIO))
        drawer = Drawer(ratio=DRAWER_MIN_RATIO)
        assert drawer.columns(total) >= min(DRAWER_MIN_COLUMNS, total)


def test_a_closed_drawer_takes_no_columns() -> None:
    drawer = Drawer()
    drawer.close()
    assert drawer.columns(120) == 0


def test_the_tab_flips_with_visibility() -> None:
    drawer = Drawer()
    assert drawer.tab == "◨"
    drawer.close()
    assert drawer.tab == "◧"


def test_the_hint_names_the_shortcut_and_the_state() -> None:
    drawer = Drawer()
    assert "ctrl+d" in drawer.hint()
    assert "33%" in drawer.hint()
    drawer.close()
    assert "closed" in drawer.hint()


def test_the_status_row_hint_keeps_to_the_toggle() -> None:
    """The width chords live on the drawer's own row now, not in the footer."""
    assert Drawer().hint() == "ctrl+d drawer 33%"
    assert "alt" not in Drawer().hint()


def test_the_drawers_own_row_names_every_chord() -> None:
    assert Drawer().key_hint() == "ctrl+d drawer · alt←/→ width"


def test_the_key_parts_are_whole_items() -> None:
    assert Drawer().key_parts() == ("ctrl+d drawer", "alt←/→ width")


def test_the_percent_rounds() -> None:
    assert Drawer(ratio=0.25).percent == 25


@pytest.mark.parametrize(
    ("key", "expected_ratio", "expected_visible"),
    [
        (DRAWER_TOGGLE_KEY, 0.33, False),
        (DRAWER_WIDEN_KEY, 0.38, True),
        (DRAWER_NARROW_KEY, 0.28, True),
        ("alt-,", 0.38, True),
        ("alt-.", 0.28, True),
    ],
)
def test_chord_keys_apply(key: str, expected_ratio: float, expected_visible: bool) -> None:
    drawer = Drawer()
    assert drawer_key(drawer, key) is True
    assert drawer.ratio == pytest.approx(expected_ratio)
    assert drawer.visible is expected_visible


def test_the_left_arrow_widens_and_the_right_arrow_narrows() -> None:
    """The drawer lives on the right: moving the divider left is what gives it more room."""
    drawer = Drawer()
    drawer_key(drawer, "alt-left")
    assert drawer.ratio > DRAWER_DEFAULT_RATIO
    drawer_key(drawer, "alt-right")
    drawer_key(drawer, "alt-right")
    assert drawer.ratio < DRAWER_DEFAULT_RATIO


@pytest.mark.parametrize("key", ["a", "enter", "ctrl-c", "up", "+", "=", "-", "_"])
def test_other_keys_are_not_shortcuts(key: str) -> None:
    """`+`/`-` are plain characters: in a prompt they are text, so they resize nothing."""
    assert drawer_key(Drawer(), key) is False
