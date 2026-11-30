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
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tanukura_tui.styles import DEFAULT_LOOK_STYLE_ID, LOOK_STYLE_ORDER, LOOK_STYLES, resolve_look_style
from tanukura_tui.themes import (
    BUILTIN_THEMES,
    DEFAULT_BACKGROUND_ID,
    DEFAULT_THEME_ID,
    THEME_PRESETS,
    WAGARA_BACKGROUNDS,
    BentoTheme,
    build_custom_theme_from_dict,
    normalize_hex_color,
)
from tanukura_tui.ui import (
    DEFAULT_RAIN_INTENSITY,
    DEFAULT_WAVE_COUNT,
    RAIN_INTENSITY_ORDER,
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
        if key in THEME_PRESETS:
            return THEME_PRESETS[key]
        valid = ", ".join(THEME_PRESETS.keys())
        raise ValueError(f"Unknown theme {theme!r}. Choose from: {valid}")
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
        # Pax paints the launch banner top→middle→bottom in this order: hanko red, washi cream, red again.
        "BANNER": (thm.primary, thm.cream, thm.primary),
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


_SENTINEL = object()


def _propagate_pax_symbols(mod: Any, replacements: list[tuple[str, Any, Any]]) -> None:
    """Push `(name, old_value, new_value)` bindings onto every already-imported `pydantic_ai_pax.*` module.

    Modules that did `from pydantic_ai_pax.ui.rendering.theme import LITHIUM` hold their own binding, so
    both the name and the identity of the old value have to be rewritten for the repaint to take effect.
    """
    pax_modules = [
        module
        for module_name, module in list(sys.modules.items())
        if module is not None
        and module is not mod
        and (module_name == "pydantic_ai_pax" or module_name.startswith("pydantic_ai_pax."))
    ]
    valid_replacements = [
        (name, old, new)
        for name, old, new in replacements
        if old is not _SENTINEL and old is not None
    ]
    replacements_by_name = {name: (old, new) for name, old, new in valid_replacements}

    for module in pax_modules:
        attrs = dict(vars(module))
        # Pass 1: update matching symbol names first so shared/interned strings do not cross-clobber
        for key, value in attrs.items():
            entry = replacements_by_name.get(key)
            if entry is None:
                continue
            old, new = entry
            if value is old or (isinstance(old, str) and isinstance(value, str) and value == old):
                setattr(module, key, new)

        # Pass 2: identity fallback only for attributes whose names are not in replacements_by_name
        for key, value in attrs.items():
            if key in replacements_by_name:
                continue
            for _name, old, new in valid_replacements:
                if value is old:
                    setattr(module, key, new)
                    break


def apply_theme_to_pax(
    theme: BentoTheme | str | None = None,
    *,
    theme_module: Any | None = None,
) -> PaxThemeSpec:
    """Apply a Tanukura `BentoTheme` onto `pydantic_ai_pax.ui.rendering.theme` (or a supplied module).

    Propagates updated shade, role, and slot/SGR bindings across already-imported
    `pydantic_ai_pax.*` modules in `sys.modules` so modules that bound constants
    via `from pydantic_ai_pax.ui.rendering.theme import ...` stay synchronized.

    Raises `ImportError` only if `theme_module` is omitted and `pydantic-ai-pax` is not installed.
    """
    spec = to_pax_palette(theme)
    mod = theme_module
    if mod is None:
        mod = importlib.import_module("pydantic_ai_pax.ui.rendering.theme")

    replacements: list[tuple[str, Any, Any]] = []
    for name, shade in spec.shades.items():
        replacements.append((name, getattr(mod, name, _SENTINEL), shade.colour))
    for name, value in spec.roles.items():
        replacements.append((name, getattr(mod, name, _SENTINEL), value))

    for name, _old, new in replacements:
        setattr(mod, name, new)

    if hasattr(mod, "_SLOTS"):
        old_slots = getattr(mod, "_SLOTS", _SENTINEL)
        new_slots = dict(spec.slots)
        mod._SLOTS = new_slots
        if old_slots is not _SENTINEL:
            replacements.append(("_SLOTS", old_slots, new_slots))
    if hasattr(mod, "_BASIC"):
        old_basic = getattr(mod, "_BASIC", _SENTINEL)
        new_basic = dict(spec.basic_sgr)
        mod._BASIC = new_basic
        if old_basic is not _SENTINEL:
            replacements.append(("_BASIC", old_basic, new_basic))

    _propagate_pax_symbols(mod, replacements)
    return spec


def apply_banner_to_pax(
    theme: BentoTheme | str | None = None,
    *,
    theme_module: Any | None = None,
) -> tuple[str, str, str]:
    """Paint only Pax's launch banner — red top & bottom, cream in the middle — and leave the chrome alone.

    The banner is branding, so Tanukura claims it even when the rest of the host palette stays Pax's own.
    """
    thm = _resolve_bento_theme(theme)
    banner = (thm.primary, thm.cream, thm.primary)
    mod = theme_module
    if mod is None:
        mod = importlib.import_module("pydantic_ai_pax.ui.rendering.theme")
    old_banner = getattr(mod, "BANNER", _SENTINEL)
    mod.BANNER = banner
    _propagate_pax_symbols(mod, [("BANNER", old_banner, banner)])
    return banner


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

_TUI_SETTING_KEYS: tuple[str, ...] = tuple(field[0] for field in _SETTING_FIELDS)
_TOP_LEVEL_LOADOUT_KEYS: frozenset[str] = frozenset({"look_style", "theme", "background_style"})
_NESTED_LOADOUT_KEYS: frozenset[str] = frozenset({"wave_animation", "wave_count", "rain_intensity"})
_PAX_SETTINGS_MODEL: type[Any] | None = None
_COMPOSITE_SETTINGS_MODEL: type[Any] | None = None


def _get_pax_settings_model() -> type[Any] | None:
    global _PAX_SETTINGS_MODEL
    if _PAX_SETTINGS_MODEL is not None:
        return _PAX_SETTINGS_MODEL
    try:
        from pydantic import BaseModel, ConfigDict
    except ImportError:
        return None

    class TanukuraTuiPaxSettings(BaseModel):
        model_config = ConfigDict(extra="forbid", frozen=True)

        look_style: str = DEFAULT_LOOK_STYLE_ID
        theme: str = DEFAULT_THEME_ID
        background_style: str = DEFAULT_BACKGROUND_ID
        wave_animation: bool = True
        wave_count: int = DEFAULT_WAVE_COUNT
        rain_intensity: str = DEFAULT_RAIN_INTENSITY
        apply_theme_to_pax_host: bool = False

    _PAX_SETTINGS_MODEL = TanukuraTuiPaxSettings
    return TanukuraTuiPaxSettings


def _get_composite_settings_model() -> type[Any] | None:
    global _COMPOSITE_SETTINGS_MODEL
    if _COMPOSITE_SETTINGS_MODEL is not None:
        return _COMPOSITE_SETTINGS_MODEL
    try:
        from pydantic import BaseModel, ConfigDict
    except ImportError:
        return None

    class TanukuraCompositePaxSettings(BaseModel):
        model_config = ConfigDict(extra="allow", frozen=True)

    _COMPOSITE_SETTINGS_MODEL = TanukuraCompositePaxSettings
    return TanukuraCompositePaxSettings


def _get_bento_home() -> Path:
    override = os.environ.get("TANUKURA_BENTO_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        return base / "tanukura" / "bento"
    base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "tanukura" / "bento"


def _resolve_loadout_path(
    loadout_path: Path | str | None,
    persist_loadout: bool | None,
    host: Any,
) -> Path | None:
    if persist_loadout is False:
        return None
    if loadout_path is not None:
        return Path(loadout_path)
    explicit_env = os.environ.get("TANUKURA_TUI_LOADOUT_PATH", "").strip()
    if explicit_env:
        return Path(explicit_env).expanduser()
    bento_env = os.environ.get("TANUKURA_BENTO_HOME", "").strip()
    if bento_env:
        return Path(bento_env).expanduser().resolve() / "loadout.json"
    if persist_loadout is True or host is not None:
        return _get_bento_home() / "loadout.json"
    return None


def _setting_choices(key: str) -> tuple[tuple[str, ...], dict[str, str]]:
    if key == "look_style":
        choices = LOOK_STYLE_ORDER
        labels = {k: LOOK_STYLES[k].name for k in choices}
        return choices, labels
    if key == "theme":
        choices = tuple(BUILTIN_THEMES.keys())
        labels = {k: v.name for k, v in BUILTIN_THEMES.items()}
        return choices, labels
    if key == "background_style":
        choices = tuple(WAGARA_BACKGROUNDS.keys())
        labels = {k: v.name for k, v in WAGARA_BACKGROUNDS.items()}
        return choices, labels
    if key == "wave_animation":
        return ("true", "false"), {"true": "Enabled", "false": "Disabled"}
    if key == "wave_count":
        choices = ("0", *(str(n) for n in WAVE_COUNT_ORDER))
        labels = {"0": "Off (0)", **{str(n): f"{n} row{'s' if n != 1 else ''}" for n in WAVE_COUNT_ORDER}}
        return choices, labels
    if key == "rain_intensity":
        choices = RAIN_INTENSITY_ORDER
        labels = {k: str(SHIPPO_RAIN_LEVELS[k]["label"]) for k in choices}
        return choices, labels
    return (), {}


def _coerce_persisted_value(key: str, raw: Any) -> tuple[str, Any] | None:
    if raw is None:
        return None
    if key == "wave_animation":
        if isinstance(raw, bool):
            val_str = "true" if raw else "false"
            return val_str, raw
        val_str = str(raw).strip().lower()
        if validate_pax_setting(key, val_str) is not None:
            return None
        flag = val_str in ("true", "1", "on")
        return ("true" if flag else "false"), flag
    if key == "wave_count":
        if isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            val_str = str(raw)
        else:
            val_str = str(raw).strip().lower()
            if val_str == "off":
                val_str = "0"
        if validate_pax_setting(key, val_str) is not None:
            return None
        num = int(val_str)
        return str(num), num
    val_str = str(raw).strip().lower()
    if validate_pax_setting(key, val_str) is not None:
        return None
    return val_str, val_str


def _extract_valid_tui_settings(raw_map: Mapping[str, Any]) -> dict[str, Any]:
    extracted: dict[str, Any] = {}
    for key in _TUI_SETTING_KEYS:
        if key in raw_map:
            coerced = _coerce_persisted_value(key, raw_map[key])
            if coerced is not None:
                extracted[key] = coerced[1]
    return extracted


def _read_loadout_json_dict(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _read_loadout_settings(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    data = _read_loadout_json_dict(path)
    if not data:
        return {}
    merged: dict[str, Any] = {}
    for key in _TOP_LEVEL_LOADOUT_KEYS:
        if key in data:
            coerced = _coerce_persisted_value(key, data[key])
            if coerced is not None:
                merged[key] = coerced[1]
    nested = data.get("settings")
    for key in _NESTED_LOADOUT_KEYS:
        if isinstance(nested, dict) and key in nested:
            coerced = _coerce_persisted_value(key, nested[key])
            if coerced is not None:
                merged[key] = coerced[1]
        elif key in data:
            coerced = _coerce_persisted_value(key, data[key])
            if coerced is not None:
                merged[key] = coerced[1]
    return merged


def _write_loadout_settings(path: Path, updates: Mapping[str, Any]) -> None:
    try:
        data = _read_loadout_json_dict(path)
        for key, value in updates.items():
            if key in _TOP_LEVEL_LOADOUT_KEYS:
                data[key] = value
            elif key in _NESTED_LOADOUT_KEYS:
                nested = data.get("settings")
                if not isinstance(nested, dict):
                    nested = {}
                else:
                    nested = dict(nested)
                nested[key] = value
                data["settings"] = nested
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=path.parent,
                prefix=".loadout.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                json.dump(data, tmp, indent=2)
                tmp.write("\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, path)
        except Exception:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
    except Exception:
        pass


def _read_settings_store_values(host: Any) -> dict[str, Any]:
    if host is None:
        return {}
    db_path = getattr(host, "settings_database", None)
    if not db_path:
        return {}
    try:
        db_file = Path(db_path)
        if not db_file.is_file():
            return {}
        from pydantic_ai_pax.config.settings_store import SettingsStore

        host_name = getattr(host, "name", None)
        candidates = tuple(dict.fromkeys(n for n in (host_name, PAX_PLUGIN_ID) if isinstance(n, str) and n))
        store = SettingsStore(db_file)
        by_id = {plugin.id: plugin for plugin in store.plugins()}
        for candidate in candidates:
            plugin = by_id.get(candidate)
            if plugin is not None and isinstance(plugin.settings, Mapping):
                return _extract_valid_tui_settings(plugin.settings)
    except Exception:
        return {}
    return {}


def _host_settings_dict(host: Any) -> dict[str, Any] | None:
    if host is None:
        return None
    raw = getattr(host, "_settings", None)
    if isinstance(raw, Mapping):
        return dict(raw)
    if hasattr(raw, "model_dump"):
        try:
            dumped = raw.model_dump()
            if isinstance(dumped, Mapping):
                return dict(dumped)
        except Exception:
            return None
    return None


def _read_host_values(host: Any) -> dict[str, Any]:
    raw_dict = _host_settings_dict(host)
    if raw_dict is not None:
        return _extract_valid_tui_settings(raw_dict)
    return {}


def validate_pax_setting(key: str, raw: str) -> str | None:
    """Validate a `tanukura-tui` setting value for Pax's `SettingsMenu`; returns error message or `None`."""
    val = raw.strip().lower()
    if key == "look_style":
        look = resolve_look_style(val)
        return None if look in LOOK_STYLES else f"Expected one of: {', '.join(LOOK_STYLES)}"
    if key == "theme":
        return None if val in THEME_PRESETS else f"Expected one of: {', '.join(THEME_PRESETS)}"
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
        look = resolve_look_style(val)
        set_active_appearance(look_id=look)
        return f"Look style set to {LOOK_STYLES[look].name}."
    if key == "theme":
        thm = THEME_PRESETS[val]
        set_active_appearance(theme=thm)
        if is_pax_installed():
            if sync_host:
                apply_theme_to_pax(thm)
            else:
                apply_banner_to_pax(thm)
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


@dataclass(frozen=True)
class FallbackFieldRow:
    """Stand-in for `pydantic_ai_pax.plugins.menus.FieldRow` when Pax isn't installed.

    Mirrors the field contract (`key`, `label`, `description`, `default`, `choices`, ...) so
    callers can treat `rows()` output uniformly whether or not Pax is importable.
    """

    key: str
    label: str
    description: str
    default: str
    choices: tuple[str, ...]
    choice_labels: Mapping[str, str]
    allow_custom: bool = False


class TanukuraTuiSettingsSource:
    """`pydantic_ai_pax.plugins.menus.SettingsMenu` source for configuring `tanukura-tui` inside Pax."""

    title = "Tanukura TUI"

    def __init__(
        self,
        host: Any = None,
        *,
        sync_host_theme: bool = True,
        loadout_path: Path | str | None = None,
        persist_loadout: bool | None = None,
        settings_model: type[Any] | None = None,
    ) -> None:
        self.host = host
        self.sync_host_theme = sync_host_theme
        self._loadout_path = _resolve_loadout_path(loadout_path, persist_loadout, host)
        self._settings_model = settings_model
        self._cache_host_settings_model()
        self._sync_initial_state()

    def _cache_host_settings_model(self) -> type[Any] | None:
        if self._settings_model is not None:
            return self._settings_model
        if self.host is None:
            return None

        raw_host = getattr(self.host, "_settings", None)
        if not isinstance(raw_host, Mapping) and hasattr(raw_host, "model_dump") and hasattr(type(raw_host), "model_validate"):
            raw_type = type(raw_host)
            if raw_type is not _COMPOSITE_SETTINGS_MODEL:
                self._settings_model = raw_type
                return raw_type

        for candidate in (
            getattr(self.host, "settings_type", None),
            getattr(self.host, "settings_model", None),
            getattr(getattr(self.host, "_plugin", None), "settings_type", None),
        ):
            if (
                isinstance(candidate, type)
                and hasattr(candidate, "model_validate")
                and hasattr(candidate, "model_fields")
                and candidate is not _COMPOSITE_SETTINGS_MODEL
            ):
                self._settings_model = candidate
                return candidate

        plugins_obj = getattr(self.host, "plugins", None)
        if plugins_obj is not None:
            here_fn = getattr(plugins_obj, "_here", None)
            if callable(here_fn):
                try:
                    plugins_obj = here_fn()
                except Exception:
                    plugins_obj = None
            if plugins_obj is not None:
                loaded_map = getattr(plugins_obj, "_loaded", None)
                host_name = getattr(self.host, "name", None)
                if isinstance(loaded_map, Mapping) and isinstance(host_name, str) and host_name:
                    loaded = loaded_map.get(host_name)
                    plugin_obj = getattr(loaded, "plugin", None)
                    st = getattr(plugin_obj, "settings_type", None) or getattr(type(plugin_obj), "settings_type", None)
                    if (
                        isinstance(st, type)
                        and hasattr(st, "model_validate")
                        and hasattr(st, "model_fields")
                        and st is not _COMPOSITE_SETTINGS_MODEL
                    ):
                        self._settings_model = st
                        return st
        return None

    def _current_persisted_state(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        merged.update(_read_loadout_settings(self._loadout_path))
        merged.update(_read_settings_store_values(self.host))
        merged.update(_read_host_values(self.host))
        return merged

    def _sync_initial_state(self) -> None:
        merged = self._current_persisted_state()
        if not merged:
            return

        if "look_style" in merged:
            apply_pax_setting("look_style", str(merged["look_style"]), sync_host=False)
        if "theme" in merged:
            apply_pax_setting("theme", str(merged["theme"]), sync_host=self.sync_host_theme)
        if "background_style" in merged:
            apply_pax_setting("background_style", str(merged["background_style"]), sync_host=False)
        if "rain_intensity" in merged:
            apply_pax_setting("rain_intensity", str(merged["rain_intensity"]), sync_host=False)

        wave_cnt = merged.get("wave_count")
        wave_anim = merged.get("wave_animation")
        if wave_cnt == 0:
            if wave_anim is True:
                apply_pax_setting("wave_count", str(DEFAULT_WAVE_COUNT), sync_host=False)
            else:
                apply_pax_setting("wave_count", "0", sync_host=False)
        else:
            if wave_cnt in WAVE_COUNT_ORDER:
                apply_pax_setting("wave_count", str(wave_cnt), sync_host=False)
            if isinstance(wave_anim, bool):
                apply_pax_setting("wave_animation", "true" if wave_anim else "false", sync_host=False)

    def rows(self) -> tuple[Any, ...]:
        try:
            from pydantic_ai_pax.plugins.menus import FieldRow

            built: list[Any] = []
            for k, lbl, desc, dflt in _SETTING_FIELDS:
                choices, choice_labels = _setting_choices(k)
                built.append(
                    FieldRow(
                        key=k,
                        label=lbl,
                        description=desc,
                        default=dflt,
                        choices=choices,
                        choice_labels=choice_labels,
                        allow_custom=False,
                    )
                )
            return tuple(built)
        except ImportError:
            fallback: list[Any] = []
            for k, lbl, desc, dflt in _SETTING_FIELDS:
                choices, choice_labels = _setting_choices(k)
                fallback.append(
                    FallbackFieldRow(
                        key=k,
                        label=lbl,
                        description=desc,
                        default=dflt,
                        choices=tuple(choices),
                        choice_labels=choice_labels,
                        allow_custom=False,
                    )
                )
            return tuple(fallback)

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
            return "0" if not is_wave_animation_enabled() else str(get_wave_count())
        if key == "rain_intensity":
            return get_rain_intensity()
        return ""

    def problem(self, row: Any, text: str) -> str | None:
        return validate_pax_setting(self._row_key(row), text)

    def _persist_changes(self, key: str, updates: Mapping[str, Any], *, is_reset: bool) -> None:
        del key, is_reset
        saved_dict: dict[str, Any] | None = None
        if self.host is not None:
            self._cache_host_settings_model()
            raw_host = getattr(self.host, "_settings", None)
            save_fn = getattr(self.host, "save_settings", None)

            if not isinstance(raw_host, Mapping) and hasattr(raw_host, "model_dump") and hasattr(type(raw_host), "model_validate"):
                raw_type = type(raw_host)
                existing = dict(raw_host.model_dump())
                payload = dict(existing)
                payload.update(updates)
                model_fields = set(getattr(raw_type, "model_fields", {}).keys())
                validated: Any = None
                try:
                    validated = raw_type.model_validate(payload)
                except Exception:
                    filtered_updates = {k: v for k, v in updates.items() if k in model_fields}
                    if filtered_updates:
                        filtered_payload = dict(existing)
                        filtered_payload.update(filtered_updates)
                        try:
                            validated = raw_type.model_validate(filtered_payload)
                        except Exception:
                            validated = None
                if validated is not None:
                    saved_dict = validated.model_dump(mode="json", by_alias=True)
                    if callable(save_fn):
                        try:
                            save_fn(validated)
                        except Exception:
                            saved_dict = None
                    if saved_dict is not None and getattr(self.host, "_settings", None) is raw_host:
                        try:
                            self.host._settings = validated
                        except Exception:
                            pass
            else:
                existing = dict(raw_host) if isinstance(raw_host, Mapping) else {}
                model_cls = self._settings_model or _get_pax_settings_model()
                model_fields = set(getattr(model_cls, "model_fields", {}).keys()) if model_cls is not None else set()
                has_extra_keys = bool(
                    self._settings_model is None and model_fields and (set(existing.keys()) - model_fields)
                )

                if model_cls is not None and not has_extra_keys:
                    payload = dict(existing)
                    payload.update(updates)
                    validated = None
                    try:
                        validated = model_cls.model_validate(payload)
                    except Exception:
                        filtered_updates = {k: v for k, v in updates.items() if k in model_fields}
                        if filtered_updates:
                            filtered_payload = dict(existing)
                            filtered_payload.update(filtered_updates)
                            try:
                                validated = model_cls.model_validate(filtered_payload)
                            except Exception:
                                validated = None
                    if validated is not None:
                        try:
                            saved_dict = validated.model_dump(mode="json", by_alias=True)
                            if callable(save_fn):
                                save_fn(validated)
                        except Exception:
                            saved_dict = None
                        if saved_dict is not None and getattr(self.host, "_settings", None) is raw_host:
                            try:
                                if self.host._settings != saved_dict:
                                    self.host._settings = dict(saved_dict)
                            except Exception:
                                pass
                else:
                    payload = dict(existing)
                    payload.update(updates)
                    composite_cls = _get_composite_settings_model()
                    if composite_cls is not None:
                        try:
                            validated_comp = composite_cls.model_validate(payload)
                            saved_dict = validated_comp.model_dump(mode="json", by_alias=True)
                            if callable(save_fn):
                                try:
                                    save_fn(validated_comp)
                                except Exception:
                                    try:
                                        save_fn(dict(saved_dict))
                                    except Exception:
                                        pass
                        except Exception:
                            saved_dict = dict(payload)
                            if callable(save_fn):
                                try:
                                    save_fn(dict(saved_dict))
                                except Exception:
                                    pass
                    else:
                        saved_dict = dict(payload)
                        if callable(save_fn):
                            try:
                                save_fn(dict(saved_dict))
                            except Exception:
                                pass

                    if saved_dict is not None and isinstance(getattr(self.host, "_settings", None), dict):
                        try:
                            if self.host._settings != saved_dict:
                                self.host._settings = dict(saved_dict)
                        except Exception:
                            pass

            db_path = getattr(self.host, "settings_database", None)
            if db_path and saved_dict is not None:
                self._persist_settings_store(Path(db_path), saved_dict)

        if self._loadout_path is not None:
            _write_loadout_settings(self._loadout_path, updates)

    def _persist_settings_store(self, db_path: Path, saved_dict: dict[str, Any]) -> None:
        try:
            from pydantic_ai_pax.config.settings_store import PluginSettings, SettingsStore

            plugin_id = getattr(self.host, "name", None) or PAX_PLUGIN_ID
            store = SettingsStore(db_path)
            existing = next((p for p in store.plugins() if p.id == plugin_id), None)
            if existing is not None:
                merged_settings = dict(existing.settings) if isinstance(existing.settings, Mapping) else {}
                merged_settings.update(saved_dict)
                if existing.settings == merged_settings:
                    return
                updated = existing.model_copy(update={"settings": merged_settings})
            else:
                updated = PluginSettings(id=plugin_id, factory=PAX_PLUGIN_FACTORY, settings=dict(saved_dict))
            store.save_plugin(updated)
        except Exception:
            pass

    def apply(self, row: Any, raw: str) -> str:
        key = self._row_key(row)
        persisted_before = self._current_persisted_state() if key == "wave_animation" else {}
        msg = apply_pax_setting(key, raw, sync_host=self.sync_host_theme)
        coerced = _coerce_persisted_value(key, raw)
        if coerced is not None:
            updates: dict[str, Any] = {key: coerced[1]}
            if key == "wave_count":
                updates["wave_animation"] = coerced[1] != 0
            elif key == "wave_animation" and coerced[1] is True:
                if persisted_before.get("wave_count") == 0 or get_wave_count() < 1:
                    updates["wave_count"] = set_wave_count(DEFAULT_WAVE_COUNT)
            self._persist_changes(key, updates, is_reset=False)
        return msg

    def reset(self, row: Any) -> str:
        key = self._row_key(row)
        default_val = next((d for k, _, _, d in _SETTING_FIELDS if k == key), "")
        persisted_before = self._current_persisted_state() if key == "wave_animation" else {}
        msg = apply_pax_setting(key, default_val, sync_host=self.sync_host_theme)
        coerced = _coerce_persisted_value(key, default_val)
        updates: dict[str, Any] = {key: coerced[1]} if coerced is not None else {}
        if key == "wave_count":
            updates["wave_animation"] = True
        elif key == "wave_animation" and updates.get("wave_animation") is True:
            if persisted_before.get("wave_count") == 0 or get_wave_count() < 1:
                updates["wave_count"] = set_wave_count(DEFAULT_WAVE_COUNT)
        self._persist_changes(key, updates, is_reset=True)
        return msg


def create_pax_plugin_class() -> type[Any]:
    """Lazily construct the native `pydantic_ai_pax.plugins.Plugin` subclass when Pax is installed."""
    from pydantic_ai_pax.plugins import Plugin
    from pydantic_ai_pax.plugins.menus import SettingsMenu

    TanukuraTuiPaxSettings = _get_pax_settings_model()
    assert TanukuraTuiPaxSettings is not None

    class _TanukuraTuiPlugin(Plugin[TanukuraTuiPaxSettings, Any]):
        """Native `pydantic-ai-pax` plugin for `tanukura-tui` Look Modes, Craft Themes & Wagara Shaders."""

        settings_model = TanukuraTuiPaxSettings

        def __init__(self, host: Any, settings: Any = None) -> None:
            if settings is None:
                settings = TanukuraTuiPaxSettings()
            super().__init__(host, settings)

        def get_capabilities(self) -> tuple[Any, ...]:
            cfg = self.settings or TanukuraTuiPaxSettings()
            thm = THEME_PRESETS.get(cfg.theme, THEME_PRESETS[DEFAULT_THEME_ID])
            set_active_appearance(thm, cfg.background_style, cfg.look_style)
            if cfg.wave_count == 0:
                set_wave_animation_enabled(False)
            else:
                if cfg.wave_count in WAVE_COUNT_ORDER:
                    set_wave_count(cfg.wave_count)
                set_wave_animation_enabled(cfg.wave_animation)
            if cfg.rain_intensity in SHIPPO_RAIN_LEVELS:
                set_rain_intensity(cfg.rain_intensity)
            # Tanukura owns the launch banner either way; the rest of the host chrome stays opt-in.
            if is_pax_installed():
                apply_banner_to_pax(thm)
            if cfg.apply_theme_to_pax_host:
                apply_theme_to_pax(thm)
            return ()

        def settings_menu(self) -> SettingsMenu:
            cfg = self.settings or TanukuraTuiPaxSettings()
            return SettingsMenu(
                source=TanukuraTuiSettingsSource(
                    self.host,
                    sync_host_theme=bool(cfg.apply_theme_to_pax_host),
                )
            )

    _TanukuraTuiPlugin.__name__ = "TanukuraTuiPlugin"
    return _TanukuraTuiPlugin


def __getattr__(name: str) -> Any:
    if name == "TanukuraTuiPlugin":
        return create_pax_plugin_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
