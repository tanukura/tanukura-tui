"""`TuiConfigPanel` — The `TUI CONFIGURATIONS` drawer tab (`tanukura-tui`).

Interactive live studio for customizing the Tanukura TUI appearance directly inside the drawer:
- **Look & Frame Style** (`Bento`, `Urushi`, `Wagara`, `Shōji`)
- **Craft Color Theme** (all built-in craft palettes + custom themes)
- **Wagara Background Shader** (all procedural Braille canvas shaders)
  - **Seigaiha Wave Rows** (`1..4`, shown only for `Seigaiha · Ocean Waves`)
  - **Shippō Rain Intensity** (`Mist` → `Downpour`, shown only for `Shippō · Seven Treasures`)
- **Wagara Canvas Animation** (`ON` / `OFF`)
- **Reflective Surface** (`ON` / `OFF` — mirror bottom rows across a glossy lacquer floor)
- **Extended Edge Fade** (`ON` / `OFF` — wider soft vignette on all 4 sides)
- **Acrylic Material** (`ON` / `OFF` + contextual **Acrylic Opacity** `50%..95%`)
- **Bento Spacing** (`Compact` · `Normal` · `Relaxed` · `Airy`)

Every edit applies live to `tanukura_tui` state immediately (so the Wagara canvas and palette
behind the Bento update on the very next frame) and invokes an optional `on_change` callback so
hosts like `tanukura-bento-suite` persist the settings to `config.json` and sync Pax.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from tanukura_tui.canvas import default_role_sgr
from tanukura_tui.compute_view import (
    BENTO_MAX_OUTER_WIDTH,
    LEGEND_GAP_COLS,
    LEGEND_MIN_SIDE_BY_SIDE_WIDTH,
    LEGEND_OUTER_WIDTH,
)
from tanukura_tui.console_deck import _bento_box, _pad
from tanukura_tui.styles import (
    DEFAULT_LOOK_STYLE_ID,
    LOOK_STYLE_ORDER,
    LOOK_STYLES,
)
from tanukura_tui.themes import (
    BUILTIN_THEMES,
    DEFAULT_BACKGROUND_ID,
    DEFAULT_THEME_ID,
    WAGARA_BACKGROUNDS,
)
from tanukura_tui.ui import (
    ACRYLIC_OPACITY_ORDER,
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    BENTO_SPACING_ORDER,
    BENTO_SPACING_SPECS,
    DEFAULT_ACRYLIC_OPACITY,
    DEFAULT_BENTO_SPACING,
    DEFAULT_RAIN_INTENSITY,
    DEFAULT_WAVE_COUNT,
    RAIN_INTENSITY_ORDER,
    SHIPPO_RAIN_LEVELS,
    TENSOR_BENTO_SPECS,
    WAVE_COUNT_ORDER,
    apply_canvas_circle_pattern,
    fg_hex,
    get_acrylic_opacity,
    get_active_background_id,
    get_active_look_style,
    get_active_theme,
    get_bento_gap_cols,
    get_bento_gap_rows,
    get_bento_spacing,
    get_rain_intensity,
    get_tensor_bento_enabled,
    get_tensor_bento_order,
    get_wave_count,
    is_acrylic_material_enabled,
    is_extended_edge_fade_enabled,
    is_reflective_surface_enabled,
    is_tensor_bento_enabled,
    is_tensor_legend_enabled,
    is_wave_animation_enabled,
    move_tensor_bento,
    reset_tensor_dashboard_layout,
    set_acrylic_material_enabled,
    set_acrylic_opacity,
    set_active_appearance,
    set_active_look_style,
    set_bento_spacing,
    set_extended_edge_fade_enabled,
    set_rain_intensity,
    set_reflective_surface_enabled,
    set_tensor_bento_enabled,
    set_tensor_legend_enabled,
    set_wave_animation_enabled,
    set_wave_count,
)

__all__ = ["TuiConfigPanel"]


@dataclass
class _ConfigField:
    key: str
    label: str
    kind: str  # "cycle" | "bool" | "action" | "tensor_bento"
    value_text: str
    hint: str = ""
    is_sub: bool = False
    section: str = "appearance"  # "appearance" | "tensor"
    bento_id: str = ""


class TuiConfigPanel:
    """Interactive `TUI CONFIGURATIONS` drawer tab for Look, Theme, Wagara background & motion."""

    def __init__(
        self,
        *,
        on_change: Callable[[dict[str, Any]], None] | None = None,
        on_reset_cart_avg: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._on_change = on_change
        self._on_reset_cart_avg = on_reset_cart_avg
        self._clock = clock
        self.focused: bool = False
        self.cursor: int = 0
        self.status_message: str = "Press alt+t to focus · Tab tabs · Shift+Tab bento · ↑/↓ move"

    def current_state(self) -> dict[str, Any]:
        """Snapshot of the active appearance settings suitable for host persistence."""
        return {
            "look_style": get_active_look_style().id,
            "theme": get_active_theme().id,
            "background_style": get_active_background_id(),
            "wave_animation": is_wave_animation_enabled(),
            "wave_count": get_wave_count(),
            "rain_intensity": get_rain_intensity(),
            "reflective_surface": is_reflective_surface_enabled(),
            "extended_edge_fade": is_extended_edge_fade_enabled(),
            "acrylic_material": is_acrylic_material_enabled(),
            "acrylic_opacity": get_acrylic_opacity(),
            "bento_spacing": get_bento_spacing(),
            "tensor_legend_enabled": is_tensor_legend_enabled(),
            "tensor_bento_order": list(get_tensor_bento_order()),
            "tensor_bento_enabled": get_tensor_bento_enabled(),
        }

    def _notify(self, note: str) -> None:
        self.status_message = note
        if self._on_change is not None:
            try:
                self._on_change(self.current_state())
            except Exception:  # noqa: BLE001 - persistence errors must never break the live TUI
                pass

    @staticmethod
    def _step(options: Sequence[object], cur: object, delta: int) -> object:
        if not options:
            return cur
        try:
            idx = list(options).index(cur)
        except ValueError:
            idx = 0
        return options[(idx + delta) % len(options)]

    def _fields(self) -> list[_ConfigField]:
        look = get_active_look_style()
        theme = get_active_theme()
        bg_id = get_active_background_id()
        bg = WAGARA_BACKGROUNDS.get(bg_id) or next(iter(WAGARA_BACKGROUNDS.values()))
        anim = is_wave_animation_enabled()
        waves = get_wave_count()
        rain = get_rain_intensity()
        rain_meta = SHIPPO_RAIN_LEVELS.get(rain, {"kanji": "雨", "label": rain.title()})
        reflective = is_reflective_surface_enabled()
        ext_fade = is_extended_edge_fade_enabled()
        acrylic = is_acrylic_material_enabled()
        opacity = get_acrylic_opacity()
        spacing = get_bento_spacing()
        spacing_meta = BENTO_SPACING_SPECS.get(spacing, BENTO_SPACING_SPECS[DEFAULT_BENTO_SPACING])

        fields: list[_ConfigField] = [
            _ConfigField("look_style", "look & frame", "cycle", f"{look.kanji} {look.name}", look.subtitle),
            _ConfigField("theme", "color theme", "cycle", f"{theme.kanji} {theme.name}", theme.primary),
            _ConfigField("background_style", "wagara background", "cycle", f"{bg.kanji} {bg.name}", bg.subtitle),
        ]
        if bg_id == "seigaiha":
            fields.append(
                _ConfigField(
                    "wave_count",
                    "seigaiha waves",
                    "cycle",
                    f"{waves} {'row' if waves == 1 else 'rows'}",
                    "concurrent animated wave rows",
                    is_sub=True,
                )
            )
        elif bg_id == "shippo":
            fields.append(
                _ConfigField(
                    "rain_intensity",
                    "shippō rain",
                    "cycle",
                    f"{rain_meta['kanji']} {rain_meta['label']}",
                    "Mist → Sprinkles → Shower → Storm → Downpour",
                    is_sub=True,
                )
            )
        fields.extend(
            [
                _ConfigField("wave_animation", "canvas animation", "bool", "ON" if anim else "OFF", "procedural shader motion"),
                _ConfigField("reflective_surface", "reflective surface", "bool", "ON" if reflective else "OFF", "mirror bottom rows on lacquer floor"),
                _ConfigField("extended_edge_fade", "extended edge fade", "bool", "ON" if ext_fade else "OFF", "wider soft vignette on all 4 sides"),
                _ConfigField("acrylic_material", "acrylic material", "bool", "ON" if acrylic else "OFF", "frosted glass Bento boxes"),
            ]
        )
        if acrylic:
            fields.append(
                _ConfigField(
                    "acrylic_opacity",
                    "acrylic opacity",
                    "cycle",
                    f"{opacity}%",
                    "50% clear glass → 95% subtle frost",
                    is_sub=True,
                )
            )
        fields.extend(
            [
                _ConfigField("bento_spacing", "bento spacing", "cycle", str(spacing_meta["label"]), str(spacing_meta["hint"])),
                _ConfigField("reset_defaults", "↻ RESET TO DEFAULTS", "action", "restore default look, theme & background"),
            ]
        )
        # Tensor dashboard Bento visibility, ordering & Legend toggle section
        legend_on = is_tensor_legend_enabled()
        fields.append(
            _ConfigField(
                "tensor_legend",
                "凡 legend",
                "bool",
                "ON" if legend_on else "OFF",
                "show Legend & alt+l hotkey on TENSOR",
                section="tensor",
            )
        )
        for pos, bid in enumerate(get_tensor_bento_order(), 1):
            kanji, title = TENSOR_BENTO_SPECS.get(bid, ("器", bid.upper()))
            enabled = is_tensor_bento_enabled(bid)
            fields.append(
                _ConfigField(
                    f"tensor_bento:{bid}",
                    f"#{pos} {kanji} {title.lower()}",
                    "tensor_bento",
                    "ON" if enabled else "OFF",
                    "Enter toggle · ←/→ reorder",
                    section="tensor",
                    bento_id=bid,
                )
            )
        fields.append(
            _ConfigField(
                "reset_cart_avg",
                "↻ RESET CART AVG",
                "action",
                "clear all-time cart throughput averages",
                section="tensor",
            )
        )
        return fields

    def _adjust(self, fld: _ConfigField, delta: int) -> str:
        k = fld.key
        if k == "look_style":
            nxt = str(self._step(LOOK_STYLE_ORDER, get_active_look_style().id, delta))
            set_active_look_style(nxt)
            spec = LOOK_STYLES[nxt]
            self._notify(f"★ Look Style → {spec.kanji} {spec.name}")
            return "edit"
        if k == "theme":
            theme_ids = tuple(BUILTIN_THEMES.keys())
            nxt = str(self._step(theme_ids, get_active_theme().id, delta))
            set_active_appearance(theme=BUILTIN_THEMES[nxt])
            t = get_active_theme()
            self._notify(f"★ Color Theme → {t.kanji} {t.name}")
            return "edit"
        if k == "background_style":
            bg_ids = tuple(WAGARA_BACKGROUNDS.keys())
            nxt = str(self._step(bg_ids, get_active_background_id(), delta))
            set_active_appearance(background_id=nxt)
            b = WAGARA_BACKGROUNDS[nxt]
            self._notify(f"★ Background → {b.kanji} {b.name}")
            return "edit"
        if k == "wave_animation":
            new_val = not is_wave_animation_enabled()
            set_wave_animation_enabled(new_val)
            self._notify(f"★ Wagara Animation → {'ON' if new_val else 'OFF'}")
            return "edit"
        if k == "wave_count":
            if get_active_background_id() != "seigaiha":
                return "noop"
            nxt = int(self._step(WAVE_COUNT_ORDER, get_wave_count(), delta))  # type: ignore[arg-type]
            set_wave_count(nxt)
            self._notify(f"★ Seigaiha Waves → {nxt} {'row' if nxt == 1 else 'rows'}")
            return "edit"
        if k == "rain_intensity":
            if get_active_background_id() != "shippo":
                return "noop"
            nxt = str(self._step(RAIN_INTENSITY_ORDER, get_rain_intensity(), delta))
            set_rain_intensity(nxt)
            meta = SHIPPO_RAIN_LEVELS[nxt]
            self._notify(f"★ Shippō Rain → {meta['kanji']} {meta['label']}")
            return "edit"
        if k == "reflective_surface":
            new_val = not is_reflective_surface_enabled()
            set_reflective_surface_enabled(new_val)
            self._notify(f"★ Reflective Surface → {'ON' if new_val else 'OFF'}")
            return "edit"
        if k == "extended_edge_fade":
            new_val = not is_extended_edge_fade_enabled()
            set_extended_edge_fade_enabled(new_val)
            self._notify(f"★ Extended Edge Fade → {'ON' if new_val else 'OFF'}")
            return "edit"
        if k == "acrylic_material":
            new_val = not is_acrylic_material_enabled()
            set_acrylic_material_enabled(new_val)
            self._notify(f"★ Acrylic Material → {'ON' if new_val else 'OFF'}")
            return "edit"
        if k == "acrylic_opacity":
            if not is_acrylic_material_enabled():
                return "noop"
            cur_op = get_acrylic_opacity()
            # Snap custom persisted value onto nearest preset before stepping
            base_op = min(ACRYLIC_OPACITY_ORDER, key=lambda v: abs(v - cur_op))
            nxt_op = int(self._step(ACRYLIC_OPACITY_ORDER, base_op, delta))  # type: ignore[arg-type]
            set_acrylic_opacity(nxt_op)
            self._notify(f"★ Acrylic Opacity → {nxt_op}%")
            return "edit"
        if k == "bento_spacing":
            nxt_sp = str(self._step(BENTO_SPACING_ORDER, get_bento_spacing(), delta))
            set_bento_spacing(nxt_sp)
            meta = BENTO_SPACING_SPECS[nxt_sp]
            self._notify(f"★ Bento Spacing → {meta['label']}")
            return "edit"
        if k == "tensor_legend":
            new_val = not is_tensor_legend_enabled()
            set_tensor_legend_enabled(new_val)
            self._notify(f"★ TENSOR Legend → {'ON (alt+l show/hide)' if new_val else 'OFF'}")
            return "edit"
        if fld.kind == "tensor_bento" and fld.bento_id:
            new_val = not is_tensor_bento_enabled(fld.bento_id)
            set_tensor_bento_enabled(fld.bento_id, new_val)
            kanji, title = TENSOR_BENTO_SPECS.get(fld.bento_id, ("器", fld.bento_id.upper()))
            self._notify(f"★ TENSOR {kanji} {title} → {'ON' if new_val else 'OFF'}")
            return "edit"
        return "noop"

    def _reorder_tensor_bento(self, fld: _ConfigField, delta: int) -> str:
        if fld.kind != "tensor_bento" or not fld.bento_id:
            return "noop"
        before = get_tensor_bento_order()
        after = move_tensor_bento(fld.bento_id, delta)
        if after == before:
            return "noop"
        old_idx = before.index(fld.bento_id)
        new_idx = after.index(fld.bento_id)
        self.cursor += new_idx - old_idx
        kanji, title = TENSOR_BENTO_SPECS.get(fld.bento_id, ("器", fld.bento_id.upper()))
        self._notify(f"★ TENSOR Order → {kanji} {title} moved to #{new_idx + 1}")
        return "edit"

    def reset_defaults(self) -> None:
        set_active_look_style(DEFAULT_LOOK_STYLE_ID)
        set_active_appearance(
            theme=BUILTIN_THEMES[DEFAULT_THEME_ID],
            background_id=DEFAULT_BACKGROUND_ID,
            look_id=DEFAULT_LOOK_STYLE_ID,
        )
        set_wave_animation_enabled(True)
        set_wave_count(DEFAULT_WAVE_COUNT)
        set_rain_intensity(DEFAULT_RAIN_INTENSITY)
        set_reflective_surface_enabled(False)
        set_extended_edge_fade_enabled(False)
        set_acrylic_material_enabled(False)
        set_acrylic_opacity(DEFAULT_ACRYLIC_OPACITY)
        set_bento_spacing(DEFAULT_BENTO_SPACING)
        reset_tensor_dashboard_layout()
        self._notify("★ Restored default Look, Theme, Wagara & TENSOR Layout")

    def reset_cart_avg(self) -> None:
        """Explicitly clear the persistent all-time Cart Throughput averages."""
        if self._on_reset_cart_avg is not None:
            try:
                self._on_reset_cart_avg()
            except Exception:  # noqa: BLE001 - never break the live TUI
                pass
        self.status_message = "★ Reset all-time Cart Throughput averages"

    def handle_key(self, key: str, data: str = "") -> str | None:
        del data
        k = (key or "").lower()
        if k in ("escape", "esc"):
            self.focused = False
            return "unfocus"

        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))
        cur = fields[self.cursor]

        if k in ("shift-tab", "backtab", "s-tab", "\x1b[z"):
            target_sec = "tensor" if cur.section == "appearance" else "appearance"
            for idx, fld in enumerate(fields):
                if fld.section == target_sec:
                    self.cursor = idx
                    return "nav"
            return "nav"
        if k in ("up", "k"):
            self.cursor = (self.cursor - 1) % len(fields)
            return "nav"
        if k in ("down", "j"):
            self.cursor = (self.cursor + 1) % len(fields)
            return "nav"
        if k in ("left", "[", "<", "u", "shift-up"):
            if cur.kind == "tensor_bento":
                return self._reorder_tensor_bento(cur, -1)
            if k == "left":
                return self._adjust(cur, -1) if cur.kind in ("cycle", "bool") else "noop"
            return "noop"
        if k in ("right", "]", ">", "d", "shift-down"):
            if cur.kind == "tensor_bento":
                return self._reorder_tensor_bento(cur, 1)
            if k == "right":
                return self._adjust(cur, 1) if cur.kind in ("cycle", "bool") else "noop"
            return "noop"
        if k in ("enter", "return", " "):
            if cur.key == "reset_defaults":
                self.reset_defaults()
                return "loaded"
            if cur.key == "reset_cart_avg":
                self.reset_cart_avg()
                return "loaded"
            if cur.kind in ("cycle", "bool", "tensor_bento"):
                return self._adjust(cur, 1)
        if k == "a":
            return self._adjust(_ConfigField("wave_animation", "", "bool", ""), 1)
        if k == "w":
            return self._adjust(_ConfigField("wave_count", "", "cycle", ""), 1)
        if k == "r":
            return self._adjust(_ConfigField("rain_intensity", "", "cycle", ""), 1)
        return None

    def _preview_bento(self, box_w: int) -> list[str]:
        inner_w = max(14, int(box_w) - 4)
        theme = get_active_theme()
        look = get_active_look_style()
        bg = WAGARA_BACKGROUNDS.get(get_active_background_id()) or next(iter(WAGARA_BACKGROUNDS.values()))
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        focus = fg_hex(theme.focus)
        muted = default_role_sgr("muted")
        ok = default_role_sgr("ok")

        swatches = [
            ("PRIMARY", theme.primary),
            ("FOCUS", theme.focus),
            ("CREAM", theme.cream),
            ("OK", "#57C785"),
            ("WARN", "#E8B949"),
        ]
        body: list[str] = [
            _pad(f"{ANSI_BOLD}{red}ACTIVE STYLE{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
            _pad(f"{cream}{look.kanji} {look.name}{ANSI_RESET} {muted}· {look.subtitle}{ANSI_RESET}", inner_w),
            "",
            _pad(f"{ANSI_BOLD}{red}ACTIVE BACKGROUND{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
            _pad(f"{focus}{bg.kanji} {bg.name}{ANSI_RESET}", inner_w),
            _pad(f"{muted}{bg.subtitle}{ANSI_RESET}", inner_w),
            "",
            _pad(f"{ANSI_BOLD}{red}CRAFT PALETTE{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
        ]
        for label, hex_val in swatches:
            body.append(_pad(f"{fg_hex(hex_val)}██{ANSI_RESET} {cream}{label:<8}{ANSI_RESET} {muted}{hex_val}{ANSI_RESET}", inner_w))

        quick_rows = [
            "",
            _pad(f"{ANSI_BOLD}{red}QUICK KEYS{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
            _pad(f"{cream}←/→{ANSI_RESET}   {red}cycle / reorder{ANSI_RESET}", inner_w),
            _pad(f"{cream}shift+tab{ANSI_RESET} {red}switch bento{ANSI_RESET}", inner_w),
            _pad(f"{cream}a{ANSI_RESET}     {red}toggle animation{ANSI_RESET}", inner_w),
        ]
        if bg.id == "seigaiha":
            quick_rows.append(_pad(f"{cream}w{ANSI_RESET}     {red}seigaiha waves{ANSI_RESET}", inner_w))
        elif bg.id == "shippo":
            quick_rows.append(_pad(f"{cream}r{ANSI_RESET}     {red}shippō rain{ANSI_RESET}", inner_w))
        quick_rows.extend(
            [
                _pad(f"{cream}esc{ANSI_RESET}   {red}return to chat{ANSI_RESET}", inner_w),
                _pad(f"{ok}● live preview active{ANSI_RESET}", inner_w),
            ]
        )
        body.extend(quick_rows)
        return _bento_box("彩", "LIVE PALETTE", body, box_w, active=self.focused)

    def render(self, width: int, height: int) -> list[str]:
        return self.render_at(width, height, origin=None)

    def render_at(self, width: int, height: int, origin: tuple[int, int] | None = None) -> list[str]:
        w = max(8, int(width))
        h = max(3, int(height))
        theme = get_active_theme()
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        muted = default_role_sgr("muted")
        ok = default_role_sgr("ok")

        side_preview = w >= LEGEND_MIN_SIDE_BY_SIDE_WIDTH and h >= 16
        gap_cols = min(get_bento_gap_cols(), max(1, w - LEGEND_OUTER_WIDTH - 26)) if side_preview else LEGEND_GAP_COLS
        if side_preview:
            prev_w = LEGEND_OUTER_WIDTH
            avail_main = max(24, w - prev_w - gap_cols - 2)
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pair_w = box_w + gap_cols + prev_w
            pad_left = max(1, (w - pair_w) // 2)
            prev_x = pad_left + box_w + gap_cols
        else:
            prev_w = 0
            avail_main = max(8, w - 2) if (origin is not None and w >= 24) else w
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pad_left = max(0, (w - box_w) // 2)
            prev_x = 0

        inner_w = max(12, box_w - 4)
        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))

        body: list[str] = [
            _pad(f"{muted}Customize {cream}Look Style{muted}, {cream}Craft Theme{muted}, {cream}Wagara Background{muted} & live shaders{ANSI_RESET}", inner_w),
            "",
        ]
        tensor_body: list[str] = [
            _pad(f"{muted}Toggle & reorder {cream}TENSOR{muted} Bentos ({cream}Enter{muted} on/off · {cream}←/→{muted} move · {cream}Shift+Tab{muted} bento){ANSI_RESET}", inner_w),
            "",
        ]
        lbl_w = min(22, max(20, inner_w // 4))
        if inner_w < 44:
            lbl_w = max(12, inner_w // 2)
        tensor_lbl_w = min(24, max(22, lbl_w + 2))
        if inner_w < 46:
            tensor_lbl_w = max(14, inner_w // 2)

        cur_section = fields[self.cursor].section if fields else "appearance"
        for idx, fld in enumerate(fields):
            selected = self.focused and idx == self.cursor
            ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
            if fld.section == "tensor":
                if fld.kind == "action":
                    tensor_body.append("")
                    btn = f"{ANSI_BOLD}{red}[ {fld.label} ]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else f"{cream}[ {fld.label} ]{ANSI_RESET}"
                    tensor_body.append(_pad(f"{ptr} {btn}  {muted}{fld.value_text}{ANSI_RESET}", inner_w))
                    continue
                lbl_sgr = f"{ANSI_BOLD}{cream}" if selected else muted
                lbl = f"{lbl_sgr}{fld.label:<{tensor_lbl_w}}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                vs = ok if fld.value_text == "ON" else muted
                if fld.kind == "tensor_bento":
                    al = f"{red}▲ {ANSI_RESET}" if selected else "  "
                    ar = f"{red} ▼{ANSI_RESET}" if selected else ""
                    val = f"{al}{ANSI_BOLD if selected else ''}{vs}{fld.value_text:<3}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{ar}"
                else:
                    val = f"  {ANSI_BOLD if selected else ''}{vs}{fld.value_text:<3}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                hint_str = f"  {muted}{fld.hint}{ANSI_RESET}" if fld.hint else ""
                tensor_body.append(_pad(f"{ptr} {lbl} {val}{hint_str}", inner_w))
            elif fld.kind == "action":
                body.append("")
                btn = f"{ANSI_BOLD}{red}[ {fld.label} ]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else f"{cream}[ {fld.label} ]{ANSI_RESET}"
                body.append(_pad(f"{ptr} {btn}  {muted}{fld.value_text}{ANSI_RESET}", inner_w))
            else:
                lbl_sgr = f"{ANSI_BOLD}{cream}" if selected else muted
                if fld.is_sub:
                    arrow = f"{ANSI_BOLD}{ok} ╰─▶ {ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                    sub_w = max(8, lbl_w - 5)
                    lbl = f"{arrow}{lbl_sgr}{fld.label:<{sub_w}}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                else:
                    lbl = f"{lbl_sgr}{fld.label:<{lbl_w}}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                if fld.kind == "cycle":
                    al = f"{red}◀ {ANSI_RESET}" if selected else "  "
                    ar = f"{red} ▶{ANSI_RESET}" if selected else ""
                    val = f"{al}{ANSI_BOLD if selected else ''}{cream}{fld.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{ar}"
                else:
                    vs = ok if fld.value_text == "ON" else muted
                    val = f"  {ANSI_BOLD if selected else ''}{vs}{fld.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                hint_str = f"  {muted}{fld.hint}{ANSI_RESET}" if fld.hint else ""
                body.append(_pad(f"{ptr} {lbl} {val}{hint_str}", inner_w))

        body.append("")
        st_sgr = ok if "★" in self.status_message else muted
        body.append(_pad(f"{st_sgr}{self.status_message}{ANSI_RESET}", inner_w))

        app_active = self.focused and cur_section == "appearance"
        ten_active = self.focused and cur_section == "tensor"
        title = "TUI CONFIGURATIONS · FOCUS" if app_active else "TUI CONFIGURATIONS"
        tensor_title = "TENSOR DASHBOARD · FOCUS" if ten_active else "TENSOR DASHBOARD"
        main_box = _bento_box("装", title, body, box_w, active=app_active)
        tensor_box = _bento_box("器", tensor_title, tensor_body, box_w, active=ten_active)
        preview_box = self._preview_bento(prev_w) if side_preview else []

        top_push = 1 if h >= 6 else 0
        v_gap = get_bento_gap_rows(h) if h >= 6 else 0
        tensor_y0 = top_push + len(main_box) + v_gap
        left_stack: list[str | None] = [None] * top_push + list(main_box) + [None] * v_gap + list(tensor_box)

        total_rows = max(h, len(left_stack), top_push + len(preview_box))
        protected: list[tuple[int, int, int, int]] = [
            (pad_left, top_push, box_w, len(main_box)),
            (pad_left, tensor_y0, box_w, len(tensor_box)),
        ]
        if side_preview and preview_box:
            protected.append((prev_x, top_push, prev_w, len(preview_box)))

        spacer = " " * w
        left_margin = " " * pad_left
        mid_gap = " " * gap_cols
        blank_main = " " * box_w

        result: list[str] = []
        for r in range(total_rows):
            m_piece = left_stack[r] if r < len(left_stack) else None
            pi = r - top_push
            p_piece = preview_box[pi] if (side_preview and 0 <= pi < len(preview_box)) else None
            if m_piece is None and p_piece is None:
                result.append(spacer)
            elif side_preview:
                m_str = m_piece if m_piece is not None else blank_main
                p_str = p_piece if p_piece is not None else (" " * prev_w)
                result.append(_pad(f"{left_margin}{m_str}{mid_gap}{p_str}", w))
            else:
                result.append(_pad(f"{left_margin}{m_piece}", w))

        if origin is not None:
            result = apply_canvas_circle_pattern(
                result,
                w,
                protected_rects=protected,
                now_ts=self._clock(),
                origin=origin,
            )
        return result
