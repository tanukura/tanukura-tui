"""Tests for the GPU / remote-spark drawer panel."""

from __future__ import annotations

from tanukura_tui.gpu import GpuPanel, GpuSample, clamp_percent
from tanukura_tui.ui import visual_cell_width


def _rows(panel: GpuPanel, width: int = 40, height: int = 6) -> list[str]:
    return panel.render(width, height)


def test_percentages_are_clamped() -> None:
    assert clamp_percent(-5) == 0.0
    assert clamp_percent(150) == 100.0
    assert GpuSample("gpu0", utilisation=-1, memory=200).utilisation == 0.0
    assert GpuSample("gpu0", utilisation=-1, memory=200).memory == 100.0


def test_an_empty_panel_says_what_to_do() -> None:
    rows = _rows(GpuPanel())
    assert len(rows) == 2
    assert "no GPU samples" in rows[0]
    assert "push_gpu" in rows[1]


def test_pushing_a_sample_draws_its_device() -> None:
    panel = GpuPanel()
    panel.push(GpuSample("gpu0", utilisation=42, memory=61, temperature=64))
    rows = _rows(panel, width=64)
    assert len(rows) == 1
    assert "gpu0" in rows[0]
    assert "42%" in rows[0]
    assert "61%" in rows[0]
    assert "64°C" in rows[0]


def test_a_narrow_drawer_sheds_detail_instead_of_overflowing() -> None:
    panel = GpuPanel()
    panel.push(GpuSample("gpu0", utilisation=42, memory=61, temperature=64))
    row = _rows(panel, width=24)[0]
    assert "gpu0" in row
    assert "42%" in row
    assert visual_cell_width(row) == 24


def test_every_row_is_exactly_the_requested_width() -> None:
    panel = GpuPanel()
    panel.push(
        GpuSample("gpu0", 42, 61, 64),
        GpuSample("spark-1", 88, 12, 71, remote=True),
    )
    for width in (12, 20, 40, 64):
        for row in _rows(panel, width=width):
            assert visual_cell_width(row) == width


def test_the_sparkline_grows_with_the_history() -> None:
    panel = GpuPanel()
    for value in (10, 40, 90, 55):
        panel.push(GpuSample("gpu0", utilisation=value, memory=50))
    assert panel.series("gpu0") == (10.0, 40.0, 90.0, 55.0)
    assert len(_rows(panel, width=40)[0]) > 0


def test_history_is_bounded() -> None:
    panel = GpuPanel(history=3)
    for value in range(10):
        panel.push(GpuSample("gpu0", utilisation=value))
    assert len(panel.series("gpu0")) == 3


def test_remote_sparks_get_their_own_mark() -> None:
    panel = GpuPanel()
    panel.push(GpuSample("gpu0", 10, 10), GpuSample("spark-1", 20, 20, remote=True))
    rows = _rows(panel)
    assert "▌" in rows[0]
    assert "◈" in rows[1]


def test_height_caps_the_device_rows() -> None:
    panel = GpuPanel()
    for index in range(8):
        panel.push(GpuSample(f"gpu{index}", index * 10))
    rows = _rows(panel, height=3)
    assert len(rows) == 3


def test_the_hidden_devices_are_counted() -> None:
    panel = GpuPanel()
    for index in range(6):
        panel.push(GpuSample(f"gpu{index}", index * 10))
    rows = _rows(panel, height=5)
    assert any("more" in row for row in rows)
    assert len(rows) == 5


def test_poll_feeds_from_a_source() -> None:
    panel = GpuPanel()
    pushed = panel.poll(lambda: [GpuSample("gpu0", 30, 40)])
    assert pushed == 1
    assert panel.devices() == ("gpu0",)
    assert panel.poll(None) == 0


def test_a_raising_source_never_breaks_the_screen() -> None:
    def boom() -> list[GpuSample]:
        raise RuntimeError("collector died")

    assert GpuPanel().poll(boom) == 0


def test_devices_keep_their_first_sighting_order() -> None:
    panel = GpuPanel()
    panel.push(GpuSample("b", 1), GpuSample("a", 2))
    panel.push(GpuSample("a", 3))
    assert panel.devices() == ("b", "a")
    assert panel.latest("a").utilisation == 3.0


def test_roles_follow_utilisation() -> None:
    panel = GpuPanel()
    panel.push(GpuSample("gpu0", utilisation=95))
    hot = _rows(panel)[0]
    panel.push(GpuSample("gpu1", utilisation=20))
    cool = _rows(panel)[1]
    assert hot != cool
