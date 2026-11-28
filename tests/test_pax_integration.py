"""Tests for zero-dependency core and optional `pydantic-ai-pax` / Code Puppy v1.0 integration."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

from tanukura_tui import (
    BUILTIN_THEMES,
    PAX_PLUGIN_DECLARATION,
    ScreenContext,
    TanukuraTuiSettingsSource,
    TuiApp,
    TuiItem,
    TuiSection,
    apply_theme_to_pax,
    get_active_look_id,
    get_active_theme,
    get_wave_count,
    is_pax_installed,
    is_wave_animation_enabled,
    set_active_appearance,
    set_wave_animation_enabled,
    set_wave_count,
    sync_theme_from_pax,
    to_pax_palette,
)


def test_pax_theme_bridge_bidirectional_without_pax_installed() -> None:
    """Verify `to_pax_palette`, `apply_theme_to_pax`, and `sync_theme_from_pax` work with 0 dependencies."""
    assert isinstance(is_pax_installed(), bool)
    assert PAX_PLUGIN_DECLARATION == {
        "id": "tanukura_tui",
        "factory": "tanukura_tui.pax:TanukuraTuiPlugin",
    }

    expected_shades = {
        "LITHIUM",
        "CALCIUM",
        "PURPLE",
        "AQUA",
        "SUGAR",
        "LIGHT_PURPLE",
        "DARK_PURPLE",
        "GREY",
        "ELEMENT_PURPLE",
        "AI_CYAN",
        "AI_YELLOW",
    }
    expected_roles = {
        "ACCENT",
        "INFO",
        "SUCCESS",
        "WARNING",
        "ERROR",
        "MUTED",
        "THINKING",
        "LOGO",
        "BANNER",
        "DIFF_ADDITION",
        "DIFF_DELETION",
    }

    # 1. Every built-in Tanukura craft theme converts cleanly to a complete PaxThemeSpec
    for tid, thm in BUILTIN_THEMES.items():
        spec = to_pax_palette(tid)
        assert spec.theme_id == tid
        assert set(spec.shades.keys()) == expected_shades
        assert set(spec.roles.keys()) == expected_roles
        assert spec.shades["LITHIUM"].colour == thm.primary
        assert spec.shades["SUGAR"].colour == thm.cream
        assert spec.roles["BANNER"] == (thm.primary, thm.secondary, thm.focus)

    # 2. Apply Tanukura theme onto a simulated `pydantic_ai_pax.ui.rendering.theme` module
    fake_pax_theme = SimpleNamespace(_SLOTS={}, _BASIC={})
    apply_theme_to_pax("kinpaku-gold", theme_module=fake_pax_theme)
    gold = BUILTIN_THEMES["kinpaku-gold"]
    assert fake_pax_theme.LITHIUM == gold.primary
    assert fake_pax_theme.SUGAR == gold.cream
    assert fake_pax_theme.ACCENT == f"bold {gold.primary}"
    assert fake_pax_theme._SLOTS[gold.primary] == 12
    assert fake_pax_theme._BASIC[gold.cream] == 39

    # 3. Sync BACK from a Pax / Code Puppy v1.0 host theme into `tanukura-tui`
    try:
        fake_host = SimpleNamespace(
            LITHIUM="#0087FF",
            SUGAR="#F2EBDD",
            LIGHT_PURPLE="#CC55CC",
            AI_CYAN="#0097A7",
            PURPLE="#875FD7",
            DARK_PURPLE="#23232A",
        )
        synced = sync_theme_from_pax(theme_module=fake_host, activate=True)
        assert synced.id == "pax-host"
        assert synced.primary == "#0087FF"
        assert synced.focus == "#0097A7"
        assert get_active_theme().primary == "#0087FF"
    finally:
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_pax_settings_menu_source_and_async_app_run() -> None:
    """Verify Pax `SettingsMenu` source validation/apply/reset and `TuiApp.run_async()`."""
    src = TanukuraTuiSettingsSource(sync_host_theme=False)
    rows = src.rows()
    assert len(rows) == 6
    look_row = rows[0]
    wave_row = rows[4]

    try:
        assert src.problem(look_row, "urushi") is None
        assert src.problem(look_row, "invalid-look") is not None
        msg = src.apply(look_row, "urushi")
        assert "Urushi" in msg
        assert src.current(look_row) == "urushi"
        assert get_active_look_id() == "urushi"

        assert src.problem(wave_row, "4") is None
        assert src.problem(wave_row, "0") is None
        assert src.problem(wave_row, "5") is not None
        wave_msg = src.apply(wave_row, "4")
        assert "4" in wave_msg and get_wave_count() == 4
        src.apply(wave_row, "0")
        assert is_wave_animation_enabled() is False

        src.reset(look_row)
        src.reset(wave_row)
        assert get_active_look_id() == "bento"
        assert get_wave_count() == 2
        assert is_wave_animation_enabled() is True
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")

    # Verify `TuiApp.run_async()` executes cleanly inside an active asyncio event loop
    buf = io.StringIO()
    keys = iter([" ", "q"])
    app = TuiApp(
        "Async Pax Host Demo",
        initial_state={"flag": False},
        size=lambda: (120, 26),
        output=buf,
        key_source=lambda: next(keys),
    )

    @app.screen("main", root=True)
    def main_screen(ctx: ScreenContext) -> list[TuiSection]:
        return [
            TuiSection(
                "機能",
                "ASYNC",
                [
                    TuiItem(
                        "Toggle Flag",
                        toggle=bool(ctx.state["flag"]),
                        on_toggle=lambda c: c.state.__setitem__("flag", not c.state["flag"]),
                    )
                ],
            )
        ]

    res = asyncio.run(app.run_async())
    assert res["flag"] is True
