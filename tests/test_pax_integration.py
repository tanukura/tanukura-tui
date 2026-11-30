"""Tests for zero-dependency core and optional `pydantic-ai-pax` / Code Puppy v1.0 integration."""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tanukura_tui import (
    BUILTIN_THEMES,
    PAX_PLUGIN_DECLARATION,
    ScreenContext,
    TanukuraTuiSettingsSource,
    TuiApp,
    TuiItem,
    TuiSection,
    apply_banner_to_pax,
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
        assert spec.roles["BANNER"] == (thm.primary, thm.cream, thm.primary)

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


def test_pax_settings_source_choices_and_wave_count_zero_roundtrip() -> None:
    """WA-07: Every `TanukuraTuiSettingsSource` row exposes >1 choices, allow_custom=False, and `0` wave_count."""
    src = TanukuraTuiSettingsSource(sync_host_theme=False)
    rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}
    expected_choices = {
        "look_style": ("bento", "urushi", "wagara", "shoji"),
        "theme": tuple(BUILTIN_THEMES.keys()),
        "background_style": ("seigaiha", "asanoha", "shippo", "kikko", "kagome", "muji"),
        "wave_animation": ("true", "false"),
        "wave_count": ("0", "1", "2", "3", "4"),
        "rain_intensity": ("mist", "sprinkles", "shower", "storm", "downpour"),
    }
    assert set(rows.keys()) == set(expected_choices.keys())
    for key, expected in expected_choices.items():
        row = rows[key]
        choices = tuple(row["choices"] if isinstance(row, dict) else row.choices)
        allow_custom = row["allow_custom"] if isinstance(row, dict) else row.allow_custom
        labels = row["choice_labels"] if isinstance(row, dict) else row.choice_labels
        assert choices == expected
        assert len(choices) > 1
        assert allow_custom is False
        assert set(labels.keys()) == set(expected)

    wave_row = rows["wave_count"]
    try:
        src.apply(wave_row, "0")
        assert is_wave_animation_enabled() is False
        assert src.current(wave_row) == "0"
        src.reset(wave_row)
        assert is_wave_animation_enabled() is True
        assert src.current(wave_row) == "2"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)


def test_pax_settings_source_loadout_persistence_and_corrupt_recovery(tmp_path: Path) -> None:
    """WA-07: `loadout.json` persists atomically while preserving unrelated keys & surviving corrupt JSON."""
    loadout_file = tmp_path / "bento" / "loadout.json"
    loadout_file.parent.mkdir(parents=True, exist_ok=True)
    loadout_file.write_text(
        json.dumps(
            {
                "enabled_cartridges": {"chroma-canon": True, "vm-vanguard": False},
                "custom_presets": {"focus": ["chroma-canon"]},
                "settings": {"startup_preset": "minimal"},
            }
        ),
        encoding="utf-8",
    )

    try:
        src = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}

        msg = src.apply(rows["theme"], "kinpaku-gold")
        assert isinstance(msg, str) and "Kinpaku" in msg
        msg_wave = src.apply(rows["wave_count"], "0")
        assert isinstance(msg_wave, str)

        persisted = json.loads(loadout_file.read_text(encoding="utf-8"))
        assert persisted["theme"] == "kinpaku-gold"
        assert persisted["settings"]["wave_count"] == 0
        assert persisted["settings"]["wave_animation"] is False
        # Unrelated keys preserved intact
        assert persisted["enabled_cartridges"] == {"chroma-canon": True, "vm-vanguard": False}
        assert persisted["custom_presets"] == {"focus": ["chroma-canon"]}
        assert persisted["settings"]["startup_preset"] == "minimal"

        # Reset active globals, then verify fresh TanukuraTuiSettingsSource reloads persisted loadout.json
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
        set_wave_animation_enabled(True)
        set_wave_count(2)

        fresh = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        assert fresh.current(rows["theme"]) == "kinpaku-gold"
        assert fresh.current(rows["wave_count"]) == "0"

        fresh.reset(rows["theme"])
        fresh.reset(rows["wave_count"])
        assert fresh.current(rows["theme"]) == "urushi-vermilion"
        assert fresh.current(rows["wave_count"]) == "2"

        # Corrupt JSON resilience
        loadout_file.write_text("{corrupt-json", encoding="utf-8")
        resilient = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        resilient.apply(rows["look_style"], "shoji")
        repaired = json.loads(loadout_file.read_text(encoding="utf-8"))
        assert repaired["look_style"] == "shoji"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_pax_settings_source_host_save_settings_and_extra_keys_safety(tmp_path: Path) -> None:
    """WA-07: `apply()`/`reset()` persist via `host.save_settings` without clobbering composite host keys."""
    saved_calls: list[dict[str, object]] = []

    class _MockHost:
        name = "tanukura_tui"

        def __init__(self, initial: dict[str, object]) -> None:
            self._settings = dict(initial)

        def save_settings(self, settings: object) -> None:
            data = settings.model_dump() if hasattr(settings, "model_dump") else dict(settings)  # type: ignore[arg-type]
            self._settings = dict(data)
            saved_calls.append(dict(data))

    loadout_file = tmp_path / "loadout.json"
    host = _MockHost({})
    try:
        src = TanukuraTuiSettingsSource(host=host, sync_host_theme=False, loadout_path=loadout_file)
        rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}
        src.apply(rows["theme"], "aizome-indigo")
        assert host._settings["theme"] == "aizome-indigo"
        assert saved_calls

        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
        reloaded = TanukuraTuiSettingsSource(host=host, sync_host_theme=False, loadout_path=loadout_file)
        assert reloaded.current(rows["theme"]) == "aizome-indigo"

        reloaded.reset(rows["theme"])
        assert reloaded.current(rows["theme"]) == "urushi-vermilion"

        # Composite host holding extra non-TUI keys (like TanukuraBentoPlugin) must not crash or lose extra keys
        composite_host = _MockHost({"active_preset": "coding", "theme": "matcha-moss"})
        comp_src = TanukuraTuiSettingsSource(host=composite_host, sync_host_theme=False, loadout_path=loadout_file)
        assert comp_src.current(rows["theme"]) == "matcha-moss"
        comp_src.apply(rows["look_style"], "wagara")
        assert composite_host._settings["active_preset"] == "coding"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_apply_banner_to_pax_paints_red_top_bottom_cream_middle(monkeypatch: pytest.MonkeyPatch) -> None:
    """The launch banner is Tanukura's branding: red top & bottom, cream in the middle."""
    fake_theme = ModuleType("pydantic_ai_pax.ui.rendering.theme")
    fake_splash = ModuleType("pydantic_ai_pax.ui.rendering.splash")
    old_banner = ("#E520E9", "#9B77FF", "#00FFEB")
    fake_theme.BANNER = old_banner  # type: ignore[attr-defined]
    fake_theme.LITHIUM = "#E520E9"  # type: ignore[attr-defined]
    fake_splash.BANNER = old_banner  # type: ignore[attr-defined]
    fake_splash.LITHIUM = "#E520E9"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pydantic_ai_pax.ui.rendering.theme", fake_theme)
    monkeypatch.setitem(sys.modules, "pydantic_ai_pax.ui.rendering.splash", fake_splash)

    thm = BUILTIN_THEMES["urushi-vermilion"]
    banner = apply_banner_to_pax(thm, theme_module=fake_theme)

    assert banner == (thm.primary, thm.cream, thm.primary)
    assert fake_theme.BANNER == banner
    # Modules that bound the constant themselves stay in sync, so the splash repaints too.
    assert fake_splash.BANNER == banner
    # Only the banner is claimed; the rest of the host palette is left alone.
    assert fake_theme.LITHIUM == "#E520E9"
    assert fake_splash.LITHIUM == "#E520E9"


def test_apply_theme_to_pax_propagates_across_sys_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    """WA-07: `apply_theme_to_pax()` updates pre-imported bindings in `pydantic_ai_pax.*` `sys.modules`."""
    old_lithium = "#111111"
    old_accent = "bold #111111"
    old_banner = ("#111111", "#222222", "#333333")

    fake_pkg = ModuleType("pydantic_ai_pax")
    fake_ui = ModuleType("pydantic_ai_pax.ui")
    fake_rend = ModuleType("pydantic_ai_pax.ui.rendering")
    fake_theme = ModuleType("pydantic_ai_pax.ui.rendering.theme")
    fake_splash = ModuleType("pydantic_ai_pax.ui.rendering.splash")
    fake_widgets = ModuleType("pydantic_ai_pax.ui.widgets")
    unrelated = ModuleType("unrelated_third_party_mod")

    fake_theme.LITHIUM = old_lithium  # type: ignore[attr-defined]
    fake_theme.ACCENT = old_accent  # type: ignore[attr-defined]
    fake_theme.BANNER = old_banner  # type: ignore[attr-defined]
    fake_theme._SLOTS = {old_lithium: 12}  # type: ignore[attr-defined]
    fake_theme._BASIC = {old_lithium: 91}  # type: ignore[attr-defined]

    fake_splash.LITHIUM = old_lithium  # type: ignore[attr-defined]
    fake_splash.BANNER = old_banner  # type: ignore[attr-defined]
    fake_widgets.ACCENT = old_accent  # type: ignore[attr-defined]
    unrelated.LITHIUM = old_lithium  # type: ignore[attr-defined]

    for name, mod in (
        ("pydantic_ai_pax", fake_pkg),
        ("pydantic_ai_pax.ui", fake_ui),
        ("pydantic_ai_pax.ui.rendering", fake_rend),
        ("pydantic_ai_pax.ui.rendering.theme", fake_theme),
        ("pydantic_ai_pax.ui.rendering.splash", fake_splash),
        ("pydantic_ai_pax.ui.widgets", fake_widgets),
        ("unrelated_third_party_mod", unrelated),
    ):
        monkeypatch.setitem(sys.modules, name, mod)

    spec = apply_theme_to_pax("aizome-indigo", theme_module=fake_theme)
    assert fake_theme.LITHIUM == spec.shades["LITHIUM"].colour
    assert fake_splash.LITHIUM == spec.shades["LITHIUM"].colour
    assert fake_splash.BANNER == spec.roles["BANNER"]
    assert fake_widgets.ACCENT == spec.roles["ACCENT"]
    # Non-pydantic_ai_pax modules remain untouched
    assert unrelated.LITHIUM == old_lithium


def test_pax_settings_source_composite_host_reload_preserves_updates(tmp_path: Path) -> None:
    """Challenge 1: Composite host `apply()`/`reset()` update `host._settings` and survive reload."""

    class _StrictLikeHost:
        name = "tanukura"

        def __init__(self, initial: dict[str, object]) -> None:
            self._settings: object = dict(initial)

        def save_settings(self, settings: object) -> None:
            if hasattr(settings, "model_dump"):
                dumped = settings.model_dump(mode="json", by_alias=True)  # type: ignore[attr-defined]
                type(settings).model_validate(dumped)  # type: ignore[attr-defined]
                self._settings = dict(dumped)
            else:
                self._settings = dict(settings)  # type: ignore[arg-type]

    loadout_file = tmp_path / "comp_loadout.json"
    comp_host = _StrictLikeHost(
        {
            "active_preset": "coding",
            "theme": "matcha-moss",
            "enabled_cartridges": {"chroma-canon": True},
        }
    )

    try:
        src = TanukuraTuiSettingsSource(host=comp_host, sync_host_theme=False, loadout_path=loadout_file)
        rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}
        assert src.current(rows["theme"]) == "matcha-moss"

        src.apply(rows["theme"], "kinpaku-gold")
        assert isinstance(comp_host._settings, dict)
        assert comp_host._settings["theme"] == "kinpaku-gold"
        assert comp_host._settings["active_preset"] == "coding"
        assert comp_host._settings["enabled_cartridges"] == {"chroma-canon": True}

        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
        reopened = TanukuraTuiSettingsSource(host=comp_host, sync_host_theme=False, loadout_path=loadout_file)
        assert reopened.current(rows["theme"]) == "kinpaku-gold"

        reopened.reset(rows["theme"])
        assert comp_host._settings["theme"] == "urushi-vermilion"
        assert comp_host._settings["active_preset"] == "coding"

        set_active_appearance(BUILTIN_THEMES["matcha-moss"], "seigaiha", "bento")
        reopened_after_reset = TanukuraTuiSettingsSource(
            host=comp_host, sync_host_theme=False, loadout_path=loadout_file
        )
        assert reopened_after_reset.current(rows["theme"]) == "urushi-vermilion"

        # Also cover composite BaseModel host._settings if pydantic is installed
        try:
            from pydantic import BaseModel, ConfigDict
        except ImportError:
            BaseModel = None  # type: ignore[assignment,misc]

        if BaseModel is not None:
            class _CompositeModel(BaseModel):
                model_config = ConfigDict(extra="allow", frozen=True)
                active_preset: str = "coding"
                theme: str = "matcha-moss"

            model_host = _StrictLikeHost({})
            model_host._settings = _CompositeModel(active_preset="coding", theme="matcha-moss")
            loadout_file_2 = tmp_path / "comp_model_loadout.json"
            msrc = TanukuraTuiSettingsSource(host=model_host, sync_host_theme=False, loadout_path=loadout_file_2)
            assert msrc.current(rows["theme"]) == "matcha-moss"
            msrc.apply(rows["theme"], "kinpaku-gold")
            assert isinstance(model_host._settings, dict)
            assert model_host._settings["theme"] == "kinpaku-gold"
            assert model_host._settings["active_preset"] == "coding"

            set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
            mreopened = TanukuraTuiSettingsSource(
                host=model_host, sync_host_theme=False, loadout_path=loadout_file_2
            )
            assert mreopened.current(rows["theme"]) == "kinpaku-gold"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_pax_settings_source_wave_count_zero_then_reset_wave_animation(tmp_path: Path) -> None:
    """Challenge 3: Enabling/resetting `wave_animation` after `wave_count="0"` restores wave_count and persists."""
    loadout_file = tmp_path / "wave_loadout.json"
    try:
        src = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}

        src.apply(rows["wave_count"], "0")
        assert src.current(rows["wave_count"]) == "0"
        assert src.current(rows["wave_animation"]) == "false"

        src.reset(rows["wave_animation"])
        assert is_wave_animation_enabled() is True
        assert get_wave_count() == 2
        assert src.current(rows["wave_animation"]) == "true"
        assert src.current(rows["wave_count"]) == "2"

        persisted = json.loads(loadout_file.read_text(encoding="utf-8"))
        assert persisted["settings"]["wave_animation"] is True
        assert persisted["settings"]["wave_count"] == 2

        set_wave_animation_enabled(False)
        reloaded = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        assert reloaded.current(rows["wave_animation"]) == "true"
        assert reloaded.current(rows["wave_count"]) == "2"

        # Enabling via apply("wave_animation", "true") after wave_count="0" also restores wave_count
        reloaded.apply(rows["wave_count"], "0")
        reloaded.apply(rows["wave_animation"], "true")
        set_wave_animation_enabled(False)
        reloaded2 = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=loadout_file)
        assert reloaded2.current(rows["wave_animation"]) == "true"
        assert reloaded2.current(rows["wave_count"]) == "2"

        # Stale wave_count=0 alongside explicit wave_animation=true in loadout.json keeps animation enabled
        stale_file = tmp_path / "stale_wave.json"
        stale_file.write_text(json.dumps({"settings": {"wave_count": 0, "wave_animation": True}}), encoding="utf-8")
        set_wave_animation_enabled(False)
        stale_src = TanukuraTuiSettingsSource(sync_host_theme=False, loadout_path=stale_file)
        assert stale_src.current(rows["wave_animation"]) == "true"
        assert get_wave_count() == 2
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)


def test_apply_theme_to_pax_shared_string_identity_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    """Challenge 4: Shared/interned strings on `AI_CYAN`/`AI_YELLOW` must not cross-clobber."""
    shared_amber = sys.intern("#FBBF24")
    old_accent = "bold #FF2A2A"

    fake_theme = ModuleType("pydantic_ai_pax.ui.rendering.theme")
    fake_consumer = ModuleType("pydantic_ai_pax.ui._probe_consumer")

    for mod in (fake_theme, fake_consumer):
        mod.AI_CYAN = shared_amber  # type: ignore[attr-defined]
        mod.AI_YELLOW = shared_amber  # type: ignore[attr-defined]
        mod.INFO = shared_amber  # type: ignore[attr-defined]
        mod.WARNING = shared_amber  # type: ignore[attr-defined]
        mod.ACCENT = old_accent  # type: ignore[attr-defined]

    fake_consumer._ALIAS_ACCENT = old_accent  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "pydantic_ai_pax.ui.rendering.theme", fake_theme)
    monkeypatch.setitem(sys.modules, "pydantic_ai_pax.ui._probe_consumer", fake_consumer)

    spec = apply_theme_to_pax("aizome-indigo", theme_module=fake_theme)
    assert fake_consumer.AI_CYAN == spec.shades["AI_CYAN"].colour
    assert fake_consumer.INFO == spec.roles["INFO"]
    assert fake_consumer.AI_YELLOW == "#FBBF24"
    assert fake_consumer.WARNING == "#FBBF24"
    assert fake_consumer._ALIAS_ACCENT == spec.roles["ACCENT"]


def test_pax_settings_source_strict_forbid_composite_second_edit_and_plugin_discovery(tmp_path: Path) -> None:
    """Challenge 1A: `extra="forbid"` BaseModel composite hosts stay valid across multi-edits and plugin discovery."""

    class _StrictModelBase:
        model_fields: dict[str, object] = {}
        _defaults: dict[str, object] = {}

        def __init__(self, **kwargs: object) -> None:
            data = dict(self._defaults)
            data.update(kwargs)
            missing = set(self.model_fields) - set(data)
            if missing:
                raise ValueError(f"Missing required fields: {sorted(missing)}")
            extra = set(data) - set(self.model_fields)
            if extra:
                raise ValueError(f"Extra inputs are not permitted: {sorted(extra)}")
            self._data = data

        def model_dump(self, *, mode: str = "python", by_alias: bool = False) -> dict[str, object]:
            del mode, by_alias
            return dict(self._data)

        @classmethod
        def model_validate(cls, data: dict[str, object]) -> _StrictModelBase:
            return cls(**data)

    class _StrictCompositeWithTheme(_StrictModelBase):
        model_fields = {"active_preset": object(), "theme": object()}
        _defaults = {"active_preset": "coding", "theme": "urushi-vermilion"}

    class _StrictCompositeNoTheme(_StrictModelBase):
        model_fields = {"active_preset": object()}
        _defaults = {"active_preset": "coding"}

    class _StrictCompositeWaveCountOnly(_StrictModelBase):
        model_fields = {"active_preset": object(), "wave_count": object()}
        _defaults = {"active_preset": "coding", "wave_count": 2}

    class _PaxLikeHost:
        name = "tanukura"

        def __init__(self, settings: object, plugins: object = None) -> None:
            self._settings = settings
            self.plugins = plugins

        def save_settings(self, settings: object) -> None:
            dumped = settings.model_dump(mode="json", by_alias=True)  # type: ignore[attr-defined]
            type(settings).model_validate(dumped)  # type: ignore[attr-defined]
            self._settings = dict(dumped)

        def settings(self, model: type[_StrictModelBase]) -> _StrictModelBase:
            assert isinstance(self._settings, dict)
            return model.model_validate(self._settings)

    try:
        # 1. c1c: BaseModel host converts to dict on edit 1 (theme), edit 2 (wave_animation) must NOT inject extra key
        lo1 = tmp_path / "strict_c1c.json"
        host1 = _PaxLikeHost(_StrictCompositeWithTheme(active_preset="coding", theme="matcha-moss"))
        src1 = TanukuraTuiSettingsSource(host=host1, sync_host_theme=False, loadout_path=lo1)
        rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src1.rows()}

        src1.apply(rows["theme"], "kinpaku-gold")
        assert isinstance(host1._settings, dict)
        src1.apply(rows["wave_animation"], "false")
        parsed1 = host1.settings(_StrictCompositeWithTheme)
        assert parsed1.model_dump()["theme"] == "kinpaku-gold"
        assert "wave_animation" not in host1._settings

        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
        set_wave_animation_enabled(True)
        reopen1 = TanukuraTuiSettingsSource(host=host1, sync_host_theme=False, loadout_path=lo1)
        assert reopen1.current(rows["theme"]) == "kinpaku-gold"
        assert reopen1.current(rows["wave_animation"]) == "false"

        # 2. c1d: BaseModel host without any TUI fields never injects TUI keys on edit 1 or edit 2
        lo2 = tmp_path / "strict_c1d.json"
        host2 = _PaxLikeHost(_StrictCompositeNoTheme(active_preset="coding"))
        src2 = TanukuraTuiSettingsSource(host=host2, sync_host_theme=False, loadout_path=lo2)
        src2.apply(rows["theme"], "aizome-indigo")
        src2.apply(rows["wave_animation"], "false")
        assert isinstance(host2._settings, _StrictCompositeNoTheme)
        assert host2._settings.model_dump() == {"active_preset": "coding"}

        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")
        set_wave_animation_enabled(True)
        reopen2 = TanukuraTuiSettingsSource(host=host2, sync_host_theme=False, loadout_path=lo2)
        assert reopen2.current(rows["theme"]) == "aizome-indigo"
        assert reopen2.current(rows["wave_animation"]) == "false"

        # 3. Partial-match updates (wave_count in model_fields, wave_animation not in model_fields)
        lo3 = tmp_path / "strict_partial.json"
        host3 = _PaxLikeHost(_StrictCompositeWaveCountOnly(active_preset="coding", wave_count=2))
        src3 = TanukuraTuiSettingsSource(host=host3, sync_host_theme=False, loadout_path=lo3)
        src3.apply(rows["wave_count"], "0")
        parsed3 = host3.settings(_StrictCompositeWaveCountOnly)
        assert parsed3.model_dump()["wave_count"] == 0
        assert "wave_animation" not in host3._settings

        # 4. c1f: SessionPlugins-like dict host discovers settings_type from host.plugins._loaded
        lo4 = tmp_path / "strict_c1f.json"
        fake_plugins = SimpleNamespace(
            _loaded={"tanukura": SimpleNamespace(plugin=SimpleNamespace(settings_type=_StrictCompositeWithTheme))}
        )
        host4 = _PaxLikeHost({"active_preset": "coding", "theme": "matcha-moss"}, plugins=fake_plugins)
        src4 = TanukuraTuiSettingsSource(host=host4, sync_host_theme=False, loadout_path=lo4)
        src4.apply(rows["wave_animation"], "false")
        assert host4._settings == {"active_preset": "coding", "theme": "matcha-moss"}
        parsed4 = host4.settings(_StrictCompositeWithTheme)
        assert parsed4.model_dump()["theme"] == "matcha-moss"
        src4.apply(rows["theme"], "kinpaku-gold")
        assert host4.settings(_StrictCompositeWithTheme).model_dump()["theme"] == "kinpaku-gold"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")


def test_pax_settings_source_reset_with_strict_required_and_custom_default_settings_model(tmp_path: Path) -> None:
    """Challenge 1B: `reset()` applies canonical TUI defaults instead of popping keys on custom `settings_model`."""

    class _StrictRequiredTheme:
        model_fields = {"active_preset": object(), "theme": object()}

        def __init__(self, **kwargs: object) -> None:
            if set(kwargs) != {"active_preset", "theme"}:
                raise ValueError(f"Invalid fields: {sorted(kwargs)}")
            self._data = dict(kwargs)

        def model_dump(self, *, mode: str = "python", by_alias: bool = False) -> dict[str, object]:
            del mode, by_alias
            return dict(self._data)

        @classmethod
        def model_validate(cls, data: dict[str, object]) -> _StrictRequiredTheme:
            return cls(**data)

    class _StrictCustomDefaultTheme:
        model_fields = {"active_preset": object(), "theme": object()}

        def __init__(self, *, active_preset: str = "coding", theme: str = "matcha-moss", **extra: object) -> None:
            if extra:
                raise ValueError(f"Extra inputs are not permitted: {sorted(extra)}")
            self._data = {"active_preset": active_preset, "theme": theme}

        def model_dump(self, *, mode: str = "python", by_alias: bool = False) -> dict[str, object]:
            del mode, by_alias
            return dict(self._data)

        @classmethod
        def model_validate(cls, data: dict[str, object]) -> _StrictCustomDefaultTheme:
            return cls(**data)

    class _StrictDictHost:
        name = "tanukura"

        def __init__(self, initial: dict[str, object]) -> None:
            self._settings = dict(initial)

        def save_settings(self, settings: object) -> None:
            dumped = settings.model_dump(mode="json", by_alias=True)  # type: ignore[attr-defined]
            type(settings).model_validate(dumped)  # type: ignore[attr-defined]
            self._settings = dict(dumped)

    try:
        for label, cls in (("required", _StrictRequiredTheme), ("custom_default", _StrictCustomDefaultTheme)):
            loadout_file = tmp_path / f"probe_c_{label}.json"
            host = _StrictDictHost({"active_preset": "coding", "theme": "kinpaku-gold"})
            src = TanukuraTuiSettingsSource(
                host=host,
                sync_host_theme=False,
                loadout_path=loadout_file,
                settings_model=cls,
            )
            rows = {r["key"] if isinstance(r, dict) else r.key: r for r in src.rows()}

            src.reset(rows["theme"])
            assert host._settings == {"active_preset": "coding", "theme": "urushi-vermilion"}

            set_active_appearance(BUILTIN_THEMES["matcha-moss"], "seigaiha", "bento")
            reopened = TanukuraTuiSettingsSource(
                host=host,
                sync_host_theme=False,
                loadout_path=loadout_file,
                settings_model=cls,
            )
            assert reopened.current(rows["theme"]) == "urushi-vermilion"

            # Resetting a non-model key (wave_animation) must not inject it into host._settings
            reopened.apply(rows["wave_animation"], "false")
            reopened.reset(rows["wave_animation"])
            assert "wave_animation" not in host._settings
            assert reopened.current(rows["wave_animation"]) == "true"
    finally:
        set_wave_animation_enabled(True)
        set_wave_count(2)
        set_active_appearance(BUILTIN_THEMES["urushi-vermilion"], "seigaiha", "bento")



