"""Comprehensive test suite for the standalone `tanukura-tui` framework."""

from __future__ import annotations

import io
import json
from pathlib import Path

from tanukura_tui import (
    BUILTIN_THEMES,
    DEFAULT_LOOK_STYLE_ID,
    LOOK_STYLE_ORDER,
    LOOK_STYLES,
    TANUKURA_TUI_FOOTER_LABEL,
    TANUKURA_TUI_VERSION,
    WAGARA_BACKGROUNDS,
    ScreenContext,
    TuiApp,
    TuiCard,
    TuiItem,
    TuiSection,
    compose_framed_screen,
    compose_sticky_footer_row,
    format_cartridge_row_label,
    format_fixed_footer_bar,
    get_active_look_id,
    get_active_theme,
    join_two_columns,
    render_appearance_bento_card,
    render_section_container_box,
    set_active_appearance,
    set_active_look_style,
    set_footer_version_text,
    strip_ansi,
    truncate_ansi_cells,
    visual_cell_width,
)
from tanukura_tui.demo import build_demo_app


def test_sticky_right_footer_version_across_all_widths_and_screens() -> None:
    """Verify `Tanukura TUI v0.1.0` stays sticky on the right edge of the footer without clipping."""
    set_footer_version_text(TANUKURA_TUI_FOOTER_LABEL)
    set_active_look_style("bento")
    set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")

    assert TANUKURA_TUI_FOOTER_LABEL == f"Tanukura TUI v{TANUKURA_TUI_VERSION}"

    for cols in (190, 148, 112, 82):
        usable = cols - 1
        raw_bar = format_fixed_footer_bar(
            "Cartridge · Chroma Canon",
            {"tab", "move", "select", "toggle", "exit"},
        )
        pinned = compose_sticky_footer_row(raw_bar, usable)
        plain = strip_ansi(pinned)
        assert visual_cell_width(pinned) == usable
        assert plain.endswith(TANUKURA_TUI_FOOTER_LABEL)
        assert f"│ {TANUKURA_TUI_FOOTER_LABEL}" in plain

        merged, div_col = join_two_columns(["  Left row"], ["  Right row"], 36, usable, body_height=18)
        screen = compose_framed_screen(
            "狸 Tanukura TUI",
            merged,
            raw_bar,
            usable_cols=usable,
            rows_avail=22,
            divider_col=div_col,
        )
        footer_plain = strip_ansi(screen[-1])
        assert visual_cell_width(screen[-1]) == usable
        assert footer_plain.endswith(TANUKURA_TUI_FOOTER_LABEL)
        # Zero Braille background pattern leakage on header or sticky footer row
        assert not any(0x2800 <= ord(ch) <= 0x28FF for ch in footer_plain)
        assert not any(0x2800 <= ord(ch) <= 0x28FF for ch in strip_ansi(screen[0]))


def test_four_look_styles_orthogonal_to_themes_and_wagara() -> None:
    """Verify `bento`, `urushi`, `wagara`, and `shoji` transform frame/pill/rule geometry cleanly."""
    assert DEFAULT_LOOK_STYLE_ID == "bento"
    assert LOOK_STYLE_ORDER == ("bento", "urushi", "wagara", "shoji")

    expected_geometry = {
        "bento": ("╭", "╮", "╰", "╯", "┬", "┴", "│", "[● ON ]", "> "),
        "urushi": ("┏", "┓", "┗", "┛", "┳", "┻", "┃", "▐● ON ▌", "▸ "),
        "wagara": ("╔", "╗", "╚", "╝", "╦", "╩", "║", "{● ON }", "◆ "),
        "shoji": ("┌", "┐", "└", "┘", "┬", "┴", "┆", "(● ON )", "› "),
    }

    try:
        for look_id, (tl, tr, bl, br, top_t, bot_t, div_ch, on_pill, ptr) in expected_geometry.items():
            spec = set_active_look_style(look_id)
            assert spec.id == look_id == get_active_look_id()
            assert spec.pointer == ptr

            row_lbl = strip_ansi(format_cartridge_row_label("Edge Cache", "ok", brand_glyph=""))
            assert row_lbl.startswith(on_pill)

            active_box = render_section_container_box(
                "機能",
                "FEATURES",
                [f"{ptr}{row_lbl}"],
                outer_width=44,
                selected=True,
                truncate_fn=truncate_ansi_cells,
            )
            inactive_box = render_section_container_box(
                "操作",
                "WORKFLOWS",
                ["  ▸ Run"],
                outer_width=44,
                selected=False,
                truncate_fn=truncate_ansi_cells,
            )
            assert strip_ansi(active_box[0]).startswith(tl) and strip_ansi(active_box[0]).endswith(tr)
            assert strip_ansi(active_box[-1]).startswith(bl) and strip_ansi(active_box[-1]).endswith(br)
            assert {visual_cell_width(ln) for ln in active_box} == {44}
            assert {visual_cell_width(ln) for ln in inactive_box} == {44}

            # Compose full framed screen with Wagara canvas & verify zero Braille leakage inside any LookStyle box!
            right_card = TuiCard(
                heading="LOOK SPEC",
                title=spec.name,
                badge=spec.kanji,
                fields=[("Look ID", look_id), ("Divider", div_ch)],
                width=56,
            ).render().splitlines()
            usable = 147
            merged, div_col = join_two_columns(
                [f"    {ln}" for ln in [*active_box, "", *inactive_box]],
                right_card,
                52,
                usable,
                body_height=22,
            )
            framed = compose_framed_screen(
                "狸 Look Mode Verification",
                merged,
                "Footer",
                usable_cols=usable,
                rows_avail=26,
                divider_col=div_col,
            )
            r1 = strip_ansi(framed[1])
            r_bot = strip_ansi(framed[-2])
            assert top_t in r1 and bot_t in r_bot
            j_col = r1.index(top_t)
            assert r_bot.index(bot_t) == j_col

            # Check active container row has zero Braille inside its walls
            feat_row = next(strip_ansi(ln) for ln in framed if "Edge Cache" in strip_ansi(ln))
            l_wall = feat_row.index(spec.vert)
            r_wall = feat_row.index(spec.vert, l_wall + 1)
            interior = feat_row[l_wall + 1 : r_wall]
            assert not any(0x2800 <= ord(ch) <= 0x28FF for ch in interior)
            assert strip_ansi(framed[-1]).endswith(TANUKURA_TUI_FOOTER_LABEL)

            # 42-line Appearance Showcase Card also adapts its borders & pills to `look_spec`
            card42 = render_appearance_bento_card(
                BUILTIN_THEMES["kinpaku-gold"],
                WAGARA_BACKGROUNDS["kikko"],
                card_width=64,
                card_height=42,
                look_spec=spec,
                focus_mode="look",
            )
            assert len(card42) == 42
            assert {visual_cell_width(ln) for ln in card42} == {64}
            assert strip_ansi(card42[0]).startswith(f"{tl}{spec.horiz} 狸 TUI LOOK & FRAME CARD")
            assert strip_ansi(card42[0]).endswith(tr)
            assert strip_ansi(card42[-1]).startswith(bl) and strip_ansi(card42[-1]).endswith(br)
    finally:
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_declarative_tui_app_workflows_studio_and_persistence(tmp_path: Path) -> None:
    """Verify `TuiApp` screens, Space toggles, nested push/pop, prompt, checklist, pager, Studio & JSON save."""
    cfg_file = tmp_path / "my_app_tui.json"
    buf = io.StringIO()

    keys = iter(
        [
            " ",
            "tab",
            "shift-tab",
            "tab",
            "enter",
            "enter",
            *"v2.0",
            "enter",
            "down",
            "enter",
            " ",
            "s",
            "down",
            "enter",
            "j",
            "q",
            "escape",
            "t",
            "l",
            "escape",
            "q",
        ]
    )

    app = TuiApp(
        "Acme Control Plane",
        brand_glyph="⚙",
        config_path=cfg_file,
        initial_state={"fast_mode": False, "tag": "v1.0", "regions": ["us"]},
        size=lambda: (144, 30),
        output=buf,
        key_source=lambda: next(keys),
    )

    @app.screen("main", root=True)
    def main_screen(ctx: ScreenContext) -> list[TuiSection]:
        return [
            TuiSection(
                "機能",
                "FEATURES",
                [
                    TuiItem(
                        "Fast Mode",
                        toggle=bool(ctx.state["fast_mode"]),
                        on_toggle=lambda c: c.state.__setitem__("fast_mode", not c.state["fast_mode"]),
                        preview=TuiCard(heading="FEATURE", title="Fast Mode", badge="READY"),
                    )
                ],
            ),
            TuiSection(
                "操作",
                "WORKFLOWS",
                [
                    TuiItem(
                        "Open Release Wizard...",
                        on_select=lambda c: c.push("sub"),
                    )
                ],
            ),
        ]

    @app.screen("sub", title="Release Wizard")
    def sub_screen(ctx: ScreenContext) -> list[TuiSection]:
        def _update_regions(c: ScreenContext) -> None:
            picked = c.checklist(
                "Regions",
                [("us", "US", "East"), ("jp", "JP", "Tokyo")],
                initial_selected=c.state["regions"],
            )
            if picked is not None:
                c.state["regions"] = picked

        return [
            TuiSection(
                "手順",
                "STEPS",
                [
                    TuiItem(
                        f"Tag: {ctx.state['tag']}",
                        on_select=lambda c: c.state.__setitem__(
                            "tag", c.prompt("Release Tag", initial="") or c.state["tag"]
                        ),
                    ),
                    TuiItem("Pick Regions", on_select=_update_regions),
                    TuiItem(
                        "Inspect JSON",
                        on_select=lambda c: c.pager(
                            "Manifest",
                            json.dumps({"tag": c.state["tag"]}),
                            allow_json_toggle=True,
                        ),
                    ),
                ],
            )
        ]

    final_state = app.run()
    assert final_state["fast_mode"] is True
    assert final_state["tag"] == "v2.0"
    assert final_state["regions"] == []
    assert get_active_look_id() == "urushi"

    saved = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert saved["look_style"] == "urushi"
    assert TANUKURA_TUI_FOOTER_LABEL in strip_ansi(buf.getvalue())

    # Reset global look back to default `bento`
    set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
    assert get_active_theme().id == "urushi-vermilion"
    assert LOOK_STYLES[get_active_look_id()].id == "bento"


def test_standalone_demo_cli_app_runs_cleanly() -> None:
    """Verify `build_demo_app` from `tanukura_tui.demo` renders and toggles state cleanly."""
    buf = io.StringIO()
    keys = iter([" ", "q"])
    demo = build_demo_app(
        size=lambda: (148, 32),
        output=buf,
        key_source=lambda: next(keys),
    )
    st = demo.run()
    assert st["edge_cache"] is False
    assert TANUKURA_TUI_FOOTER_LABEL in strip_ansi(buf.getvalue())


class _ManualClock:
    """Deterministic monotonic clock the test advances by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, dt: float) -> None:
        self.now += dt


class _FakeAnimator:
    """Animator stub: `live` decides whether the Wagara canvas wants frames."""

    def __init__(self, live: bool) -> None:
        self.live = live

    def needs_live_repaint(self, now: float, style_id: str | None = None) -> bool:
        return self.live


class _FakePoller:
    """Key poller stub that burns its timeout on the fake clock and yields `""` until the deadline."""

    is_custom = False

    def __init__(self, clock: _ManualClock, stop_at: float) -> None:
        self._clock = clock
        self._stop_at = stop_at
        self.timeouts: list[float] = []

    def poll(self, timeout: float) -> str:
        self.timeouts.append(timeout)
        self._clock.advance(timeout)
        return "q" if self._clock.now >= self._stop_at else ""


def test_wait_for_key_paces_live_frames_on_the_clock(monkeypatch) -> None:
    """Live Wagara frames must follow the wall clock, not the length of the key poll."""
    import tanukura_tui.engine as engine

    monkeypatch.setattr(engine, "get_wave_animator", lambda: _FakeAnimator(True))
    clock = _ManualClock()
    poller = _FakePoller(clock, stop_at=1.0)
    paints: list[float] = []

    key = engine.wait_for_key(
        poller,
        clock=clock,
        size=lambda: (120, 30),
        footer=lambda: "footer",
        repaint=lambda: paints.append(clock.now),
        reset_frame=lambda: None,
        pacer=engine.LiveFramePacer(clock),
    )

    assert key == "q"
    # Short poll slices, never one long block that would starve the canvas.
    assert poller.timeouts
    assert all(t <= engine.ANIM_FRAME_S + 1e-9 for t in poller.timeouts)
    # ~30 fps across the simulated second, with evenly spaced frames.
    assert 28 <= len(paints) <= 32
    gaps = [b - a for a, b in zip(paints, paints[1:], strict=False)]
    assert gaps and all(0.0 < gap <= engine.ANIM_FRAME_S + 1e-9 for gap in gaps)


def test_wait_for_key_idles_without_repainting(monkeypatch) -> None:
    """A calm canvas must not repaint on every poll, and the poll may block for the full idle budget."""
    import tanukura_tui.engine as engine

    monkeypatch.setattr(engine, "get_wave_animator", lambda: _FakeAnimator(False))
    clock = _ManualClock()
    poller = _FakePoller(clock, stop_at=0.3)
    paints: list[float] = []

    key = engine.wait_for_key(
        poller,
        clock=clock,
        size=lambda: (120, 30),
        footer=lambda: "footer",
        repaint=lambda: paints.append(clock.now),
        reset_frame=lambda: None,
        pacer=engine.LiveFramePacer(clock),
    )

    assert key == "q"
    assert all(t == engine.DEFAULT_POLL_S for t in poller.timeouts)
    assert paints == []


def test_wait_for_key_repaints_on_resize(monkeypatch) -> None:
    """A terminal resize still forces an immediate frame reset + repaint between canvas frames."""
    import tanukura_tui.engine as engine

    monkeypatch.setattr(engine, "get_wave_animator", lambda: _FakeAnimator(False))
    clock = _ManualClock()
    poller = _FakePoller(clock, stop_at=0.25)
    events: list[str] = []

    def size() -> tuple[int, int]:
        return (100, 30) if clock() >= 0.15 else (120, 30)

    key = engine.wait_for_key(
        poller,
        clock=clock,
        size=size,
        footer=lambda: "footer",
        repaint=lambda: events.append(f"paint@{clock.now:.2f}"),
        reset_frame=lambda: events.append(f"reset@{clock.now:.2f}"),
        pacer=engine.LiveFramePacer(clock),
    )

    assert key == "q"
    assert events == ["reset@0.16", "paint@0.16"], events

