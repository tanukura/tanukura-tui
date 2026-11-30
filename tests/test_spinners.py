"""Tests for the Japanese spinners: shuriken by default, katana, sakura."""

from __future__ import annotations

import pytest

from tanukura_tui import spinners
from tanukura_tui.spinners import (
    DEFAULT_SPINNER,
    KATANA,
    SAKURA,
    SHURIKEN,
    SPINNER_FPS,
    SPINNERS,
    SpinnerSpec,
    resolve_spinner,
    spinner_frame,
    spinner_frame_at,
    spinner_names,
)


def test_a_fresh_install_spins_the_ninja_star() -> None:
    assert DEFAULT_SPINNER == "shuriken"
    assert resolve_spinner(None) is SHURIKEN
    assert spinner_names()[0] == "shuriken"


def test_every_spinner_is_reachable_by_its_name() -> None:
    for name in spinner_names():
        assert resolve_spinner(name).name == name


@pytest.mark.parametrize(
    ("alias", "expected"),
    [
        ("手裏剣", "shuriken"),
        ("ninja", "shuriken"),
        ("STAR", "shuriken"),
        ("刀", "katana"),
        ("sword", "katana"),
        ("桜", "sakura"),
        ("Cherry", "sakura"),
    ],
)
def test_japanese_labels_and_english_aliases_resolve(alias: str, expected: str) -> None:
    assert resolve_spinner(alias).name == expected


def test_an_unknown_name_falls_back_to_the_default() -> None:
    assert resolve_spinner("nope") is SHURIKEN
    assert resolve_spinner("   ") is SHURIKEN


@pytest.mark.parametrize("spec", [SHURIKEN, KATANA, SAKURA])
def test_frames_cycle_for_a_full_revolution(spec: SpinnerSpec) -> None:
    assert spec.cycle_ticks == spec.ticks_per_frame * len(spec.frames)
    assert spec.frame_at(0) == spec.frames[0]
    assert spec.frame_at(spec.ticks_per_frame) == spec.frames[1]
    assert spec.frame_at(spec.cycle_ticks) == spec.frames[0]
    assert spec.frame_at(spec.cycle_ticks * 3 + 1) == spec.frames[0]


def test_the_katana_extends_then_retracts() -> None:
    widths = [len(KATANA.frame_at(tick * KATANA.ticks_per_frame)) for tick in range(len(KATANA.frames))]
    assert widths[0] < widths[1] < widths[2] < widths[3]
    assert max(widths) == widths[4]
    assert widths[-1] < widths[-2] < widths[-3]


def test_every_frame_is_deterministic() -> None:
    for name in spinner_names():
        spec = resolve_spinner(name)
        for tick in range(spec.cycle_ticks * 2):
            assert spinner_frame(spec, tick) == spinner_frame(spec, tick)


def test_frames_are_coloured_and_reset() -> None:
    for name in spinner_names():
        frame = spinner_frame(name, 0)
        assert "\x1b[" in frame
        assert frame.endswith("\x1b[0m")


def test_the_registry_only_holds_known_specs() -> None:
    assert set(SPINNERS) == set(spinner_names())
    assert all(isinstance(spec, SpinnerSpec) for spec in SPINNERS.values())
    assert spinners.SPINNERS["katana"] is KATANA


@pytest.mark.parametrize("spec", [SHURIKEN, KATANA, SAKURA])
def test_ticks_follow_the_wall_clock(spec: SpinnerSpec) -> None:
    """A tick is one frame at `SPINNER_FPS`, counted from the epoch, never from repaints."""
    assert spec.tick_at(0.0, 0.0) == 0
    assert spec.tick_at(1.0, 0.0) == int(SPINNER_FPS)
    assert spec.tick_at(1.5, 1.0) == int(SPINNER_FPS * 0.5)
    # Never negative, so a clock that steps back cannot rewind the motif.
    assert spec.tick_at(0.5, 1.0) == 0


def test_a_clocked_frame_matches_its_tick() -> None:
    for name in spinner_names():
        spec = resolve_spinner(name)
        for seconds in (0.0, 0.1, 0.37, 2.5):
            assert spinner_frame_at(spec, seconds, 0.0) == spinner_frame(spec, spec.tick_at(seconds, 0.0))


def test_a_motif_revolves_in_cycle_ticks_over_spinner_fps() -> None:
    """One revolution takes `cycle_ticks / SPINNER_FPS` seconds whatever the repaint rate."""
    assert SPINNER_FPS == 30.0
    seconds_per_revolution = SHURIKEN.cycle_ticks / SPINNER_FPS
    assert 0.5 <= seconds_per_revolution <= 1.0
