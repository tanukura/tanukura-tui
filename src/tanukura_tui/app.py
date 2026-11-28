"""Declarative TUI application, workflow router, composable cards & drop-in Appearance Studio (`tanukura-tui`)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from tanukura_tui.capabilities import (
    TerminalCapabilities,
    set_active_capabilities,
)
from tanukura_tui.dashboard import (
    BentoDashboardRunner,
    DashboardCursorState,
    DashboardSpec,
    DashboardView,
    TileSpec,
)
from tanukura_tui.datasource import DataSource
from tanukura_tui.engine import (
    BentoMenu,
    BentoMenuItem,
    BentoMenuResult,
    BentoPager,
    BentoPagerResult,
    BentoSection,
    BentoSectionMenu,
    BentoTextInput,
    BentoTextInputResult,
    bento_terminal_session,
    get_terminal_size,
)
from tanukura_tui.spec_view import render_formatted_standards, render_highlighted_json
from tanukura_tui.styles import DEFAULT_LOOK_STYLE_ID, LOOK_STYLE_ORDER, LOOK_STYLES
from tanukura_tui.themes import (
    BUILTIN_THEMES,
    DEFAULT_BACKGROUND_ID,
    DEFAULT_THEME_ID,
    WAGARA_BACKGROUNDS,
    BentoTheme,
    build_custom_theme_from_dict,
)
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    DEFAULT_RAIN_INTENSITY,
    DEFAULT_WAVE_COUNT,
    RAIN_INTENSITY_ORDER,
    SHIPPO_RAIN_LEVELS,
    STATUS_GREEN,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    WAVE_COUNT_ORDER,
    _pad_card_row,
    compute_responsive_list_width,
    fg_hex,
    format_branded_heading,
    format_cartridge_row_label,
    format_fixed_footer_bar,
    format_icon_row_label,
    get_active_background_id,
    get_active_look_id,
    get_active_look_style,
    get_active_theme,
    get_rain_intensity,
    get_wave_count,
    is_wave_animation_enabled,
    paint,
    render_appearance_bento_card,
    render_bento_header_box,
    set_active_appearance,
    set_active_look_style,
    set_footer_version_text,
    set_rain_intensity,
    set_wave_animation_enabled,
    set_wave_count,
    strip_ansi,
    visual_cell_width,
)
from tanukura_tui.version import TANUKURA_TUI_FOOTER_LABEL

DEFAULT_APP_SLOTS: tuple[tuple[str, str, str], ...] = (
    ("tab", "Tab", "section"),
    ("move", "↑/↓", "move"),
    ("select", "Enter", "open"),
    ("toggle", "Space", "toggle"),
    ("theme", "t", "style"),
    ("json", "j", "json"),
    ("back", "Esc", "back"),
    ("exit", "Ctrl+Q", "exit"),
)


@dataclass(frozen=True)
class FooterSlot:
    """Custom fixed-X-column footer shortcut slot definition."""

    id: str
    key: str
    label: str


@dataclass
class TuiCard:
    """Declarative right-pane showcase card builder (auto-adapts to active `LookStyle` & `BentoTheme`)."""

    heading: str
    title: str
    badge: str = ""
    subtitle: str = ""
    fields: Sequence[tuple[str, str]] = ()
    bullets: Sequence[str] = ()
    footer_hint: str = ""
    width: int = 64
    min_height: int = 0

    def render(self) -> str:
        thm = get_active_theme()
        look = get_active_look_style()
        outer_w = max(42, self.width)
        inner_w = outer_w - 2
        bc = fg_hex(thm.primary)
        cc = fg_hex(thm.cream)
        tc = fg_hex(TEXT_SECONDARY)
        v_ch = look.vert

        top_span = f" {fg_hex(thm.primary)}印 {cc}{ANSI_BOLD}{self.heading}{ANSI_NORMAL_INTENSITY}{bc} "
        dashes = max(1, inner_w - 1 - visual_cell_width(top_span))
        top_ln = f"{bc}{look.tl}{look.horiz}{top_span}{look.horiz * dashes}{look.tr}{ANSI_RESET}"
        div_ln = f"{bc}{look.mid_l}{look.horiz * inner_w}{look.mid_r}{ANSI_RESET}"
        bot_ln = f"{bc}{look.bl}{look.horiz * inner_w}{look.br}{ANSI_RESET}"

        badge_str = f"{fg_hex(thm.secondary)}[{self.badge}]{ANSI_RESET}" if self.badge else ""
        left_title = f"  {cc}{ANSI_BOLD}{self.title}{ANSI_RESET}"
        gap = " " * max(1, inner_w - visual_cell_width(left_title) - visual_cell_width(badge_str) - 2)
        rows: list[str] = [
            _pad_card_row("", inner_w, bc, v_ch),
            _pad_card_row(f"{left_title}{gap}{badge_str}  ", inner_w, bc, v_ch),
        ]
        if self.subtitle:
            rows.append(_pad_card_row(f"  {tc}{self.subtitle}{ANSI_RESET}", inner_w, bc, v_ch))
        if self.fields:
            rows.append(div_ln)
            for k_txt, v_txt in self.fields:
                rows.append(
                    _pad_card_row(
                        f"  {tc}{k_txt:<16}{ANSI_RESET} {cc}{v_txt}{ANSI_RESET}",
                        inner_w,
                        bc,
                        v_ch,
                    )
                )
        if self.bullets:
            rows.append(div_ln)
            for b_txt in self.bullets:
                rows.append(_pad_card_row(f"  {fg_hex(thm.focus)}•{ANSI_RESET} {tc}{b_txt}{ANSI_RESET}", inner_w, bc, v_ch))
        if self.footer_hint:
            rows.append(div_ln)
            rows.append(_pad_card_row(f"  {fg_hex(thm.action)}▸ {self.footer_hint}{ANSI_RESET}", inner_w, bc, v_ch))
        while len(rows) + 2 < self.min_height:
            rows.insert(-1 if self.footer_hint else len(rows), _pad_card_row("", inner_w, bc, v_ch))
        return "\n".join([top_ln, *rows, bot_ln])


@dataclass
class TuiItem:
    """Declarative menu row supporting toggles, icons, callbacks, hotkeys, and live right-pane previews."""

    label: str
    description: str = ""
    toggle: bool | str | None = None  # None = action item; bool or "ok"|"warning"|"error"|"off" = toggle pill
    icon: str = "▸"
    icon_role: str = "action"  # "action" | "focus" | "secondary" | "primary" | "green"
    brand_glyph: str = ""
    disabled: bool = False
    preview: str | TuiCard | Callable[[], str | TuiCard] | None = None
    on_select: Callable[[ScreenContext], None] | None = None
    on_toggle: Callable[[ScreenContext], None] | None = None
    value: Any = None


@dataclass
class TuiSection:
    """Declarative titled section container in a `TuiApp` screen."""

    badge: str
    title: str
    items: Sequence[TuiItem] = field(default_factory=tuple)


class ScreenContext:
    """Workflow & state controller passed into every `TuiApp` screen builder and action callback."""

    def __init__(self, app: TuiApp) -> None:
        self._app = app
        self.state: dict[str, Any] = app.state

    def push(self, screen_name: str) -> None:
        """Navigate forward onto nested workflow screen `screen_name`."""
        self._app._stack.append(screen_name)

    def pop(self) -> None:
        """Return to the previous workflow screen (or exit if at root)."""
        if len(self._app._stack) > 1:
            self._app._stack.pop()
        else:
            self._app._exit_requested = True

    def replace(self, screen_name: str) -> None:
        """Replace the current workflow screen in place."""
        if self._app._stack:
            self._app._stack[-1] = screen_name
        else:
            self._app._stack.append(screen_name)

    def exit_app(self) -> None:
        """Exit the entire TUI application immediately."""
        self._app._exit_requested = True

    def prompt(self, title: str, *, placeholder: str = "", initial: str = "") -> str | None:
        """Run an inline themed text-input workflow step and return user input (or `None` if cancelled)."""
        return self._app.prompt_text(title, placeholder=placeholder, initial=initial)

    def checklist(
        self,
        title: str,
        choices: Sequence[tuple[str, str, str]],
        *,
        initial_selected: Collection[str] = (),
    ) -> list[str] | None:
        """Run an interactive multi-select checklist (`[(id, label, description), ...]`) and return chosen IDs."""
        return self._app.run_checklist(title, choices, initial_selected=initial_selected)

    def pager(self, title: str, content: str, *, allow_json_toggle: bool = False) -> None:
        """Open a scrollable document/spec pager (with optional `j` Formatted <-> Raw JSON toggle)."""
        self._app.show_pager(title, content, allow_json_toggle=allow_json_toggle)

    def open_appearance_studio(self) -> None:
        """Open the built-in LookStyle + Theme + Wagara + Rain Studio."""
        self._app.run_appearance_studio()

    def confirm(self, title: str, prompt_text: str) -> bool:
        """Run an inline LookStyle confirmation prompt (`True` if confirmed, `False` if cancelled)."""
        return self._app.confirm_action(title, prompt_text)


class TuiApp:
    """Standalone declarative TUI framework with LookStyles, Craft Themes, Wagara Shaders & Workflows."""

    def __init__(
        self,
        title: str,
        *,
        brand_glyph: str = "狸",
        look_style: str = DEFAULT_LOOK_STYLE_ID,
        theme: str = DEFAULT_THEME_ID,
        background: str = DEFAULT_BACKGROUND_ID,
        wave_animation: bool = True,
        wave_count: int = DEFAULT_WAVE_COUNT,
        rain_intensity: str = DEFAULT_RAIN_INTENSITY,
        enable_appearance_studio: bool = True,
        footer_slots: Sequence[FooterSlot] | None = None,
        version_badge: str = TANUKURA_TUI_FOOTER_LABEL,
        config_path: Path | None = None,
        initial_state: dict[str, Any] | None = None,
        capabilities: TerminalCapabilities | None = None,
        size: Callable[[], tuple[int, int]] | None = None,
        output: IO[str] | None = None,
        key_source: Callable[[], str] | None = None,
    ) -> None:
        self.title = title
        self.brand_glyph = brand_glyph
        self.enable_appearance_studio = enable_appearance_studio
        self.config_path = config_path
        self.state: dict[str, Any] = dict(initial_state or {})
        self._screens: dict[str, tuple[str | None, Callable[[ScreenContext], Sequence[TuiSection]]]] = {}
        self._dashboards: dict[
            str,
            tuple[
                str | None,
                tuple[DataSource[Any], ...],
                Callable[[ScreenContext], DashboardSpec | Sequence[TileSpec]],
            ],
        ] = {}
        self._dashboard_states: dict[str, DashboardCursorState] = {}
        self._root_screen: str | None = None
        self._stack: list[str] = []
        self._cursors: dict[str, tuple[int, list[int]]] = {}
        self._exit_requested = False
        self._custom_themes: dict[str, BentoTheme] = {}

        self._size = size
        self._output = output
        self._key_source = key_source

        if capabilities is not None:
            set_active_capabilities(capabilities)

        self._slot_tuples: tuple[tuple[str, str, str], ...] = (
            tuple((s.id, s.key, s.label) for s in footer_slots)
            if footer_slots is not None
            else DEFAULT_APP_SLOTS
        )

        set_footer_version_text(version_badge)
        set_active_look_style(look_style)
        if theme in BUILTIN_THEMES:
            set_active_appearance(BUILTIN_THEMES[theme], background, look_style)
        set_wave_animation_enabled(wave_animation)
        if wave_count in WAVE_COUNT_ORDER:
            set_wave_count(wave_count)
        if rain_intensity in SHIPPO_RAIN_LEVELS:
            set_rain_intensity(rain_intensity)
        self._load_persisted_appearance()

    def _load_persisted_appearance(self) -> None:
        if self.config_path is None or not self.config_path.exists():
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            for tid, tdict in (raw.get("custom_themes") or {}).items():
                if isinstance(tid, str) and tid not in BUILTIN_THEMES and isinstance(tdict, dict):
                    self._custom_themes[tid] = build_custom_theme_from_dict(tid, tdict)
            look = str(raw.get("look_style") or get_active_look_id())
            if look in LOOK_STYLES:
                set_active_look_style(look)
            bg = str(raw.get("background_style") or get_active_background_id())
            tid = str(raw.get("theme") or DEFAULT_THEME_ID)
            thm = BUILTIN_THEMES.get(tid) or self._custom_themes.get(tid) or BUILTIN_THEMES[DEFAULT_THEME_ID]
            set_active_appearance(thm, bg if bg in WAGARA_BACKGROUNDS else DEFAULT_BACKGROUND_ID)
            if isinstance(raw.get("wave_animation"), bool):
                set_wave_animation_enabled(raw["wave_animation"])
            if isinstance(raw.get("wave_count"), int) and raw["wave_count"] in WAVE_COUNT_ORDER:
                set_wave_count(raw["wave_count"])
            if raw.get("rain_intensity") in SHIPPO_RAIN_LEVELS:
                set_rain_intensity(str(raw["rain_intensity"]))
        except Exception:
            pass

    def _save_persisted_appearance(self) -> None:
        if self.config_path is None:
            return
        payload = {
            "look_style": get_active_look_id(),
            "theme": get_active_theme().id,
            "background_style": get_active_background_id(),
            "wave_animation": is_wave_animation_enabled(),
            "wave_count": get_wave_count(),
            "rain_intensity": get_rain_intensity(),
            "custom_themes": {k: v.to_dict() for k, v in self._custom_themes.items()},
        }
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass

    def screen(
        self,
        name: str,
        *,
        title: str | None = None,
        root: bool = False,
    ) -> Callable[[Callable[[ScreenContext], Sequence[TuiSection]]], Callable[[ScreenContext], Sequence[TuiSection]]]:
        """Decorator registering a declarative workflow screen on this `TuiApp`."""

        def _register(fn: Callable[[ScreenContext], Sequence[TuiSection]]) -> Callable[[ScreenContext], Sequence[TuiSection]]:
            self._screens[name] = (title, fn)
            if root or self._root_screen is None:
                self._root_screen = name
            return fn

        return _register

    def dashboard(
        self,
        name: str,
        *,
        title: str | None = None,
        sources: Sequence[DataSource[Any]] = (),
        root: bool = False,
    ) -> Callable[
        [Callable[[ScreenContext], DashboardSpec | Sequence[TileSpec]]],
        Callable[[ScreenContext], DashboardSpec | Sequence[TileSpec]],
    ]:
        """Decorator registering a multi-tile Command Center Dashboard screen on this `TuiApp`."""

        def _register(
            fn: Callable[[ScreenContext], DashboardSpec | Sequence[TileSpec]],
        ) -> Callable[[ScreenContext], DashboardSpec | Sequence[TileSpec]]:
            self._dashboards[name] = (title, tuple(sources), fn)
            if root or self._root_screen is None:
                self._root_screen = name
            return fn

        return _register

    def _coerce_dashboard_spec(
        self,
        raw: DashboardSpec | Sequence[TileSpec],
        default_name: str,
    ) -> DashboardSpec:
        if isinstance(raw, DashboardSpec):
            return raw
        return DashboardSpec(views=(DashboardView(name=default_name, tiles=tuple(raw)),))

    def confirm_action(self, title: str, prompt_text: str) -> bool:
        """Show a compact Yes/No confirmation menu inside workflows."""
        items = [
            BentoMenuItem(format_icon_row_label("✓", STATUS_GREEN, "Confirm & Execute"), value="yes", description=prompt_text),
            BentoMenuItem(format_icon_row_label("✗", STATUS_RED, "Cancel"), value="no", description="Return without changes"),
        ]
        cols = (self._size() if self._size else get_terminal_size())[0]
        res = BentoMenu(
            format_branded_heading(title, brand_glyph=self.brand_glyph),
            items,
            box_kanji="確認",
            box_heading="CONFIRM",
            footer_fn=lambda _it, el: format_fixed_footer_bar(
                title,
                {"move", "select", "back", "exit"},
                elapsed_sec=el,
                slots=self._slot_tuples,
                brand_glyph=self.brand_glyph,
            ),
            list_width=compute_responsive_list_width(cols),
            preview=lambda _it: TuiCard(
                heading="CONFIRMATION",
                title=title,
                badge="SAFETY GATE",
                subtitle=prompt_text,
                footer_hint="Enter confirms · Esc cancels",
            ).render(),
            key_handlers={
                "y": lambda _m, _it: BentoMenuResult(item=items[0]),
                "n": lambda _m, _it: BentoMenuResult(cancelled=True),
                "ctrl-q": lambda _m, _it: BentoMenuResult(item=BentoMenuItem("", value="__exit__")),
            },
            output=self._output,
            key_source=self._key_source,
            size=self._size,
        ).run()
        if res.item is not None and res.item.value == "__exit__":
            self._exit_requested = True
            return False
        return bool(not res.cancelled and res.item is not None and res.item.value == "yes")

    def render_snapshot(
        self,
        screen_name: str | None = None,
        *,
        cols: int = 140,
        rows: int = 36,
        plain: bool = False,
        view_index: int = 0,
    ) -> list[str]:
        """Headlessly render a single `(cols, rows)` frame of any registered `@app.dashboard` or `@app.screen`."""
        target = screen_name or self._root_screen
        if target is None:
            raise RuntimeError("No screens or dashboards registered on TuiApp.")
        ctx = ScreenContext(self)

        if target in self._dashboards:
            d_title, d_sources, d_builder = self._dashboards[target]
            spec = self._coerce_dashboard_spec(d_builder(ctx), d_title or self.title)
            snap_state = DashboardCursorState(view_index=view_index)
            runner = BentoDashboardRunner(
                d_title or self.title,
                spec,
                screen_ctx=ctx,
                extra_sources=d_sources,
                brand_glyph=self.brand_glyph,
                enable_appearance_studio=self.enable_appearance_studio,
                state_holder=snap_state,
                size=lambda: (cols, rows),
            )
            runner._scheduler.prime_all()
            frame = runner.render_frame(cols=cols, rows=rows)
            return [strip_ansi(ln) for ln in frame] if plain else frame

        if target not in self._screens:
            raise KeyError(f"Unknown screen or dashboard {target!r}.")

        scr_title, builder = self._screens[target]
        decl_sections = list(builder(ctx))
        bento_secs: list[BentoSection] = []
        item_lookup: list[list[TuiItem]] = []
        for ds in decl_sections:
            if not ds.items:
                continue
            t_list = list(ds.items)
            item_lookup.append(t_list)
            bento_secs.append(
                BentoSection(
                    ds.badge,
                    ds.title,
                    [
                        BentoMenuItem(
                            self._format_tui_item(ti),
                            value=(len(item_lookup) - 1, idx_i),
                            description=ti.description,
                            disabled=ti.disabled,
                        )
                        for idx_i, ti in enumerate(t_list)
                    ],
                )
            )
        menu = BentoSectionMenu(
            format_branded_heading(scr_title or self.title, brand_glyph=self.brand_glyph),
            bento_secs,
            footer_fn=lambda _it, s_i, el: format_fixed_footer_bar(
                bento_secs[min(s_i, len(bento_secs) - 1)].heading.title() if bento_secs else target,
                {"tab", "move", "select", "toggle", "exit"},
                elapsed_sec=el,
                slots=self._slot_tuples,
                brand_glyph=self.brand_glyph,
            ),
            list_width=compute_responsive_list_width(cols),
            preview=lambda bm_it, _si: (
                self._resolve_preview(item_lookup[bm_it.value[0]][bm_it.value[1]])
                if isinstance(bm_it.value, tuple) and len(bm_it.value) == 2
                else ""
            ),
            size=lambda: (cols, rows),
        )
        frame = menu._frame()
        return [strip_ansi(ln) for ln in frame] if plain else frame

    def appearance_studio_item(self, label: str = "Appearance, Look & Wagara Studio") -> TuiItem:
        """Drop-in `TuiItem` that opens the LookStyle + Theme + Wagara + Rain Studio."""
        thm = get_active_theme()
        look = get_active_look_style()
        bg_spec = WAGARA_BACKGROUNDS[get_active_background_id()]
        return TuiItem(
            label=f"{label} ({look.kanji}·{thm.kanji}·{bg_spec.kanji})",
            description="Switch Bento/Urushi/Wagara/Shōji look, themes & shaders ('t')",
            icon="彩",
            icon_role="primary",
            preview=lambda: "\n".join(
                render_appearance_bento_card(
                    get_active_theme(),
                    WAGARA_BACKGROUNDS[get_active_background_id()],
                    card_width=66,
                    card_height=42,
                    is_active=True,
                )
            ),
            on_select=lambda ctx: ctx.open_appearance_studio(),
        )

    def _color_for_role(self, role: str) -> str:
        thm = get_active_theme()
        return {
            "action": thm.action,
            "focus": thm.focus,
            "secondary": thm.secondary,
            "primary": thm.primary,
            "green": STATUS_GREEN,
        }.get(role, thm.action)

    def _format_tui_item(self, it: TuiItem) -> str:
        if it.toggle is not None:
            health = (it.toggle if isinstance(it.toggle, str) else ("ok" if it.toggle else "off"))
            return format_cartridge_row_label(it.label, health, brand_glyph=it.brand_glyph)
        return format_icon_row_label(it.icon, self._color_for_role(it.icon_role), it.label)

    def _resolve_preview(self, it: TuiItem) -> str:
        p = it.preview() if callable(it.preview) else it.preview
        if isinstance(p, TuiCard):
            return p.render()
        if isinstance(p, str):
            return p
        return render_bento_header_box("TANUKURA · TUI", it.label, brand_glyph=self.brand_glyph)[0]

    def prompt_text(self, title: str, *, placeholder: str = "", initial: str = "") -> str | None:
        res = BentoTextInput(
            format_branded_heading(title, brand_glyph=self.brand_glyph),
            footer_fn=lambda el: format_fixed_footer_bar(
                "Input",
                {"select", "back", "exit"},
                elapsed_sec=el,
                slots=self._slot_tuples,
                brand_glyph=self.brand_glyph,
            ),
            initial=initial,
            placeholder=placeholder,
            key_handlers={"ctrl-q": lambda _ti: BentoTextInputResult(cancelled=True, key="__exit__")},
            output=self._output,
            key_source=self._key_source,
            size=self._size,
        ).run()
        if res.key == "__exit__":
            self._exit_requested = True
            return None
        if res.cancelled:
            return None
        return (res.value or "").strip()

    def show_pager(self, title: str, content: str, *, allow_json_toggle: bool = False) -> None:
        cols = (self._size() if self._size else get_terminal_size())[0]
        json_lines = render_highlighted_json(title, content) if allow_json_toggle else None
        fmt_lines = render_formatted_standards(title, content, width=max(56, cols - 6)) if allow_json_toggle else (content.splitlines() or ["(empty)"])
        slots_active = {"move", "json", "back", "exit"} if allow_json_toggle else {"move", "back", "exit"}
        res = BentoPager(
            format_branded_heading(title, brand_glyph=self.brand_glyph),
            fmt_lines,
            json_lines=json_lines,
            footer_fn=lambda el, in_j: format_fixed_footer_bar(
                f"{title} (JSON)" if in_j else title,
                slots_active,
                elapsed_sec=el,
                slots=self._slot_tuples,
                brand_glyph=self.brand_glyph,
            ),
            key_handlers={"ctrl-q": lambda _p: BentoPagerResult(key="__exit__")},
            output=self._output,
            key_source=self._key_source,
            size=self._size,
        ).run()
        if res.key == "__exit__":
            self._exit_requested = True

    def run_checklist(
        self,
        title: str,
        choices: Sequence[tuple[str, str, str]],
        *,
        initial_selected: Collection[str] = (),
    ) -> list[str] | None:
        selected = set(initial_selected)
        cursor = 0
        while not self._exit_requested:
            items: list[BentoMenuItem] = []
            for cid, clabel, cdesc in choices:
                items.append(
                    BentoMenuItem(
                        format_cartridge_row_label(clabel, "ok" if cid in selected else "off", brand_glyph=""),
                        value=("flip", cid),
                        description=cdesc,
                    )
                )
            items.append(
                BentoMenuItem(
                    format_icon_row_label("▸", STATUS_GREEN, f"Confirm ({len(selected)} selected)"),
                    value=("save", ""),
                    description="Press Enter or 's' to confirm",
                )
            )
            cols = (self._size() if self._size else get_terminal_size())[0]
            menu = BentoMenu(
                format_branded_heading(title, brand_glyph=self.brand_glyph),
                items,
                box_kanji="選択",
                box_heading="CHECKLIST",
                footer_fn=lambda _it, el: format_fixed_footer_bar(
                    title,
                    {"move", "select", "toggle", "back", "exit"},
                    elapsed_sec=el,
                    slots=self._slot_tuples,
                    brand_glyph=self.brand_glyph,
                ),
                list_width=compute_responsive_list_width(cols),
                initial_index=cursor,
                preview=lambda _it, _s=frozenset(selected): TuiCard(
                    heading="SELECTION",
                    title=title,
                    badge=f"{len(_s)}/{len(choices)}",
                    bullets=[lbl for cid, lbl, _ in choices if cid in _s] or ["None selected"],
                    footer_hint="Space toggles · Enter on Confirm saves",
                ).render(),
                key_handlers={
                    " ": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("space", it.value))),
                    "s": lambda _m, _it: BentoMenuResult(item=BentoMenuItem("", value=("save", ""))),
                    "ctrl-q": lambda _m, _it: BentoMenuResult(item=BentoMenuItem("", value=("__exit__", ""))),
                },
                output=self._output,
                key_source=self._key_source,
                size=self._size,
            )
            res = menu.run()
            cursor = res.cursor_index
            if res.cancelled or res.item is None:
                return None
            act, arg = res.item.value
            if act == "__exit__":
                self._exit_requested = True
                return None
            if act == "save":
                return [cid for cid, _, _ in choices if cid in selected]
            target_id = arg[1] if (act == "space" and isinstance(arg, tuple)) else arg
            if target_id in selected:
                selected.remove(target_id)
            elif target_id:
                selected.add(target_id)
        return None

    def run_appearance_studio(self) -> None:
        """Interactive 3-Section Studio for LookStyles (`bento`/`urushi`/`wagara`/`shoji`), Themes & Wagara."""
        sec_idx = 0
        cursors = [0, 0, 3]
        notice = ""

        while not self._exit_requested:
            act_look = get_active_look_style()
            act_thm = get_active_theme()
            act_bg = WAGARA_BACKGROUNDS[get_active_background_id()]
            anim_on = is_wave_animation_enabled()
            wave_cnt = get_wave_count()
            rain_id = get_rain_intensity()
            rain_meta = SHIPPO_RAIN_LEVELS[rain_id]

            look_rows = [
                BentoMenuItem(
                    format_cartridge_row_label(f"{LOOK_STYLES[lid].kanji} {LOOK_STYLES[lid].name}", "ok" if lid == act_look.id else "off", brand_glyph=""),
                    value=("look", lid),
                    description=LOOK_STYLES[lid].subtitle,
                )
                for lid in LOOK_STYLE_ORDER
            ]
            all_themes = [*BUILTIN_THEMES.values(), *self._custom_themes.values()]
            theme_rows = [
                BentoMenuItem(
                    format_cartridge_row_label(f"{t.kanji} {t.name}", "ok" if t.id == act_thm.id else "off", brand_glyph=""),
                    value=("theme", t.id),
                    description=f"{'[BUILT-IN]' if t.builtin else '[CUSTOM]'} {t.primary}",
                )
                for t in all_themes
            ]
            wave_lbl = f"{wave_cnt} {'row' if wave_cnt == 1 else 'rows'}{' (Default)' if wave_cnt == DEFAULT_WAVE_COUNT else ''}" if anim_on else f"{wave_cnt} rows (muted)"
            bg_rows: list[BentoMenuItem] = [
                BentoMenuItem(
                    format_cartridge_row_label("波動 Wagara Canvas Animation", "ok" if anim_on else "off", brand_glyph=""),
                    value=("anim", ""),
                    description="Toggle procedural shader motion ('a')",
                ),
                BentoMenuItem(
                    format_icon_row_label("≈", act_thm.focus, f"波数 Seigaiha Wave Rows: {wave_lbl}"),
                    value=("waves", ""),
                    description="Cycle 1 → 2 [Default] → 3 → 4 random rows @ 0.5–8s ('w')",
                ),
                BentoMenuItem(
                    format_icon_row_label("◈", STATUS_RED if rain_id == "downpour" else act_thm.focus, f"雨量 Shippō Rain: {rain_meta['kanji']} {rain_meta['label']}"),
                    value=("rain", ""),
                    description="Cycle Mist → Sprinkles → Shower → Storm → Downpour ('r')",
                ),
            ]
            for b in WAGARA_BACKGROUNDS.values():
                bg_rows.append(
                    BentoMenuItem(
                        format_cartridge_row_label(f"{b.kanji} {b.name}", "ok" if b.id == act_bg.id else "off", brand_glyph=""),
                        value=("bg", b.id),
                        description=b.subtitle,
                    )
                )

            sections = [
                BentoSection("様式", "LOOK & FRAME STYLES (Bento · Urushi · Wagara · Shōji)", look_rows),
                BentoSection("色彩", "COLOR THEMES (5 Craft Palettes)", theme_rows),
                BentoSection("和柄", "WAGARA SHADERS & MOTION ('a' anim · 'w' waves · 'r' rain)", bg_rows),
            ]
            t_map = {t.id: t for t in all_themes}
            cols = (self._size() if self._size else get_terminal_size())[0]
            lw = compute_responsive_list_width(cols)
            cw = max(50, min(70, cols - lw - 16))

            def _prev(
                it: BentoMenuItem,
                _si: int,
                _al: Any = act_look,
                _at: BentoTheme = act_thm,
                _ab: Any = act_bg,
                _nt: str = notice,
                _tm: dict[str, BentoTheme] = t_map,
                _cw: int = cw,
            ) -> str:
                v = it.value
                if isinstance(v, tuple) and len(v) == 2 and v[0] in ("space", "l_key", "a_key", "w_key", "r_key", "__exit__"):
                    v = v[1]
                k, arg = v if isinstance(v, tuple) and len(v) == 2 else ("", "")
                l_spec = LOOK_STYLES.get(arg, _al) if k == "look" else _al
                t_spec = _tm.get(arg, _at) if k == "theme" else _at
                b_spec = WAGARA_BACKGROUNDS.get(arg, _ab) if k == "bg" else _ab
                mode = "look" if k == "look" else ("background" if k == "bg" else "theme")
                card = render_appearance_bento_card(
                    t_spec,
                    b_spec,
                    card_width=_cw,
                    card_height=42,
                    is_active=(l_spec.id == _al.id and t_spec.id == _at.id and b_spec.id == _ab.id),
                    focus_mode=mode,
                    look_spec=l_spec,
                )
                return (f"{paint(STATUS_YELLOW, f'  ★ {_nt}')}\n" + "\n".join(card)) if _nt else "\n".join(card)

            menu = BentoSectionMenu(
                format_branded_heading("Appearance, Look & Wagara Studio", brand_glyph=self.brand_glyph),
                sections,
                footer_fn=lambda _it, s_i, el: format_fixed_footer_bar(
                    ("Studio · Look", "Studio · Themes", "Studio · Wagara")[min(s_i, 2)],
                    {"tab", "move", "select", "toggle", "back", "exit"},
                    elapsed_sec=el,
                    slots=self._slot_tuples,
                    brand_glyph=self.brand_glyph,
                ),
                list_width=lw,
                initial_section=sec_idx,
                initial_cursors=cursors,
                preview=_prev,
                key_handlers={
                    " ": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("space", it.value))),
                    "l": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("l_key", it.value))),
                    "a": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("a_key", it.value))),
                    "w": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("w_key", it.value))),
                    "r": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("r_key", it.value))),
                    "q": lambda _m, _it: BentoMenuResult(cancelled=True),
                    "ctrl-q": lambda _m, _it: BentoMenuResult(item=BentoMenuItem("", value=("__exit__", ""))),
                },
                output=self._output,
                key_source=self._key_source,
                size=self._size,
            )
            res = menu.run()
            sec_idx = res.section_index
            cursors = menu.cursors
            notice = ""
            if res.cancelled or res.item is None:
                return
            raw = res.item.value
            act, target = (raw[0], raw[1]) if (isinstance(raw, tuple) and len(raw) == 2 and raw[0] in ("space", "l_key", "a_key", "w_key", "r_key", "__exit__")) else ("enter", raw)
            if act == "__exit__":
                self._exit_requested = True
                return
            if act == "l_key":
                nxt_l = LOOK_STYLE_ORDER[(LOOK_STYLE_ORDER.index(act_look.id) + 1) % len(LOOK_STYLE_ORDER)]
                set_active_look_style(nxt_l)
                notice = f"Look Style -> {LOOK_STYLES[nxt_l].name}"
            elif act == "a_key" or target == ("anim", ""):
                set_wave_animation_enabled(not anim_on)
                notice = f"Wagara Animation -> {'ON' if not anim_on else 'OFF'}"
            elif act == "w_key" or target == ("waves", ""):
                nxt_w = WAVE_COUNT_ORDER[(WAVE_COUNT_ORDER.index(wave_cnt) + 1) % len(WAVE_COUNT_ORDER)]
                set_wave_count(nxt_w)
                if not anim_on:
                    set_wave_animation_enabled(True)
                notice = f"Seigaiha Wave Rows -> {nxt_w} (random 0.5–8s intervals)"
            elif act == "r_key" or target == ("rain", ""):
                nxt_r = RAIN_INTENSITY_ORDER[(RAIN_INTENSITY_ORDER.index(rain_id) + 1) % len(RAIN_INTENSITY_ORDER)]
                set_rain_intensity(nxt_r)
                notice = f"Shippō Rain -> {SHIPPO_RAIN_LEVELS[nxt_r]['label']}"
            elif isinstance(target, tuple) and target[0] == "look":
                set_active_look_style(str(target[1]))
                notice = f"Look Style -> {LOOK_STYLES[str(target[1])].name}"
            elif isinstance(target, tuple) and target[0] == "theme" and str(target[1]) in t_map:
                set_active_appearance(theme=t_map[str(target[1])])
                notice = f"Theme -> {t_map[str(target[1])].name}"
            elif isinstance(target, tuple) and target[0] == "bg":
                set_active_appearance(background_id=str(target[1]))
                notice = f"Wagara -> {WAGARA_BACKGROUNDS[str(target[1])].name}"
            self._save_persisted_appearance()

    def run(self, *, use_terminal_session: bool | None = None) -> dict[str, Any]:
        """Run the declarative workflow & dashboard event loop until the user exits; returns `app.state`."""
        if (not self._screens and not self._dashboards) or self._root_screen is None:
            raise RuntimeError("No screens or dashboards registered on TuiApp. Use `@app.screen` or `@app.dashboard` first.")
        self._stack = [self._root_screen]
        self._exit_requested = False
        ctx = ScreenContext(self)

        enter_session = (self._output is None and self._key_source is None) if use_terminal_session is None else use_terminal_session

        def _loop() -> None:
            while self._stack and not self._exit_requested:
                cur_name = self._stack[-1]

                if cur_name in self._dashboards:
                    d_title, d_sources, d_builder = self._dashboards[cur_name]
                    spec = self._coerce_dashboard_spec(d_builder(ctx), d_title or self.title)
                    d_state = self._dashboard_states.setdefault(cur_name, DashboardCursorState())
                    stack_depth_before = len(self._stack)
                    runner = BentoDashboardRunner(
                        d_title or self.title,
                        spec,
                        screen_ctx=ctx,
                        extra_sources=d_sources,
                        brand_glyph=self.brand_glyph,
                        enable_appearance_studio=self.enable_appearance_studio,
                        can_go_back=(len(self._stack) > 1),
                        on_open_studio=self.run_appearance_studio,
                        should_yield=lambda _n=cur_name, _d=stack_depth_before: (
                            self._exit_requested
                            or not self._stack
                            or self._stack[-1] != _n
                            or len(self._stack) != _d
                        ),
                        state_holder=d_state,
                        output=self._output,
                        key_source=self._key_source,
                        size=self._size,
                        clock=time.monotonic,
                    )
                    reason = runner.run()
                    if reason == "exit":
                        self._exit_requested = True
                        break
                    if reason == "back":
                        ctx.pop()
                    continue

                scr_title, builder = self._screens[cur_name]
                decl_sections = list(builder(ctx))
                bento_secs: list[BentoSection] = []
                item_lookup: list[list[TuiItem]] = []
                for ds in decl_sections:
                    if not ds.items:
                        continue
                    t_list = list(ds.items)
                    item_lookup.append(t_list)
                    bento_secs.append(
                        BentoSection(
                            ds.badge,
                            ds.title,
                            [
                                BentoMenuItem(
                                    self._format_tui_item(ti),
                                    value=(len(item_lookup) - 1, idx_i),
                                    description=ti.description,
                                    disabled=ti.disabled,
                                )
                                for idx_i, ti in enumerate(t_list)
                            ],
                        )
                    )

                saved_sec, saved_cur = self._cursors.get(cur_name, (0, [0] * len(bento_secs)))
                if len(saved_cur) < len(bento_secs):
                    saved_cur = [*saved_cur, *([0] * (len(bento_secs) - len(saved_cur)))]

                cols = (self._size() if self._size else get_terminal_size())[0]
                active_slots = {"tab", "move", "select", "toggle", "exit"}
                if len(self._stack) > 1:
                    active_slots.add("back")
                if self.enable_appearance_studio:
                    active_slots.add("theme")

                def _preview(bm_it: BentoMenuItem, _si: int, _lu: list[list[TuiItem]] = item_lookup) -> str:
                    v = bm_it.value
                    if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], str):
                        v = v[1]
                    if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], int):
                        return self._resolve_preview(_lu[v[0]][v[1]])
                    return ""

                key_map: dict[str, Callable[[BentoSectionMenu, BentoMenuItem], BentoMenuResult | None]] = {
                    " ": lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("__toggle__", it.value))),
                    "ctrl-q": lambda _m, _it: BentoMenuResult(item=BentoMenuItem("", value=("__exit__", None))),
                }
                if len(self._stack) == 1:
                    key_map["q"] = lambda _m, _it: BentoMenuResult(cancelled=True)
                if self.enable_appearance_studio:
                    key_map["t"] = lambda _m, it: BentoMenuResult(item=BentoMenuItem("", value=("__studio__", it.value)))

                menu = BentoSectionMenu(
                    format_branded_heading(scr_title or self.title, brand_glyph=self.brand_glyph),
                    bento_secs,
                    footer_fn=lambda _it, s_i, el, _bs=bento_secs, _as=active_slots, _cn=cur_name: format_fixed_footer_bar(
                        _bs[min(s_i, len(_bs) - 1)].heading.title() if _bs else _cn,
                        _as,
                        elapsed_sec=el,
                        slots=self._slot_tuples,
                        brand_glyph=self.brand_glyph,
                    ),
                    list_width=compute_responsive_list_width(cols),
                    initial_section=saved_sec,
                    initial_cursors=saved_cur,
                    preview=_preview,
                    key_handlers=key_map,
                    output=self._output,
                    key_source=self._key_source,
                    size=self._size,
                    clock=time.monotonic,
                )
                res = menu.run()
                self._cursors[cur_name] = (res.section_index, menu.cursors)

                if res.cancelled or res.item is None:
                    ctx.pop()
                    continue

                val = res.item.value
                act = "__select__"
                coords = val
                if isinstance(val, tuple) and len(val) == 2 and isinstance(val[0], str):
                    act, coords = val

                if act == "__exit__":
                    self._exit_requested = True
                    break
                if act == "__studio__":
                    self.run_appearance_studio()
                    continue
                if isinstance(coords, tuple) and len(coords) == 2 and isinstance(coords[0], int):
                    chosen_item = item_lookup[coords[0]][coords[1]]
                    if act == "__toggle__":
                        if chosen_item.on_toggle is not None:
                            chosen_item.on_toggle(ctx)
                        elif chosen_item.on_select is not None:
                            chosen_item.on_select(ctx)
                    elif chosen_item.on_select is not None:
                        chosen_item.on_select(ctx)
                    elif chosen_item.on_toggle is not None:
                        chosen_item.on_toggle(ctx)

        if enter_session:
            with bento_terminal_session():
                _loop()
        else:
            _loop()
        return self.state

    async def run_async(self, *, use_terminal_session: bool | None = None) -> dict[str, Any]:
        """Run the TUI safely inside an active `asyncio` loop (e.g. `pydantic-ai-pax` / Code Puppy v1.0)."""
        return await asyncio.to_thread(self.run, use_terminal_session=use_terminal_session)


BentoApp = TuiApp
