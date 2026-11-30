"""Tests for the token drawer: context pressure, throughput and the turn's totals."""

from __future__ import annotations

import re

import pytest

from tanukura_tui.tokens import CHARS_PER_TOKEN, TokenPanel, TokenSample

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _strip(line: str) -> str:
    return _ANSI.sub("", line)


def _sample(**overrides) -> TokenSample:
    base = dict(context_tokens=124_000, context_window=200_000, output_tokens=4200, cost=0.03, model="sonnet")
    base.update(overrides)
    return TokenSample(**base)


class _Clock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_sample_measures_itself() -> None:
    sample = _sample(context_tokens=50_000, context_window=200_000, streamed_chars=400)
    assert sample.context_ratio == pytest.approx(0.25)
    assert sample.streamed_tokens == 400 // CHARS_PER_TOKEN


def test_an_unknown_window_is_no_pressure() -> None:
    assert _sample(context_window=0).context_ratio == 0.0


def test_an_empty_panel_says_so() -> None:
    rows = TokenPanel().render(30, 3)
    assert "no token reading yet" in _strip(rows[0])
    assert len(rows) == 1


def test_a_missing_reading_is_ignored() -> None:
    panel = TokenPanel()
    assert panel.push(None) is False
    assert panel.latest() is None


def test_the_context_row_names_used_over_window() -> None:
    panel = TokenPanel()
    panel.push(_sample())
    row = _strip(panel.render(30, 3)[0])
    assert row.startswith("ctx")
    assert "124k/200k" in row


def test_a_streaming_burst_reads_as_tokens_per_second() -> None:
    clock = _Clock()
    panel = TokenPanel(clock=clock)
    panel.push(_sample(streamed_chars=0))
    clock.now = 1.0
    panel.push(_sample(streamed_chars=400))  # 400 chars in one second, four to a token
    assert panel.rate() == pytest.approx(100.0)
    assert "~100 tok/s" in _strip(panel.render(30, 3)[1])


def test_throughput_decays_once_nothing_streams() -> None:
    clock = _Clock()
    panel = TokenPanel(clock=clock)
    panel.push(_sample(streamed_chars=0))
    clock.now = 1.0
    panel.push(_sample(streamed_chars=400))
    clock.now = 10.0
    assert panel.rate() == 0.0
    assert "~0 tok/s" in _strip(panel.render(30, 3)[1])


def test_a_new_turn_closes_the_last_burst() -> None:
    clock = _Clock()
    panel = TokenPanel(clock=clock)
    panel.push(_sample(streamed_chars=0))
    clock.now = 1.0
    panel.push(_sample(streamed_chars=400))
    clock.now = 2.0
    panel.push(_sample(streamed_chars=0))  # the next turn starts from zero
    assert panel.series() == (pytest.approx(100.0), 0.0)


def test_the_turn_row_sheds_the_model_then_the_cost() -> None:
    panel = TokenPanel()
    panel.push(_sample(output_tokens=4200, cost=0.03, model="claude-sonnet-4-5"))
    wide = _strip(panel.render(40, 3)[2])
    assert "out 4.2k" in wide and "$0.03" in wide and "claude-sonnet-4-5" in wide
    narrow = _strip(panel.render(12, 3)[2])
    assert narrow.strip() == "out 4.2k"


def test_the_turn_row_falls_back_to_the_live_count() -> None:
    panel = TokenPanel()
    panel.push(_sample(output_tokens=0, streamed_chars=840, cost=0.0, model=""))
    assert "out 210" in _strip(panel.render(30, 3)[2])


@pytest.mark.parametrize("width", [8, 12, 20, 30, 44, 80])
def test_rows_never_overflow_the_drawer(width: int) -> None:
    panel = TokenPanel()
    panel.push(_sample())
    for row in panel.render(width, 3):
        assert len(_strip(row)) == width


@pytest.mark.parametrize("height", [1, 2, 3])
def test_the_panel_draws_at_most_the_rows_it_is_given(height: int) -> None:
    panel = TokenPanel()
    panel.push(_sample())
    assert len(panel.render(30, height)) == height


def test_a_raising_source_is_skipped() -> None:
    def boom() -> TokenSample:
        raise RuntimeError("no counters")

    panel = TokenPanel()
    assert panel.poll(boom) is False
    assert panel.latest() is None
    assert panel.poll(None) is False
