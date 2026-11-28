"""Zero-dependency `pydantic-ai-pax` (and Code Puppy v1.0+) theme & plugin integration for `tanukura-tui`.

`tanukura-tui` has **0 required runtime dependencies**. This module works in two modes:

1. **Pure stdlib (no `pydantic-ai-pax` installed):**
   - `to_pax_palette(theme)`: converts any `BentoTheme` (built-in or custom) into the exact
     `SHADES` / `ROLES` / `_SLOTS` / `_BASIC` contract used by `pydantic_ai_pax.ui.rendering.theme`.
   - `apply_theme_to_pax(theme, theme_module=...)`: paints a `pydantic_ai_pax.ui.rendering.theme`
     module (or any compatible target) with a Tanukura craft theme.
   - `sync_theme_from_pax(theme_module=...)`: reads the currently active Pax / Code Puppy v1.0
     theme and activates a matching `BentoTheme` inside `tanukura-tui`.

2. **With `pydantic-ai-pax` installed (`pip install tanukura-tui[pax]`):**
   - `TanukuraTuiPlugin`: a native `pydantic_ai_pax.plugins.Plugin` exposing a Pax `SettingsMenu`
     (`look_style`, `theme`, `background_style`, `wave_animation`, `rain_intensity`) and optional
     host theme synchronization.
   - `PAX_PLUGIN_DECLARATION`: ready-to-register `{"id": "tanukura_tui", "factory": "tanukura_tui.pax:TanukuraTuiPlugin"}`.
"""

from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass
from typing import Any

from tanukura_tui.styles import DEFAULT_LOOK_STYLE_ID, LOOK_STYLES
from tanukura_tui.themes import (
    BUILTIN_THEMES,
    DEFAULT_BACKGROUND_ID,
    DEFAULT_THEME_ID,
    WAGARA_BACKGROUNDS,
    BentoTheme,
    build_custom_theme_from_dict,
    normalize_hex_color,
)
from tanukura_tui.ui import (
    DEFAULT_RAIN_INTENSITY,
    DEFAULT_WAVE_COUNT,
    SHIPPO_RAIN_LEVELS,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    STATUS_YELLOW,
    WAVE_COUNT_ORDER,
    get_active_background_id,
    get_active_look_id,
    get_active_theme,
    get_rain_intensity,
    get_wave_count,
    is_wave_animation_enabled,
    set_active_appearance,
    set_rain_intensity,
    set_wave_animation_enabled,
    set_wave_count,
)

PAX_PLUGIN_ID = "tanukura_tui"
PAX_PLUGIN_FACTORY = "tanukura_tui.pax:TanukuraTuiPlugin"
PAX_PLUGIN_DECLARATION: dict[str, str] = {
    "id": PAX_PLUGIN_ID,
    "factory": PAX_PLUGIN_FACTORY,
}


@dataclass(frozen=True)
class PaxShade:
    """Truecolor hex + 16-color ANSI slot & SGR code matching `pydantic_ai_pax.ui.rendering.theme`."""

    colour: str
    slot: int
    sgr: int


@dataclass(frozen=True)
class PaxThemeSpec:
    """Complete `pydantic_ai_pax.ui.rendering.theme` palette derived from a `BentoTheme`."""

    theme_id: str
    shades: dict[str, PaxShade]
    roles: dict[str, Any]
    slots: dict[str, int]
    basic_sgr: dict[str, int]


def is_pax_installed() -> bool:
    """Return `True` if `pydantic_ai_pax` is importable in the current Python environment."""
    try:
        return importlib.util.find_spec("pydantic_ai_pax") is not None
    except Exception:
        return False


def _resolve_bento_theme(theme: BentoTheme | str | None) -> BentoTheme:
    if isinstance(theme, BentoTheme):
        return theme
    if isinstance(theme, str):
        key = theme.strip().lower()
        if key in BUILTIN_THEMES:
            return BUILTIN_THEMES[key]
        valid = ", ".join(BUILTIN_THEMES.keys())
        raise ValueError(f"Unknown built-in theme {theme!r}. Choose from: {valid}")
    return get_active_theme()


def to_pax_palette(theme: BentoTheme | str | None = None) -> PaxThemeSpec:
    """Convert a `BentoTheme` into a `pydantic_ai_pax.ui.rendering.theme`-compatible palette."""
    thm = _resolve_bento_theme(theme)

    shades: dict[str, PaxShade] = {
        "LITHIUM": PaxShade(thm.primary, 12, 91),
        "CALCIUM": PaxShade(STATUS_RED, 1, 31),
        "PURPLE": PaxShade(thm.action, 5, 35),
        "AQUA": PaxShade(STATUS_GREEN, 2, 32),
        # 39 = terminal default foreground so plain menu text stays readable on light & dark terminals
        "SUGAR": PaxShade(thm.cream, 7, 39),
        "LIGHT_PURPLE": PaxShade(thm.secondary, 13, 95),
        "DARK_PURPLE": PaxShade(thm.canvas_grey, 0, 90),
        "GREY": PaxShade(STATUS_GREY, 8, 90),
        "ELEMENT_PURPLE": PaxShade(thm.canvas_mid, 8, 90),
        "AI_CYAN": PaxShade(thm.focus, 6, 36),
        "AI_YELLOW": PaxShade(STATUS_YELLOW, 3, 33),
    }

    roles: dict[str, Any] = {
        "ACCENT": f"bold {thm.primary}",
        "INFO": thm.focus,
        "SUCCESS": STATUS_GREEN,
        "WARNING": STATUS_YELLOW,
        "ERROR": STATUS_RED,
        "MUTED": STATUS_GREY,
        "THINKING": thm.action,
        "LOGO": f"bold {thm.primary}",
        "BANNER": (thm.primary, thm.secondary, thm.focus),
        "DIFF_ADDITION": "#0B1F0B",
        "DIFF_DELETION": "#390E1A",
    }

    slots = {s.colour: s.slot for s in shades.values()}
    basic_sgr = {s.colour: s.sgr for s in shades.values()}
    return PaxThemeSpec(
        theme_id=thm.id,
        shades=shades,
        roles=roles,
        slots=slots,
        basic_sgr=basic_sgr,
    )


def apply_theme_to_pax(
    theme: BentoTheme | str | None = None,
    *,
    theme_module: Any | None = None,
) -> PaxThemeSpec:
    """Apply a Tanukura `BentoTheme` onto `pydantic_ai_pax.ui.rendering.theme` (or a supplied module).

    Raises `ImportError` only if `theme_module` is omitted and `pydantic-ai-pax` is not installed.
    """
    spec = to_pax_palette(theme)
    mod = theme_module
    if mod is None:
        mod = importlib.import_module("pydantic_ai_pax.ui.rendering.theme")

    for name, shade in spec.shades.items():
        setattr(mod, name, shade.colour)
    for name, value in spec.roles.items():
        setattr(mod, name, value)
    if hasattr(mod, "_SLOTS"):
        mod._SLOTS = dict(spec.slots)
    if hasattr(mod, "_BASIC"):
        mod._BASIC = dict(spec.basic_sgr)
    return spec


def _extract_hex(raw: Any, fallback: str) -> str:
    if not isinstance(raw, str):
        return fallback
    for token in raw.split():
        if token.startswith("#") and len(token) in (4, 7):
            try:
                return normalize_hex_color(token)
            except ValueError:
                pass
    return fallback


def sync_theme_from_pax(
    *,
    theme_module: Any | None = None,
    activate: bool = True,
) -> BentoTheme:
    """Read the active `pydantic_ai_pax.ui.rendering.theme` and build (optionally activate) a `BentoTheme`."""
    mod = theme_module
    if mod is None:
        mod = importlib.import_module("pydantic_ai_pax.ui.rendering.theme")

    base = BUILTIN_THEMES[DEFAULT_THEME_ID]
    primary = _extract_hex(getattr(mod, "LITHIUM", None) or getattr(mod, "ACCENT", None), base.primary)
    cream = _extract_hex(getattr(mod, "SUGAR", None), base.cream)
    secondary = _extract_hex(getattr(mod, "LIGHT_PURPLE", None) or getattr(mod, "AI_YELLOW", None), base.secondary)
    focus = _extract_hex(getattr(mod, "AI_CYAN", None) or getattr(mod, "INFO", None), base.focus)
    action = _extract_hex(getattr(mod, "PURPLE", None) or getattr(mod, "THINKING", None), base.action)
    canvas_grey = _extract_hex(getattr(mod, "DARK_PURPLE", None), base.canvas_grey)

    synced = build_custom_theme_from_dict(
        "pax-host",
        {
            "name": "Pax Host Theme",
            "kanji": "宿主",
            "subtitle": "Synchronized from pydantic-ai-pax host theme",
            "lore": "Dynamically derived from the active pydantic-ai-pax / Code Puppy v1.0 palette.",
            "primary": primary,
            "cream": cream,
            "secondary": secondary,
            "focus": focus,
            "action": action,
            "canvas_grey": canvas_grey,
        },
    )
    if activate:
        set_active_appearance(theme=synced)
    return synced


# ---------------------------------------------------------------------------
# Native `pydantic-ai-pax` Plugin & SettingsMenu Source (Zero-Dep Safe)
# ---------------------------------------------------------------------------

_SETTING_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("look_style", "Look & Frame Style", "bento | urushi | wagara | shoji", DEFAULT_LOOK_STYLE_ID),
    ("theme", "Color Theme", "urushi-vermilion | kinpaku-gold | aizome-indigo | matcha-moss | yozakura-plum", DEFAULT_THEME_ID),
    ("background_style", "Wagara Background", "seigaiha | asanoha | shippo | kikko | kagome | muji", DEFAULT_BACKGROUND_ID),
    ("wave_animation", "Canvas Animation", "true | false", "true"),
    ("wave_count", "Seigaiha Wave Rows", "1 | 2 | 3 | 4 (or 0 for off)", str(DEFAULT_WAVE_COUNT)),
    ("rain_intensity", "Shippō Rain Intensity", "mist | sprinkles | shower | storm | downpour", DEFAULT_RAIN_INTENSITY),
)


def validate_pax_setting(key: str, raw: str) -> str | None:
    """Validate a `tanukura-tui` setting value for Pax's `SettingsMenu`; returns error message or `None`."""
    val = raw.strip().lower()
    if key == "look_style":
        return None if val in LOOK_STYLES else f"Expected one of: {', '.join(LOOK_STYLES)}"
    if key == "theme":
        return None if val in BUILTIN_THEMES else f"Expected one of: {', '.join(BUILTIN_THEMES)}"
    if key == "background_style":
        return None if val in WAGARA_BACKGROUNDS else f"Expected one of: {', '.join(WAGARA_BACKGROUNDS)}"
    if key == "wave_animation":
        return None if val in ("true", "false", "1", "0", "on", "off") else "Expected true or false"
    if key == "wave_count":
        return None if val in ("0", "1", "2", "3", "4", "off") else "Expected 1, 2, 3, 4 (or 0/off)"
    if key == "rain_intensity":
        return None if val in SHIPPO_RAIN_LEVELS else f"Expected one of: {', '.join(SHIPPO_RAIN_LEVELS)}"
    return f"Unknown setting: {key!r}"


def apply_pax_setting(key: str, raw: str, *, sync_host: bool = False) -> str:
    """Apply a validated setting live to `tanukura-tui` (and optionally sync to `pydantic-ai-pax`)."""
    val = raw.strip().lower()
    if key == "look_style":
        set_active_appearance(look_id=val)
        return f"Look style set to {LOOK_STYLES[val].name}."
    if key == "theme":
        thm = BUILTIN_THEMES[val]
        set_active_appearance(theme=thm)
        if sync_host and is_pax_installed():
            apply_theme_to_pax(thm)
        return f"Theme set to {thm.name}."
    if key == "background_style":
        set_active_appearance(background_id=val)
        return f"Wagara background set to {WAGARA_BACKGROUNDS[val].name}."
    if key == "wave_animation":
        enabled = val in ("true", "1", "on")
        set_wave_animation_enabled(enabled)
        return f"Canvas animation {'enabled' if enabled else 'disabled'}."
    if key == "wave_count":
        if val in ("0", "off"):
            set_wave_animation_enabled(False)
            return "Canvas animation disabled."
        cnt = set_wave_count(int(val))
        set_wave_animation_enabled(True)
        return f"Seigaiha wave rows set to {cnt} (random 0.5–8s intervals)."
    if key == "rain_intensity":
        set_rain_intensity(val)
        return f"Shippō rain intensity set to {SHIPPO_RAIN_LEVELS[val]['label']}."
    raise ValueError(f"Unknown setting: {key!r}")


class TanukuraTuiSettingsSource:
    """`pydantic_ai_pax.plugins.menus.SettingsMenu` source for configuring `tanukura-tui` inside Pax."""

    title = "Tanukura TUI"

    def __init__(self, host: Any = None, *, sync_host_theme: bool = True) -> None:
        self.host = host
        self.sync_host_theme = sync_host_theme

    def rows(self) -> tuple[Any, ...]:
        try:
            from pydantic_ai_pax.plugins.menus import FieldRow

            return tuple(
                FieldRow(key=k, label=lbl, description=desc, default=dflt)
                for k, lbl, desc, dflt in _SETTING_FIELDS
            )
        except ImportError:
            return tuple(
                {"key": k, "label": lbl, "description": desc, "default": dflt}
                for k, lbl, desc, dflt in _SETTING_FIELDS
            )

    def _row_key(self, row: Any) -> str:
        return str(row["key"] if isinstance(row, dict) else row.key)

    def current(self, row: Any) -> str:
        key = self._row_key(row)
        if key == "look_style":
            return get_active_look_id()
        if key == "theme":
            return get_active_theme().id
        if key == "background_style":
            return get_active_background_id()
        if key == "wave_animation":
            return "true" if is_wave_animation_enabled() else "false"
        if key == "wave_count":
            return str(get_wave_count())
        if key == "rain_intensity":
            return get_rain_intensity()
        return ""

    def problem(self, row: Any, text: str) -> str | None:
        return validate_pax_setting(self._row_key(row), text)

    def apply(self, row: Any, raw: str) -> str:
        return apply_pax_setting(self._row_key(row), raw, sync_host=self.sync_host_theme)

    def reset(self, row: Any) -> str:
        key = self._row_key(row)
        default_val = next((d for k, _, _, d in _SETTING_FIELDS if k == key), "")
        return apply_pax_setting(key, default_val, sync_host=self.sync_host_theme)


def create_pax_plugin_class() -> type[Any]:
    """Lazily construct the native `pydantic_ai_pax.plugins.Plugin` subclass when Pax is installed."""
    from pydantic import BaseModel, ConfigDict
    from pydantic_ai_pax.plugins import Plugin
    from pydantic_ai_pax.plugins.menus import SettingsMenu

    class TanukuraTuiPaxSettings(BaseModel):
        model_config = ConfigDict(extra="forbid", frozen=True)

        look_style: str = DEFAULT_LOOK_STYLE_ID
        theme: str = DEFAULT_THEME_ID
        background_style: str = DEFAULT_BACKGROUND_ID
        wave_animation: bool = True
        wave_count: int = DEFAULT_WAVE_COUNT
        rain_intensity: str = DEFAULT_RAIN_INTENSITY
        apply_theme_to_pax_host: bool = False

    class _TanukuraTuiPlugin(Plugin[TanukuraTuiPaxSettings, Any]):
        """Native `pydantic-ai-pax` plugin for `tanukura-tui` Look Modes, Craft Themes & Wagara Shaders."""

        def get_capabilities(self) -> tuple[Any, ...]:
            cfg = self.settings
            thm = BUILTIN_THEMES.get(cfg.theme, BUILTIN_THEMES[DEFAULT_THEME_ID])
            set_active_appearance(thm, cfg.background_style, cfg.look_style)
            set_wave_animation_enabled(cfg.wave_animation)
            if cfg.wave_count in WAVE_COUNT_ORDER:
                set_wave_count(cfg.wave_count)
            if cfg.rain_intensity in SHIPPO_RAIN_LEVELS:
                set_rain_intensity(cfg.rain_intensity)
            if cfg.apply_theme_to_pax_host:
                apply_theme_to_pax(thm)
            return ()

        def settings_menu(self) -> SettingsMenu:
            return SettingsMenu(
                source=TanukuraTuiSettingsSource(
                    self.host,
                    sync_host_theme=bool(self.settings.apply_theme_to_pax_host),
                )
            )

    _TanukuraTuiPlugin.__name__ = "TanukuraTuiPlugin"
    return _TanukuraTuiPlugin


def __getattr__(name: str) -> Any:
    if name == "TanukuraTuiPlugin":
        return create_pax_plugin_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
