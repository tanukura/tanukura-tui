"""Comprehensive tests for the zero-dependency Command Center Dashboard framework in `tanukura-tui`."""

from __future__ import annotations

import io
import time

import pytest

from tanukura_tui import (
    BUILTIN_THEMES,
    DEFAULT_WAVE_COUNT,
    LOOK_STYLE_ORDER,
    SYNC_OUTPUT_OFF,
    SYNC_OUTPUT_ON,
    TANUKURA_TUI_FOOTER_LABEL,
    BentoMenuItem,
    BentoPager,
    BentoSection,
    BentoSectionMenu,
    BentoTextInput,
    BrailleCanvas,
    DashboardScheduler,
    DashboardSpec,
    DashboardView,
    DataTableTile,
    FrameDiffer,
    GaugeItem,
    GaugeTile,
    GridItemSpec,
    KpiItem,
    KpiTile,
    LogEntry,
    LogStreamTile,
    MetricBuffer,
    MetricStripTile,
    PollingSource,
    PushSource,
    RingBuffer,
    ScreenContext,
    SeigaihaWaveAnimator,
    SeverityRule,
    TableColumn,
    TerminalCapabilities,
    TileSpec,
    TimeSeriesTile,
    TopologyNode,
    TopologyTile,
    TuiApp,
    UnsafeGuardExpressionError,
    detect_terminal_capabilities,
    evaluate_guard,
    fg_hex,
    get_wave_animator,
    get_wave_count,
    is_wave_animation_enabled,
    render_meter_bar,
    render_series_chart,
    render_sparkline,
    render_wagara_canvas,
    set_active_appearance,
    set_active_capabilities,
    set_active_look_style,
    set_wave_animation_enabled,
    set_wave_count,
    solve_bento_grid,
    strip_ansi,
    visual_cell_width,
)
from tanukura_tui.demo import build_demo_app


@pytest.fixture(autouse=True)
def _reset_global_appearance():
    """Ensure every test starts and ends with clean default capabilities, theme, waves, and LookStyle."""
    set_active_capabilities(TerminalCapabilities())
    set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
    set_wave_animation_enabled(True)
    set_wave_count(DEFAULT_WAVE_COUNT)
    yield
    set_active_capabilities(TerminalCapabilities())
    set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
    set_wave_animation_enabled(True)
    set_wave_count(DEFAULT_WAVE_COUNT)


def test_terminal_capabilities_profiles_and_ascii_degradation() -> None:
    """Verify `NO_COLOR`, `TERM=dumb`, `ansi256`, `ansi16`, and ASCII border degradation."""
    dumb = detect_terminal_capabilities({"TERM": "dumb"})
    assert dumb.color_mode == "mono"
    assert dumb.glyph_mode == "ascii"
    assert dumb.unicode_borders is False
    assert dumb.sync_output is False

    no_col = detect_terminal_capabilities({"TERM": "xterm-256color", "NO_COLOR": "1", "LANG": "en_US.UTF-8"})
    assert no_col.color_mode == "mono"
    assert no_col.glyph_mode == "braille"

    c256 = detect_terminal_capabilities({"TERM": "xterm-256color", "LANG": "en_US.UTF-8"})
    assert c256.color_mode == "ansi256"

    ovr = detect_terminal_capabilities(
        {
            "TERM": "xterm-256color",
            "TANUKURA_COLOR_MODE": "16",
            "TANUKURA_GLYPH_MODE": "block",
            "TANUKURA_ASCII_BORDERS": "true",
        }
    )
    assert ovr.color_mode == "ansi16"
    assert ovr.glyph_mode == "block"
    assert ovr.unicode_borders is False

    set_active_capabilities(TerminalCapabilities(color_mode="ansi256"))
    assert fg_hex("#E03E26").startswith("\x1b[38;5;")

    set_active_capabilities(TerminalCapabilities(color_mode="ansi16"))
    assert fg_hex("#E03E26").startswith("\x1b[")

    set_active_capabilities(dumb)
    assert fg_hex("#E03E26") == ""
    demo = build_demo_app(start_in_dashboard=True, capabilities=dumb)
    snap = demo.render_snapshot("command_center", cols=120, rows=30, plain=True)
    assert len(snap) == 30
    assert any("+-" in ln for ln in snap)
    # Zero Unicode Braille characters when `glyph_mode="ascii"`
    assert not any(0x2800 <= ord(ch) <= 0x28FF for ln in snap for ch in ln)


def test_frame_differ_emits_only_dirty_rows_with_synchronized_output() -> None:
    """Verify `FrameDiffer` writes full frame once, 0 rows when clean, and only dirty rows on update."""
    differ = FrameDiffer()
    buf = io.StringIO()
    f1 = ["row-1", "row-2", "row-3"]
    assert differ.write_frame(buf, f1, sync=True) == 3
    first_out = buf.getvalue()
    assert first_out.startswith(SYNC_OUTPUT_ON) and first_out.endswith(SYNC_OUTPUT_OFF)

    # Identical frame writes 0 bytes
    buf2 = io.StringIO()
    assert differ.write_frame(buf2, list(f1), sync=True) == 0
    assert buf2.getvalue() == ""

    # Single changed row emits only `\x1b[2;1H...`
    buf3 = io.StringIO()
    f2 = ["row-1", "row-2-mutated", "row-3"]
    assert differ.write_frame(buf3, f2, sync=True) == 1
    diff_out = buf3.getvalue()
    assert "\x1b[2;1Hrow-2-mutated" in diff_out
    assert "row-1" not in diff_out
    assert "row-3" not in diff_out


def test_braille_canvas_and_sparkline_chart_meter_fallbacks() -> None:
    """Verify `BrailleCanvas` subpixel plotting and exact cell widths across `braille`, `block`, and `ascii`."""
    canvas = BrailleCanvas(16, 4)
    lo, hi = canvas.plot_series([10, 25, 40, 18, 55, 30], fill=True, warn_above=35, crit_above=50)
    assert lo == 10.0 and hi == 55.0
    rows = canvas.render_rows()
    assert len(rows) == 4
    assert {visual_cell_width(r) for r in rows} == {16}

    series = [5.0, 12.0, 28.0, 19.0, 42.0, 36.0, 50.0, 22.0]
    for mode in ("braille", "block", "ascii"):
        sp = render_sparkline(series, 12, glyph_mode=mode)
        assert visual_cell_width(sp) == 12

        ch_rows = render_series_chart(series, 20, 5, glyph_mode=mode, warn_above=30.0, crit_above=45.0)
        assert len(ch_rows) == 5
        assert {visual_cell_width(r) for r in ch_rows} == {20}

        bar = render_meter_bar(0.68, 18, glyph_mode=mode, role="warning")
        assert visual_cell_width(bar) == 18


def test_a_standalone_wagara_canvas_block_fills_the_rows_with_no_frame() -> None:
    """The drawer has no frame to paint into, so it asks for the canvas as a block of its own."""
    braille = {chr(code) for code in range(0x2800, 0x2900)}
    try:
        set_active_capabilities(TerminalCapabilities(glyph_mode="braille"))
        set_active_appearance(background_id="seigaiha")
        rows = render_wagara_canvas(40, 6)
        assert len(rows) == 6
        assert {visual_cell_width(row) for row in rows} == {40}
        assert any(set(strip_ansi(row)) & braille for row in rows)
        assert render_wagara_canvas(40, 0) == []

        # `muji` is the blank canvas: there is nothing to draw, so the block stays empty.
        set_active_appearance(background_id="muji")
        assert [strip_ansi(row) for row in render_wagara_canvas(40, 3)] == ["", "", ""]

        # An ASCII terminal gets blank rows instead of braille it cannot print.
        set_active_appearance(background_id="seigaiha")
        set_active_capabilities(TerminalCapabilities(glyph_mode="ascii"))
        assert [strip_ansi(row) for row in render_wagara_canvas(20, 2)] == ["", ""]
    finally:
        set_active_appearance(background_id="seigaiha")
        set_active_capabilities(TerminalCapabilities())


def test_datasource_ringbuffer_error_isolation_and_scheduler() -> None:
    """Verify `RingBuffer`, `MetricBuffer`, `PushSource`, and `PollingSource` error retention."""
    rb: RingBuffer[str] = RingBuffer(maxlen=3, initial=["a", "b"])
    rb.append("c")
    rb.append("d")
    items, rev = rb.snapshot()
    assert items == ("b", "c", "d")
    assert rev >= 3

    mb = MetricBuffer(maxlen=5, initial=[10.0, 20.0])
    mb.record(35.0)
    st = mb.stats()
    assert st.latest == 35.0
    assert st.previous == 20.0
    assert st.delta == 15.0
    assert st.minimum == 10.0 and st.maximum == 35.0

    should_fail = {"flag": False}

    def _probe() -> dict[str, int]:
        if should_fail["flag"]:
            raise ConnectionError("port 8760 unreachable")
        return {"online": 4}

    poll = PollingSource("peers", _probe, interval_s=0.2)
    s_ok = poll.poll_now()
    assert s_ok.status == "ok" and s_ok.value == {"online": 4}

    # Failing poll preserves last-known-good value while marking status='error'
    should_fail["flag"] = True
    s_err = poll.poll_now()
    assert s_err.status == "error"
    assert s_err.value == {"online": 4}
    assert "ConnectionError" in (s_err.error or "")

    push = PushSource("events", initial=["boot"])
    sched = DashboardScheduler([poll, push])
    push.publish(["boot", "ready"])
    assert sched.consume_wakeup() is True
    assert push.snapshot().value == ["boot", "ready"]


def test_safe_ast_guard_evaluator_and_security_rejections() -> None:
    """Verify safe AST expressions evaluate accurately and reject `Call`, `Attribute`, `Pow`, dunders, etc."""
    ctx = {"cpu": 87.5, "status": "online", "meta": {"queue": 42}, "tags": ["prod", "canary"]}
    assert evaluate_guard("cpu > 80 and status == 'online'", ctx) is True
    assert evaluate_guard("meta['queue'] >= 50 or 'canary' in tags", ctx) is True
    assert evaluate_guard("missing_key > 10", ctx) is False

    rule = SeverityRule(warn_if="cpu >= 75", error_if="cpu >= 95", ok_if="cpu < 75")
    assert rule.evaluate({"cpu": 82}) == "warning"
    assert rule.evaluate({"cpu": 98}) == "error"
    assert rule.evaluate({"cpu": 40}) == "ok"

    for malicious in (
        "__import__('os').system('echo nope')",
        "status.upper() == 'ONLINE'",
        "2 ** 64 > 1",
        "(lambda x: x)(1) == 1",
        "[x for x in tags]",
        "__builtins__",
    ):
        with pytest.raises(UnsafeGuardExpressionError):
            evaluate_guard(malicious, ctx)


def test_responsive_bento_grid_and_four_look_styles_snapshot() -> None:
    """Verify 12-col wide, medium, narrow & zoom layout breakpoints and all 4 Look Styles."""
    specs = [
        GridItemSpec("kpis", col_span=12, min_height=4, flex_height=0, focusable=False),
        GridItemSpec("chart", col_span=7, min_height=8, flex_height=1),
        GridItemSpec("gauges", col_span=5, min_height=8, flex_height=1),
        GridItemSpec("table", col_span=7, min_height=8, flex_height=1),
        GridItemSpec("logs", col_span=5, min_height=8, flex_height=1),
    ]

    wide = solve_bento_grid(specs, 144, 32)
    assert wide.mode == "wide"
    assert wide.rects["chart"].y == wide.rects["gauges"].y
    assert wide.rects["chart"].x + wide.rects["chart"].width < wide.rects["gauges"].x

    med = solve_bento_grid(specs, 92, 32)
    assert med.mode == "medium"

    nar = solve_bento_grid(specs, 68, 22, focused_id="logs")
    assert nar.mode == "narrow"
    assert any(r.id == "logs" for r in nar.visible_rects)

    zoom = solve_bento_grid(specs, 144, 32, zoomed_id="table")
    assert zoom.mode == "zoom"
    assert len(zoom.visible_rects) == 1 and zoom.visible_rects[0].id == "table"

    app = build_demo_app(start_in_dashboard=True)
    for look_id in LOOK_STYLE_ORDER:
        set_active_look_style(look_id)
        frame = app.render_snapshot("command_center", cols=148, rows=34)
        assert len(frame) == 34
        assert visual_cell_width(frame[0]) <= 147
        assert {visual_cell_width(ln) for ln in frame[1:]} == {147}
        assert strip_ansi(frame[-1]).endswith(TANUKURA_TUI_FOOTER_LABEL)


def test_unified_tui_app_dashboard_navigation_confirm_dry_run_and_actions() -> None:
    """Drive full interactive flow: menu -> dashboard -> Tab -> Space -> confirm + dry-run -> zoom -> view 2 -> back."""
    buf = io.StringIO()
    keys = iter(
        [
            "tab",        # Focus second section ("DOJO COMMAND CENTER & WORKFLOWS") on main screen
            "enter",      # Select first item: "Open Samuri-Ronin-v1.0 TP=2 Command Center..."
            "tab",        # Focus moves from `decode_chart` -> `prefill_chart`
            "tab",        # Focus moves from `prefill_chart` -> `fleet` (2x DGX Spark table)
            " ",          # Space toggles dgx-spark-01 -> standby
            "down",       # Move cursor to dgx-spark-02 (status='warning', 121.6/128G)
            "x",          # Trigger `reclaim_spark` action -> opens BentoConfirmModal!
            "d",          # Run dry-run preview inside confirm modal!
            "y",          # Confirm action -> executes reclaim & increments `restarts`!
            "b",          # Fire a 128k Katana Prompt Burst on Samuri-Ronin-v1.0!
            "z",          # Zoom `fleet` tile full-screen
            "escape",     # Unzoom `fleet` tile (stays on dashboard!)
            "2",          # Switch to View 2 (`Vault & Fabric`)
            "p",          # Pause live scheduler
            "escape",     # Pop back to `main` workflow screen!
            "q",          # Exit `TuiApp` cleanly!
        ]
    )

    app = build_demo_app(
        size=lambda: (148, 36),
        output=buf,
        key_source=lambda: next(keys),
    )
    final_state = app.run()
    rendered_plain = strip_ansi(buf.getvalue())

    assert final_state["restarts"] == 1
    assert "Dry-Run Preview" in rendered_plain
    assert "Drain & cap leaked host daemons on dgx-spark-02" in rendered_plain
    assert "[ZOOM]" in rendered_plain
    assert "CLUSTER TOPOLOGY MATRIX" in rendered_plain
    assert "[⏸ PAUSED]" in rendered_plain


def test_all_five_widgets_standalone_composition_and_render_speed() -> None:
    """Verify `KpiTile` and cached dashboard frame rendering stay well under budget."""
    app = TuiApp("Perf Check")
    hist = MetricBuffer(30, [10.0, 20.0, 15.0, 30.0])

    @app.dashboard("perf", root=True)
    def _perf(_ctx: ScreenContext) -> DashboardSpec:
        return DashboardSpec(
            views=[
                DashboardView(
                    "Main",
                    tiles=[
                        TileSpec("k1", KpiTile("Requests", KpiItem("RPS", 512, "/s", delta=24, history=hist)), col_span=4, min_height=5),
                        TileSpec("k2", MetricStripTile("Strip", [KpiItem("A", 1), KpiItem("B", 2)]), col_span=8, min_height=5),
                        TileSpec("ts", TimeSeriesTile("Series", hist, unit="ms"), col_span=6, min_height=8),
                        TileSpec("gg", GaugeTile("Meters", [GaugeItem("RAM", 62, 100, "%")]), col_span=6, min_height=8),
                        TileSpec("tb", DataTableTile("Rows", [TableColumn("k", "KEY")], [{"k": "alpha"}]), col_span=4, min_height=7),
                        TileSpec("lg", LogStreamTile("Logs", [LogEntry("01:00", "INFO", "sys", "ok")]), col_span=4, min_height=7),
                        TileSpec("tp", TopologyTile("Nodes", [TopologyNode("n1", "node-1", "ok", "4ms")]), col_span=4, min_height=7),
                    ],
                )
            ]
        )

    t0 = time.perf_counter()
    snap = app.render_snapshot("perf", cols=140, rows=32, plain=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(snap) == 32
    assert any("Requests" in ln for ln in snap)
    assert any("node-1" in ln for ln in snap)
    assert elapsed_ms < 250.0


def test_multi_row_seigaiha_waves_and_submenu_animation_continuity() -> None:
    """Verify 1..4 (default 2) Seigaiha random wave rows @ 0.5–8.0s with zero row overlap & sub-menu continuity."""
    assert DEFAULT_WAVE_COUNT == 2
    assert get_wave_count() == 2

    for n in (1, 3, 4, 2):
        assert set_wave_count(n) == n
        assert get_wave_count() == n

    # Setting 0 turns wave animation off while preserving configured row count
    set_wave_count(0)
    assert is_wave_animation_enabled() is False
    set_wave_animation_enabled(True)
    set_wave_count(2)

    for bad in (-1, 5, 99):
        with pytest.raises(ValueError):
            set_wave_count(bad)

    # Simulate 4-slot Seigaiha animator: staggered starts, 0.5s..8.0s intervals, NEVER overlapping unfinished rows
    anim = SeigaihaWaveAnimator(seed=123, wave_count=4)
    assert anim.PAUSE_MIN_SEC == 0.5
    assert anim.PAUSE_MAX_SEC == 8.0

    t = 100.0
    anim.advance(t, 120, 36, style_id="seigaiha")
    assert len(anim.active_horizons) == 1
    for waiting_slot in anim._seigaiha_slots[1:]:
        assert waiting_slot["horizon"] is None
        delay = float(waiting_slot["next_start_ts"]) - t
        assert 0.5 <= delay <= 8.0

    max_concurrent = 1
    observed_delays: list[float] = []
    for _ in range(140):
        prev_horizons = [s["horizon"] for s in anim._seigaiha_slots]
        t += 0.25
        anim.advance(t, 120, 36, style_id="seigaiha")
        horizons = anim.active_horizons
        assert len(horizons) <= 4
        # Invariant: NEVER two active waves on the same unfinished row!
        assert len(horizons) == len(set(horizons))
        max_concurrent = max(max_concurrent, len(horizons))

        for prev_h, slot in zip(prev_horizons, anim._seigaiha_slots, strict=True):
            if prev_h is not None and slot["horizon"] is None:
                pause_s = float(slot["next_start_ts"]) - t
                assert 0.5 <= pause_s <= 8.0
                observed_delays.append(pause_s)

    assert max_concurrent >= 2
    assert len(observed_delays) >= 3

    # Verify sub-menu continuity: wave animation keeps gliding across BentoSectionMenu -> BentoPager -> BentoTextInput!
    gw = get_wave_animator()
    gw.reset(seed=77)
    set_wave_animation_enabled(True)
    set_wave_count(2)

    sim_clock = {"t": 500.0}
    root_keys = iter(["enter"])
    root_menu = BentoSectionMenu(
        "Root Menu",
        [BentoSection("機能", "MAIN", [BentoMenuItem("Open Sub-Menu", value="go")])],
        footer_fn=lambda _it, _s, _el: "footer",
        output=io.StringIO(),
        size=lambda: (120, 30),
        clock=lambda: sim_clock["t"],
        key_source=lambda: next(root_keys),
    )
    root_menu.run()
    assert len(gw.active_horizons) >= 1
    h0 = gw.active_horizons[0]
    front_after_root = gw.front_x

    # Enter BentoPager sub-menu: two idle poll ticks ("") advance clock without any key press, then "q" exits
    pager_events = iter(["", "", "q"])

    def _pager_keys() -> str:
        ev = next(pager_events)
        if ev == "":
            sim_clock["t"] += 0.20
        return ev

    pager_buf = io.StringIO()
    pager = BentoPager(
        "Spec Pager Sub-Menu",
        ["Line 1", "Line 2"],
        footer_fn=lambda _el, _j: "pager-footer",
        output=pager_buf,
        size=lambda: (120, 30),
        clock=lambda: sim_clock["t"],
        key_source=_pager_keys,
    )
    pager.run()
    assert h0 in gw.active_horizons
    front_after_pager = gw.front_x
    assert front_after_pager > front_after_root + 10.0

    # Enter BentoTextInput sub-menu: two more idle poll ticks ("") continue advancing the exact same wave!
    input_events = iter(["", "", "escape"])

    def _input_keys() -> str:
        ev = next(input_events)
        if ev == "":
            sim_clock["t"] += 0.20
        return ev

    text_in = BentoTextInput(
        "Prompt Sub-Menu",
        footer_fn=lambda _el: "input-footer",
        output=io.StringIO(),
        size=lambda: (120, 30),
        clock=lambda: sim_clock["t"],
        key_source=_input_keys,
    )
    text_in.run()
    assert h0 in gw.active_horizons
    assert gw.front_x > front_after_pager + 10.0
