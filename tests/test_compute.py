"""Tests for the COMPUTE panel: what it derives, how the scopes move, and what it draws.

The panel replaced the GPU tab and the token tab, so these pin both halves: the device readings
and the counters, the four scopes, and the charts each scope asks for.
"""

from __future__ import annotations

import re

import pytest

from tanukura_tui.canvas import render_diverging_bar, render_stacked_bar, render_threshold_meter
from tanukura_tui.compute import ComputeDevice, ComputePanel, ComputeSample, clamp_percent
from tanukura_tui.compute_view import METRICS, SCOPE_METRICS, SCOPES, meter_role, metric_row
from tanukura_tui.ui import visual_cell_width

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _strip(line: str) -> str:
    return _ANSI.sub("", line)


def _lines(panel: ComputePanel, width: int = 120, height: int = 40) -> list[str]:
    return [_strip(line) for line in panel.render(width, height)]


def _device(name: str = "gpu0", **fields) -> ComputeDevice:
    return ComputeDevice(name, **fields)


def _panel(**fields) -> ComputePanel:
    panel = ComputePanel()
    panel.push(ComputeSample(**fields))
    return panel


# -- the readings -------------------------------------------------------------
def test_a_device_is_clamped_to_what_it_can_be() -> None:
    device = _device(sm_pct=140, bandwidth_pct=-5, kv_cache_pct=250, power_w=-1, vram_used_gb=30, vram_total_gb=24)
    assert device.sm_pct == 100.0
    assert device.bandwidth_pct == 0.0
    assert device.kv_cache_pct == 100.0
    assert device.power_w == 0.0
    assert device.vram_ratio == 1.0


def test_vram_and_power_read_in_the_units_the_drawer_prints() -> None:
    device = _device(vram_used_gb=12.4, vram_total_gb=24, power_w=300, power_cap_w=600, temp_c=71, hotspot_c=84)
    assert device.vram_label == "12.4/24G"
    assert device.power_ratio == pytest.approx(0.5)
    assert device.temp_label == "71/84°"
    assert _device(vram_used_gb=3).vram_label == "3.0G"
    assert _device().vram_label == ""
    assert _device(temp_c=64).temp_label == "64°"


def test_a_throttled_device_says_so() -> None:
    assert _device(throttled=True).throttle_label == "⚡"
    assert _device().throttle_label == ""


def test_a_sample_falls_back_to_the_running_counters() -> None:
    assert ComputeSample(tokens_today=500, tokens_in=1, tokens_out=2).tokens_used == 500
    assert ComputeSample(tokens_in=1, tokens_out=2).tokens_used == 3


def test_the_context_ratio_is_a_share_of_the_window() -> None:
    assert ComputeSample(context_tokens=100, context_window=0).context_ratio == 0.0
    assert ComputeSample(context_tokens=100_000, context_window=200_000).context_ratio == pytest.approx(0.5)
    assert ComputeSample(context_tokens=300_000, context_window=200_000).context_ratio == 1.0


def test_a_percentage_is_clamped_before_it_is_stored() -> None:
    assert clamp_percent(-4) == 0.0
    assert clamp_percent(40) == 40.0
    assert clamp_percent(400) == 100.0


# -- the panel ----------------------------------------------------------------
def test_the_panel_keeps_a_short_history_per_device() -> None:
    panel = ComputePanel(history=3)
    for utilisation in (10, 20, 30, 40):
        panel.push(ComputeSample(devices=(_device(sm_pct=utilisation),)))
    assert panel.series("gpu0") == (20.0, 30.0, 40.0)  # the ring buffer keeps the newest three
    assert panel.devices()[0].sm_pct == 40.0
    assert panel.vram_series("gpu0") == (0.0, 0.0, 0.0)
    assert panel.series("nope") == ()


def test_nothing_new_is_reported_as_nothing_new() -> None:
    panel = ComputePanel()
    assert panel.push(None) is False
    assert panel.poll(None) is False
    assert panel.latest() is None


def test_a_source_that_fails_is_simply_skipped() -> None:
    def boom() -> ComputeSample:
        raise OSError("no driver")

    panel = ComputePanel()
    assert panel.poll(boom) is False
    assert panel.poll(lambda: ComputeSample(tokens_today=7)) is True
    assert panel.latest() is not None


def test_an_ingested_override_is_kept_and_a_non_number_is_dropped() -> None:
    panel = ComputePanel()
    panel.ingest("daily", {"rps": 71, "junk": "lots", "cache_hit": 52})
    values = panel.metrics()
    assert values["rps"] == pytest.approx(71.0)
    assert values["cache_hit"] == pytest.approx(52.0)
    assert "junk" not in values  # a string has not told the drawer anything


def test_the_live_reading_derives_the_live_numbers() -> None:
    panel = _panel(
        devices=(
            _device("gpu0", sm_pct=91, vram_used_gb=21.4, vram_total_gb=24, bandwidth_pct=82, fabric_pct=44,
                    power_w=412, temp_c=71, throttled=True, rps=12.5, ttft_ms=210, ttft_p95_ms=640,
                    ttft_p99_ms=980, inter_token_ms=31, queue_depth=4, kv_cache_pct=78, evictions=12,
                    preemptions=3, oom_kills=1),
            _device("gb10", sm_pct=38, power_w=88, temp_c=52, rps=2.0, remote=True),
        ),
        tokens_today=222_000,
        cost_today=1.82,
        kwh_today=4.1,
        error_rate=0.4,
        fallback_rate=2.0,
    )
    values = panel.metrics()
    assert values["rps"] == pytest.approx(14.5)  # summed across devices
    assert values["power"] == pytest.approx(500.0)
    assert values["ttft_p50"] == pytest.approx(210.0)  # the worst device, not the average
    assert values["ttft_p95"] == pytest.approx(640.0)
    assert values["ttft_p99"] == pytest.approx(980.0)
    assert values["itl"] == pytest.approx(31.0)
    assert values["queue"] == pytest.approx(4.0)
    assert values["kv"] == pytest.approx(78.0)
    assert values["evictions"] == pytest.approx(12.0)
    assert values["preemptions"] == pytest.approx(3.0)
    assert values["oom"] == pytest.approx(1.0)
    assert values["vram"] == pytest.approx(21.4 / 24 * 100)
    assert values["bandwidth"] == pytest.approx(82.0)
    assert values["sm"] == pytest.approx(91.0)
    assert values["fabric"] == pytest.approx(44.0)
    assert values["temp"] == pytest.approx(71.0)
    assert values["throttle"] == pytest.approx(1.0)
    assert values["tokens"] == pytest.approx(222_000.0)
    assert values["cost"] == pytest.approx(1.82)
    assert values["kwh"] == pytest.approx(4.1)


def test_a_box_with_no_cards_still_reports_its_counters() -> None:
    values = _panel(tokens_today=12, cost_today=0.5).metrics()
    assert values["tokens"] == pytest.approx(12.0)
    assert values["cost"] == pytest.approx(0.5)
    assert "rps" not in values  # no device to ask


def test_an_ingested_number_wins_over_the_derived_one() -> None:
    panel = _panel(devices=(_device(rps=2.0),))
    panel.ingest("daily", {"rps": 99})
    assert panel.metrics()["rps"] == pytest.approx(99.0)


# -- the drawing --------------------------------------------------------------
def test_an_empty_panel_says_so_rather_than_drawing_zeroes() -> None:
    lines = _lines(ComputePanel())
    joined = "\n".join(lines)
    assert "TIMELINE" not in joined
    assert any("no compute reading yet" in line for line in lines)
    assert any("push_compute" in line for line in lines)


@pytest.mark.parametrize("width", [8, 14, 22, 30, 40, 66, 120])
def test_every_row_is_exactly_the_width_it_was_asked_for(width: int) -> None:
    """A drawer column is a fixed width: a row one cell long wraps the whole screen."""
    panel = _panel(
        devices=(_device(sm_pct=91, vram_used_gb=21.4, vram_total_gb=24, power_w=412, temp_c=71, throttled=True),
                 _device("gb10", sm_pct=38, vram_used_gb=6, vram_total_gb=120, power_w=88, temp_c=52, remote=True)),
        tokens_today=222_000,
        cost_today=1.82,
    )
    for height in (3, 4, 17):
        rows = panel.render(width, height)
        assert rows
        for row in rows:
            assert visual_cell_width(row) == max(8, width)


def test_live_metrics_are_grouped_into_bento_boxes_without_timeline_chrome() -> None:
    panel = _panel(
        devices=(
            _device("gpu0", sm_pct=82, vram_used_gb=12, vram_total_gb=24, power_w=320, temp_c=68, rps=10, ttft_ms=120),
            _device("gb10-a", sm_pct=55, vram_used_gb=64, vram_total_gb=128, remote=True, group="GB10 TP2", tp_rank="r0"),
            _device("gb10-b", sm_pct=52, vram_used_gb=62, vram_total_gb=128, remote=True, group="GB10 TP2", tp_rank="r1"),
            _device("gb10-solo", sm_pct=15, vram_used_gb=18, vram_total_gb=128, remote=True),
        ),
        tokens_today=50_000,
        cost_today=0.95,
    )
    lines = _lines(panel, width=180, height=110)
    joined = "\n".join(lines)
    assert "TIMELINE" not in joined
    assert "alt+s" not in joined
    assert "alt+/-" not in joined
    assert "alt+p" not in joined
    for title in (
        "LEGEND",
        "LOCAL GPU",
        "GB10 TP2",
        "REMOTE VRAM",
        "UTILIZATION",
        "LATENCY & QUEUE",
        "POWER & HEALTH",
        "USAGE & COST",
    ):
        assert title in joined
    # Main Bento boxes are centered, capped to 124 outer cols (120 inner text), and spaced vertically.
    main_tops = [line for line in lines if "╭─ 器 LOCAL GPU" in line or "╭─ 波 UTILIZATION" in line]
    assert main_tops
    for line in main_tops:
        start = line.index("╭")
        end = line.index("╮", start) + 1
        assert visual_cell_width(line[start:end]) == 124
        assert start >= 1  # horizontally centered with left margin
    assert any(line.strip() == "" for line in lines)
    # Single-integer rows align their values at the exact left column where horizontal bars begin.
    rps_line = next(line for line in lines if "│ rps " in line and "10.0" in line)
    sm_line = next(line for line in lines if "│ sm " in line)
    assert rps_line.index("10.0") == sm_line.index("█")


def test_the_device_rows_lead_with_the_vram_footprint() -> None:
    panel = _panel(
        devices=(
            _device("gpu0", sm_pct=91, vram_used_gb=21.4, vram_total_gb=24, power_w=412, temp_c=71, throttled=True),
            _device("gb10", sm_pct=38, vram_used_gb=6, vram_total_gb=120, remote=True),
        )
    )
    lines = _lines(panel)
    assert any("gpu0" in line and "21.4/24G" in line for line in lines)
    assert any("gb10" in line and "6.0/120G" in line for line in lines)
    assert any("⚡" in line for line in lines)  # the throttle flag rides the same row
    assert any("◈" in line for line in lines)  # a remote node is marked, not mistaken for local


def test_the_daily_scope_overlays_a_line_per_device() -> None:
    panel = ComputePanel()
    for utilisation in (20, 60, 90):
        panel.push(ComputeSample(devices=(_device("gpu0", sm_pct=utilisation), _device("gb10", sm_pct=utilisation / 2))))
    lines = _lines(panel)
    assert any("sm% per device" in line for line in lines)


def test_the_daily_scope_shows_the_latency_per_device() -> None:
    """RPS, the TTFT percentiles, and the inter-token gap belong to a device, not to the box."""
    panel = _panel(
        devices=(
            _device("gpu0", rps=12.5, ttft_ms=210, ttft_p95_ms=640, ttft_p99_ms=980, inter_token_ms=31),
            _device("gb10", rps=2.0, ttft_ms=90, ttft_p95_ms=140, ttft_p99_ms=180, inter_token_ms=18, remote=True),
        )
    )
    lines = _lines(panel, width=120)
    assert any("gpu0" in line and "12rps" in line and "210/640/980" in line and "itl 31" in line for line in lines)
    assert any("gb10" in line and "2rps" in line and "90/140/180" in line for line in lines)


def test_a_narrow_latency_row_keeps_the_request_rate() -> None:
    """The request rate is the one number that still means something in a 22-cell drawer."""
    panel = _panel(devices=(_device("gpu0", rps=12.5, ttft_ms=210, ttft_p95_ms=640, inter_token_ms=31),))
    row = next(line for line in _lines(panel, width=22) if "gpu0" in line and "rps" in line)
    assert "12rps" in row
    assert "ttft" not in row


def test_numbers_keep_their_own_units_and_never_round_a_small_one_away() -> None:
    panel = _panel(
        devices=(_device(preemptions=3, evictions=12),),
        tokens_today=222_000,
        error_rate=0.4,
    )
    lines = _lines(panel)
    assert any("errors" in line and "0.4%" in line for line in lines)  # not 0%: a small failure rate is a fact
    assert any("preempt" in line and "3" in line and "3.0" not in line for line in lines)
    assert any("tokens" in line and "222k" in line for line in lines)


def test_a_meter_draws_its_marks_into_the_bar() -> None:
    meter = render_threshold_meter(0.95, 10, warn_ratio=0.85, crit_ratio=0.95)
    assert _strip(meter).count("│") == 2
    assert visual_cell_width(meter) == 10
    assert _strip(render_threshold_meter(0.5, 10)) == "█████─────"


def test_the_meter_colour_follows_the_metric_own_marks() -> None:
    """A 210ms TTFT is a fifth of its scale and healthy; painting by position would call it calm by luck."""
    assert meter_role(METRICS["ttft_p50"], 210 / 1200) == "ok"
    assert meter_role(METRICS["ttft_p95"], 1200 / 2000) == "warning"
    assert meter_role(METRICS["ttft_p99"], 2600 / 3000) == "error"
    assert meter_role(METRICS["rps"], 1.0) == "ok"  # no marks: nothing to cross


def test_a_metric_without_a_scale_is_a_bare_number() -> None:
    rendered = _strip(metric_row("rps", 14.5, 40))
    assert "rps" in rendered and "14.5" in rendered
    assert "│" not in rendered


def test_a_stacked_bar_fills_exactly_its_width() -> None:
    bar = render_stacked_bar([52, 31, 17], 20)
    assert visual_cell_width(bar) == 20
    assert _strip(bar).count("█") == 20  # shares of a whole, so nothing is left as track
    assert _strip(render_stacked_bar([0, 0], 20)) == "─" * 20


def test_a_diverging_bar_grows_out_from_the_middle() -> None:
    positive = _strip(render_diverging_bar(5, 10, 11))
    negative = _strip(render_diverging_bar(-5, 10, 11))
    assert positive[5] == "│" and negative[5] == "│"  # the zero line is always drawn
    assert positive[6:] == "██" + "─" * 3
    assert negative[:5] == "─" * 3 + "██"
    assert visual_cell_width(render_diverging_bar(5, 10, 11)) == 11


def test_every_scope_metric_has_a_spec() -> None:
    """A key with no spec would silently vanish from the dashboard."""
    for scope, keys in SCOPE_METRICS.items():
        assert scope in SCOPES
        for key in keys:
            assert key in METRICS, key


def test_render_at_floats_bento_boxes_over_wagara_pattern() -> None:
    """Bento boxes float *over* the continuous Wagara background rather than pushing it down."""
    panel = _panel(
        devices=(
            _device("gpu0", sm_pct=62, vram_used_gb=12, vram_total_gb=24, power_w=240, temp_c=61),
            _device("gb10-a", sm_pct=44, vram_used_gb=64, vram_total_gb=128, remote=True, group="GB10 TP2", tp_rank="r0"),
            _device("gb10-b", sm_pct=41, vram_used_gb=62, vram_total_gb=128, remote=True, group="GB10 TP2", tp_rank="r1"),
        ),
        tokens_today=42_000,
        cost_today=0.84,
    )
    rendered = panel.render_at(168, 48, origin=(90, 2))
    plain = [_strip(row) for row in rendered]
    assert len(plain) >= 48
    assert all(visual_cell_width(row) == 168 for row in rendered)

    def _has_braille(text: str) -> bool:
        return any(0x2801 <= ord(ch) <= 0x28FF for ch in text)

    # Row 0 is pushed down 1 row so Wagara pattern runs cleanly across the top margin!
    assert _has_braille(plain[0])
    assert "╭─ 器 LOCAL GPU" in plain[1] and "╭─ 凡 LEGEND" in plain[1]

    # Pattern appears in the left margin, right margin, and vertical gaps between Bento boxes.
    left_margin_slices = [plain[r][: plain[1].index("╭")] for r in range(1, 25)]
    assert any(_has_braille(chunk) for chunk in left_margin_slices)
    right_margin_slices = [plain[r][plain[1].rindex("╮") + 1 :] for r in range(1, 25)]
    assert any(_has_braille(chunk) for chunk in right_margin_slices)

    # Vertical gap rows between data Bentos carry Wagara pattern, max 4 rows.
    first_bot = next(i for i, line in enumerate(plain) if "╰" in line and i > 1)
    next_top = next(i for i, line in enumerate(plain) if "╭─ 双 GB10 TP2" in line)
    gap = next_top - first_bot - 1
    assert 1 <= gap <= 4
    assert any(_has_braille(plain[r][: plain[next_top].index("╮")]) for r in range(first_bot + 1, next_top))

    # Box interiors (both Main Bentos and Legend Bento) remain completely untouched vs unpatterned render.
    plain_no_bg = [_strip(row) for row in panel.render(168, 48)]
    leg_start = plain[1].rindex("╭")
    leg_end = plain[1].rindex("╮") + 1
    assert plain[1][leg_start:leg_end] == plain_no_bg[1][leg_start:leg_end]
    main_start = plain[next_top].index("╭")
    main_end = plain[next_top].index("╮", main_start) + 1
    assert plain[next_top][main_start:main_end] == plain_no_bg[next_top][main_start:main_end]


def test_horizontal_bars_and_single_values_share_vertical_axes() -> None:
    """Every horizontal meter starts/ends on the same column and bare values start on that same left column."""
    panel = _panel(
        devices=(
            _device(
                "gpu0",
                sm_pct=50,
                vram_used_gb=12,
                vram_total_gb=24,
                power_w=200,
                temp_c=55,
                rps=14.0,
                ttft_ms=150,
                ttft_p95_ms=320,
                ttft_p99_ms=480,
                inter_token_ms=22,
                queue_depth=4,
                kv_cache_pct=35,
                evictions=2,
                preemptions=1,
            ),
        ),
        tokens_today=120_000,
        cost_today=1.25,
    )
    lines = _lines(panel, width=80, height=60)
    visual_chars = {"█", "─", "━", "│", "┃", "▪", "▫", "■", "▶", "⚙"}

    def _bar_span(prefix: str) -> tuple[int, int]:
        row = next(line for line in lines if f"│ {prefix}" in line)
        inner = row[row.index("│") + 1 : row.rindex("│")]
        start = next(i for i, ch in enumerate(inner) if ch in visual_chars)
        end = len(inner) - 1 - next(i for i, ch in enumerate(reversed(inner)) if ch in visual_chars)
        return start, end

    spans = [
        _bar_span("sm "),
        _bar_span("vram "),
        _bar_span("queue "),
        _bar_span("ttft p99"),
        _bar_span("itl "),
        _bar_span("kv cache"),
        _bar_span("power "),
        _bar_span("temp "),
    ]
    bar_start, bar_end = spans[0]
    assert all(span == (bar_start, bar_end) for span in spans), spans

    # Single-integer / bare-value rows start their value at the exact bar_start column.
    for prefix, token in (("rps ", "14.0"), ("evict ", "2"), ("preempt ", "1"), ("tokens ", "120k")):
        row = next(line for line in lines if f"│ {prefix}" in line)
        inner = row[row.index("│") + 1 : row.rindex("│")]
        assert inner.index(token) == bar_start, (prefix, inner)


def test_latency_queue_visual_pipeline_steady_vs_stutter() -> None:
    """Queue slots, TTFT curve, token-by-token ITL rail, KV blocks, and evict/preempt flows render cleanly."""
    steady = _panel(
        devices=(
            _device(
                "gpu0",
                rps=14.0,
                ttft_ms=150,
                ttft_p95_ms=320,
                ttft_p99_ms=480,
                inter_token_ms=19,
                itl_samples_ms=(18, 19, 18, 20, 19, 18, 19, 19),
                queue_depth=4,
                kv_cache_pct=35,
            ),
        )
    )
    steady_lines = _lines(steady, width=70, height=50)
    steady_text = "\n".join(steady_lines)
    assert "→ ⚙" in steady_text
    assert "p50" in steady_text and "p95" in steady_text and "p99" in steady_text
    assert "■" in steady_text and "▶" in steady_text
    assert "steady" in steady_text
    assert "┃" in steady_text
    assert "· hbm steady" in steady_text
    assert "· no requeue" in steady_text

    stutter = _panel(
        devices=(
            _device(
                "gpu0",
                rps=24.0,
                ttft_ms=280,
                ttft_p95_ms=890,
                ttft_p99_ms=1850,
                inter_token_ms=31,
                itl_samples_ms=(18, 19, 76, 18, 20, 48, 18, 64),
                queue_depth=42,
                kv_cache_pct=92,
                evictions=12,
                preemptions=3,
            ),
        )
    )
    stutter_lines = _lines(stutter, width=70, height=50)
    stutter_text = "\n".join(stutter_lines)
    assert "stutter" in stutter_text
    assert "━" in stutter_text  # long jitter/stall segments highlight in heavy rail
    assert "──▶ swap (cpu/disk)" in stutter_text
    assert "──▶ req queue" in stutter_text

    # record_itl() also feeds the panel's token-by-token ring buffer directly.
    live = _panel(devices=(_device("gpu0"),))
    for ms in (20.0, 21.0, 19.0, 20.0):
        live.record_itl(ms)
    assert live.itl_series() == (20.0, 21.0, 19.0, 20.0)
    assert live.metrics()["itl"] == pytest.approx(20.0)


def test_itl_numbers_align_on_the_left_under_dots_and_ttft_shows_live_buckets() -> None:
    """ITL ms numbers sit on the left directly under their `■──■` dots; TTFT shows live bar + real buckets."""
    panel = _panel(
        devices=(
            _device(
                "spark-a",
                remote=True,
                group="SPARK TP2",
                tp_rank="r0",
                ttft_ms=2200.0,
                ttft_p95_ms=8700.0,
                ttft_p99_ms=49600.0,
                ttft_last_ms=1400.0,
                ttft_buckets=((500, 12), (1000, 35), (2000, 140), (5000, 95), (10000, 42), (60000, 7)),
                inter_token_ms=14.0,
                itl_samples_ms=(14.0, 14.0, 14.0, 15.0, 14.0, 14.0),
            ),
        )
    )
    lines = _lines(panel, width=120, height=40)
    ttft_live_row = next(line for line in lines if "ttft live" in line)
    ttft_dist_row = next(line for line in lines if "ttft dist" in line)
    ttft_axis_row = next(line for line in lines if "ttft p99" in line)
    itl_row = next(line for line in lines if "│ itl " in line)
    steady_row = next(line for line in lines if "│   steady" in line)

    assert "1.4s" in ttft_live_row
    assert "▼" in ttft_dist_row  # live request lands inside the real histogram
    assert "p50 2.2s" in ttft_axis_row and "p95 8.7s" in ttft_axis_row and "p99 49.6s" in ttft_axis_row

    # First ms number sits right under the first `■──■` gap on the left (not pushed to the right edge).
    first_dot_col = itl_row.index("■")
    first_num_col = steady_row.index("14")
    assert first_dot_col <= first_num_col <= first_dot_col + 2
    assert "ms" in steady_row
    # Sparkline sits to the right of the ms numbers.
    assert steady_row.index("ms") < max(steady_row.rfind(ch) for ch in "▁▂▃▄▅▆▇█")


def test_gpu_model_name_is_not_truncated_to_nvidia_gef_and_shows_served_model() -> None:
    """`NVIDIA GeForce RTX 5060 Ti` shortens cleanly to `RTX 5060 Ti` and Sparks show their served model."""
    panel = _panel(
        devices=(
            _device("NVIDIA GeForce RTX 5060 Ti", sm_pct=5, vram_used_gb=3.4, vram_total_gb=16, power_w=16, temp_c=46),
            _device(
                "spark-a",
                sm_pct=42,
                vram_used_gb=104.6,
                vram_total_gb=121,
                remote=True,
                group="SPARK TP2",
                tp_rank="r0",
                model="DeepSeek-V4.1-Flash-1017",
                ttft_ms=2198,
                ttft_p95_ms=8725,
                ttft_p99_ms=49592,
                inter_token_ms=14,
            ),
            _device(
                "spark-b",
                sm_pct=40,
                vram_used_gb=104.6,
                vram_total_gb=121,
                remote=True,
                group="SPARK TP2",
                tp_rank="r1",
                model="DeepSeek-V4.1-Flash-1017",
                inter_token_ms=14,
            ),
        )
    )
    text = "\n".join(_lines(panel, width=160, height=80))
    assert "RTX 5060 Ti" in text
    assert "NVIDIA GeF" not in text
    assert "DeepSeek-V4.1-Flash-1017" in text
    assert "105/121G" in text
    # Latency row labels the TP2 pair by its group (`双 SPARK TP2`), not just rank 0 `spark-a`.
    assert "双 SPARK TP2" in text
    assert "◈ spark-a        0rps" not in text


def test_cart_throughput_tracks_per_vram_tp_and_overall_tps() -> None:
    """TENSOR drawer shows per-VRAM tok/s (5060 Ti + each Spark TP rank), TP combined avg, and overall Cart avg."""
    panel = _panel(
        devices=(
            _device(
                "NVIDIA GeForce RTX 5060 Ti",
                sm_pct=90,
                vram_used_gb=10.3,
                vram_total_gb=16,
                tps=48.2,
                avg_tps=44.6,
            ),
            _device(
                "hot-stuff-a",
                sm_pct=78,
                vram_used_gb=115.0,
                vram_total_gb=122,
                remote=True,
                group="GB10 TP2",
                tp_rank="r0",
                tps=31.4,
                avg_tps=29.0,
            ),
            _device(
                "stud-muffin",
                sm_pct=76,
                vram_used_gb=114.0,
                vram_total_gb=122,
                remote=True,
                group="GB10 TP2",
                tp_rank="r1",
                tps=31.4,
                avg_tps=29.0,
            ),
        ),
        cart_sparks_tps=62.8,
        cart_sparks_avg_tps=58.0,
        cart_sparks_prefill_tps=1240.0,
        cart_sparks_decode_tps=62.8,
        cart_sparks_e2e_tps=146.0,
        cart_sparks_tpot_ms=15.9,
        cart_sparks_in_tok=48200,
        cart_sparks_out_tok=2100,
        cart_local_tps=48.2,
        cart_local_avg_tps=44.6,
        cart_local_prefill_tps=312.0,
        cart_local_decode_tps=48.2,
        cart_local_e2e_tps=64.0,
        cart_local_tpot_ms=20.7,
        cart_local_in_tok=12400,
        cart_local_out_tok=1800,
        cart_overall_tps=51.3,
        cart_overall_prefill_tps=842.0,
        cart_overall_decode_tps=51.6,
        cart_overall_e2e_tps=118.4,
        cart_overall_tpot_ms=19.4,
        cart_sparks_turns=4,
        cart_local_turns=9,
    )
    text = "\n".join(_lines(panel, width=160, height=110))
    assert "CART THROUGHPUT · tok/s" in text
    assert "115G + 114G = 229G TP" in text
    assert "48.2 t/s" in text
    assert "31.4 t/s" in text
    assert "118.4 t/s" in text
    assert "pp 1240" in text
    assert "pp 312" in text
    assert "pp 842" in text
    assert "tpot 15.9ms" in text
    assert "in 48.2k out 2.1k" in text
    assert "cart avg" in text
    assert "TP avg 58.0 t/s" in text
