"""`RomGeniePanel` — The dedicated `ROM GENIE` drawer tab (`tanukura-tui`).

Interactive workshop for configuring, searching, grouping, creating, auditing, and hot-swapping
per-cartridge **Cheat Codes** (including all 277 official open-source ComfyUI workflow templates,
6 multi-host VRAM placements across 5060 Ti + Dual GB10 Sparks, per-host missing-model warnings,
and local/LAN Agent API + MCP contracts).

Zero external dependencies: pure stdlib Python + `tanukura_tui` primitives.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from tanukura_tui.braille_art import BraillePreview
from tanukura_tui.canvas import default_role_sgr
from tanukura_tui.cartridge import CartridgeLibrary, CartridgeSpec
from tanukura_tui.compute import DiskVolume
from tanukura_tui.compute_view import (
    BENTO_MAX_OUTER_WIDTH,
    LEGEND_GAP_COLS,
    LEGEND_MIN_SIDE_BY_SIDE_WIDTH,
    LEGEND_OUTER_WIDTH,
)
from tanukura_tui.console_deck import (
    _CHEAT_BLUE_HEX,
    _GENIE_LIME_BG,
    _GENIE_LIME_FG,
    _GENIE_RED_BG,
    _GENIE_RED_FG,
    _GENIE_SHELL_FG,
    _GENIE_WHITE_FG,
    ConsoleDeckState,
    _bento_box,
    _pad,
    render_model_download_bento,
    render_output_viewer_bento,
    render_template_preview_bento,
)
from tanukura_tui.rom_genie import (
    COMPUTE_PLACEMENTS,
    LLM_CONCURRENCY_PRESETS,
    LLM_CONTEXT_PRESETS,
    LLM_EVAL_BATCH_PRESETS,
    LLM_MAX_TOKENS_PRESETS,
    LLM_REASONING_EFFORT_PRESETS,
    LLM_TEMPERATURE_PRESETS,
    LLM_TOP_P_PRESETS,
    SPARK_ATTENTIONS,
    UNSLOTH_BASE_MODEL_PRESETS,
    UNSLOTH_EPOCH_PRESETS,
    UNSLOTH_EXPORT_PRESETS,
    UNSLOTH_LORA_RANK_PRESETS,
    UNSLOTH_LR_PRESETS,
    UNSLOTH_METHOD_PRESETS,
    UNSLOTH_QUANT_PRESETS,
    UNSLOTH_SEQ_LEN_PRESETS,
    CheatCode,
    CheatModelDep,
    GeneratedOutput,
    HostModelAudit,
    ModelDownloadJob,
    ModelPipelinePlan,
    group_cheat_codes,
    placement_preset,
    search_cheat_codes,
)
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    apply_canvas_circle_pattern,
    fg_hex,
    get_active_theme,
    visual_cell_width,
)

_DIFFUSION_HOSTS: tuple[str, ...] = ("spire-gpu", "spark-a", "spark-b", "spark-tp2")
_SINGLE_HOSTS: tuple[str, ...] = ("spire-gpu", "spark-a", "spark-b")
_RESERVE_PRESETS: tuple[int, ...] = (4, 8, 12, 16)
_FAVORITE_KEYS: tuple[str, ...] = ("alt-f", "alt+f", "m-f", "meta+f", "\x1bf")
_BENTO_JUMP_KEYS: tuple[str, ...] = ("shift-tab", "backtab", "s-tab", "\x1b[z")
_AUDIT_BENTO_OUTER_HEIGHT: int = 26
_AUDIT_BENTO_BODY_ROWS: int = _AUDIT_BENTO_OUTER_HEIGHT - 2  # top + bottom borders
_CATALOG_MAX_BODY_ROWS: int = 36

__all__ = ["RomGeniePanel"]


def _clip_plain_cells(text: str, width: int) -> str:
    """Clip plain unstyled text to at most `width` terminal visual cells (no ANSI codes added)."""
    w = max(0, int(width))
    if w == 0:
        return ""
    out: list[str] = []
    used = 0
    for ch in text:
        cw = visual_cell_width(ch)
        if used + cw > w:
            break
        out.append(ch)
        used += cw
    return "".join(out)


def _marquee_pad(
    text: str,
    width: int,
    now_ts: float,
    *,
    hold_start_s: float = 1.5,
    hold_end_s: float = 1.2,
    chars_per_sec: float = 4.0,
) -> str:
    """Render `text` into exact `width` cells; smoothly scroll horizontally when it overflows."""
    w = max(0, int(width))
    if w == 0:
        return ""
    clean = str(text or "")
    vw = visual_cell_width(clean)
    if vw <= w:
        return clean + " " * (w - vw)

    # Find the earliest character index whose suffix fits completely inside `w` cells.
    max_start = 0
    for idx in range(1, len(clean) + 1):
        max_start = idx
        if visual_cell_width(clean[idx:]) <= w:
            break
    steps = max(1, max_start)
    speed = max(0.5, float(chars_per_sec))
    scroll_dur = steps / speed
    cycle = hold_start_s + scroll_dur + hold_end_s
    phase = max(0.0, float(now_ts)) % cycle
    if phase < hold_start_s:
        start_idx = 0
    elif phase < hold_start_s + scroll_dur:
        start_idx = min(steps, int((phase - hold_start_s) * speed))
    else:
        start_idx = steps

    window = _clip_plain_cells(clean[start_idx:], w)
    return window + " " * max(0, w - visual_cell_width(window))


def _clip_pad(text: str, width: int, *, right: bool = False) -> str:
    """Clip plain text to `width` visual cells (with `…`) and pad to exact `width`."""
    w = max(0, int(width))
    if w == 0:
        return ""
    clean = str(text or "")
    vw = visual_cell_width(clean)
    if vw > w:
        if w == 1:
            clean = "…"
            vw = 1
        else:
            clean = _clip_plain_cells(clean, w - 1) + "…"
            vw = visual_cell_width(clean)
    pad = max(0, w - vw)
    return (" " * pad + clean) if right else (clean + " " * pad)


@dataclass
class _GenieField:
    key: str
    label: str
    kind: str  # "cycle" | "bool" | "action"
    value_text: str


class RomGeniePanel:
    """Dedicated `ROM GENIE` drawer tab for configuring Cheat Codes, Spark/5060 Ti splits & VRAM model audits."""

    def __init__(
        self,
        deck: ConsoleDeckState | None = None,
        *,
        library: CartridgeLibrary | None = None,
        models: Sequence[str] = (),
        audit_provider: Callable[[CartridgeSpec, CheatCode], tuple[HostModelAudit, ...]] | None = None,
        on_refresh_hosts: Callable[[], None] | None = None,
        disk_provider: Callable[[], tuple[DiskVolume, ...]] | None = None,
        on_resolve_models: Callable[[CartridgeSpec, CheatCode], ModelPipelinePlan] | None = None,
        on_download_models: Callable[[CartridgeSpec, CheatCode, ModelPipelinePlan], str | ModelPipelinePlan | None] | None = None,
        preview_provider: Callable[[CartridgeSpec, CheatCode, int, int], BraillePreview | None] | None = None,
        output_preview_provider: Callable[[GeneratedOutput, int, int, str], BraillePreview | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.deck = deck
        self.library = (
            library
            if library is not None
            else (deck.library if deck is not None else CartridgeLibrary())
        )
        self.models: tuple[str, ...] = tuple(str(m).strip() for m in models if str(m).strip())
        self._audit_provider = audit_provider
        self._on_refresh_hosts = on_refresh_hosts
        self._disk_provider = disk_provider
        self._on_resolve_models = on_resolve_models
        self._on_download_models = on_download_models
        self._preview_provider = preview_provider
        self._output_preview_provider = output_preview_provider
        self._clock = clock

        self.focused: bool = False
        self.focus_zone: str = "workshop"  # "workshop" | "catalog"
        self.cursor: int = 0
        self.workshop_scroll: int = 0
        self.selected_cart_id: str = ""
        self.selected_cheat_code: str = ""

        # Catalog browser state
        self.search_query: str = ""
        self.search_active: bool = False
        self.group_filter: str = "ALL"
        self.catalog_index: int = 0
        self.catalog_scroll: int = 0

        # Inline new / clone Cheat Code creation & download confirmation state
        self.creating: bool = False
        self.creating_mode: str = "new"  # "new" | "clone"
        self.draft_name: str = ""
        self.pending_download_plan: ModelPipelinePlan | None = None
        self.last_pipeline_plan: ModelPipelinePlan | None = None
        self.status_message: str = "alt+t focus · Tab tabs · Shift+Tab bento · alt+f fav · ←/→ edit params · / search"

    # -- active cart & cheat resolution --------------------------------------
    def _current_cart(self) -> CartridgeSpec | None:
        if self.selected_cart_id:
            found = self.library.get(self.selected_cart_id)
            if found is not None:
                return found
        if self.deck is not None and self.deck.inserted is not None:
            self.selected_cart_id = self.deck.inserted.cart_id
            return self.deck.inserted
        carts = self.library.list()
        if not carts:
            return None
        # Prefer an application cart (like EASEL-COMFYUI) when nothing is seated yet
        preferred = next((c for c in carts if c.application == "comfyui"), carts[0])
        self.selected_cart_id = preferred.cart_id
        return preferred

    def _current_cheat(self, cart: CartridgeSpec | None) -> CheatCode | None:
        if cart is None or not cart.cheat_codes:
            return None
        if self.selected_cheat_code:
            found = cart.cheat_by_code(self.selected_cheat_code)
            if found is not None:
                return found
        active = cart.active_cheat
        if active is not None:
            self.selected_cheat_code = active.code
        return active

    def available_groups(self, cart: CartridgeSpec | None) -> list[str]:
        if cart is None or not cart.cheat_codes:
            return ["ALL"]
        base = ["ALL"]
        if any(c.favorite for c in cart.cheat_codes):
            base.append("FAVS")
        return [*base, *[grp for grp, _ in group_cheat_codes(cart.cheat_codes)]]

    def filtered_cheats(self, cart: CartridgeSpec | None) -> list[CheatCode]:
        if cart is None:
            return []
        grp = "" if self.group_filter == "ALL" else self.group_filter
        return search_cheat_codes(cart.cheat_codes, self.search_query, group=grp)

    def audit_cheat(self, cart: CartridgeSpec | None, cheat: CheatCode | None) -> tuple[HostModelAudit, ...]:
        if cart is None or cheat is None:
            return ()
        if self._audit_provider is not None:
            try:
                return tuple(self._audit_provider(cart, cheat))
            except Exception:  # noqa: BLE001
                return ()
        # Pure-model fallback when no live host runtime is attached (e.g. standalone unit tests)
        return tuple(
            HostModelAudit(
                host=h,
                present=len(cheat.models),
                total=len(cheat.models),
                missing=(),
                reachable=True,
                note="offline-check",
            )
            for h in cheat.placement.target_hosts
        )

    # -- mutations -----------------------------------------------------------
    def _save_cart(self, updated: CartridgeSpec) -> CartridgeSpec:
        try:
            self.library.save(updated)
        except OSError:
            pass
        self.selected_cart_id = updated.cart_id
        if self.deck is not None and self.deck.inserted is not None and self.deck.inserted.cart_id == updated.cart_id:
            self.deck.inserted = updated
        return updated

    def cycle_cartridge(self, delta: int) -> CartridgeSpec | None:
        carts = list(self.library.reload())
        if not carts:
            return None
        ids = [c.cart_id for c in carts]
        idx = ids.index(self.selected_cart_id) if self.selected_cart_id in ids else 0
        nxt = carts[(idx + delta) % len(carts)]
        self.selected_cart_id = nxt.cart_id
        self.selected_cheat_code = nxt.active_cheat_code
        self.group_filter = "ALL"
        self.search_query = ""
        self.catalog_index = 0
        self.catalog_scroll = 0
        self.cursor = 0
        self.workshop_scroll = 0
        self.status_message = f"Viewing ROM Genie for {nxt.name} ({len(nxt.cheat_codes)} cheat codes)"
        return nxt

    def cycle_cheat(self, delta: int) -> CheatCode | None:
        cart = self._current_cart()
        items = self.filtered_cheats(cart)
        if not items:
            return None
        codes = [c.code for c in items]
        idx = codes.index(self.selected_cheat_code) if self.selected_cheat_code in codes else 0
        nxt = items[(idx + delta) % len(items)]
        self.selected_cheat_code = nxt.code
        self.catalog_index = (idx + delta) % len(items)
        self.status_message = f"Selected {nxt.code} · {nxt.name}"
        return nxt

    def _update_cheat(self, updater: Callable[[CheatCode], CheatCode], *, status: str = "") -> CheatCode | None:
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        if cart is None or cheat is None:
            return None
        updated_cheat = updater(cheat)
        updated_cart = cart.with_updated_cheat(updated_cheat, activate=False)
        self._save_cart(updated_cart)
        self.selected_cheat_code = updated_cheat.code
        if status:
            self.status_message = status
        else:
            params_tag = updated_cheat.llm_params_summary()
            suffix = params_tag if (cart.application != "comfyui" and params_tag) else updated_cheat.placement.role_map_summary()
            self.status_message = f"Updated {updated_cheat.code} → {updated_cheat.placement.label} ({suffix})"
        return updated_cheat

    def _update_cheat_placement(self, updater: Callable[[CheatCode], CheatCode]) -> CheatCode | None:
        return self._update_cheat(updater)

    def apply_selected_cheat(self) -> CheatCode | None:
        """Arm the selected Cheat Code on the cartridge and trigger live hot-swap if booted on `TTS`."""
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        if cart is None or cheat is None:
            return None
        updated = cart.with_active_cheat(cheat.code)
        self._save_cart(updated)
        if self.deck is not None and self.deck.inserted is not None and self.deck.inserted.cart_id == updated.cart_id:
            self.deck.select_cheat_code(cheat.code)
            if self.deck.booted:
                self.status_message = f"★ HOT-SWAPPED {cheat.code} · {cheat.name} ({cheat.placement.label})"
            else:
                self.status_message = f"★ ARMED {cheat.code} · {cheat.name} ({cheat.placement.label})"
        else:
            self.status_message = f"★ SAVED ACTIVE {cheat.code} on {updated.name} ({cheat.placement.label})"
            if self.deck is not None and updated.application in ("comfyui", "unsloth"):
                self.deck._dismissed_manifest_key = None
                self.deck.check_active_manifest(spec=updated, cheat=cheat, force=False)
        return cheat

    def toggle_favorite_selected(self) -> CheatCode | None:
        """Toggle `favorite` on the highlighted Cheat Code, persist to TOML, and pin favorites to the top."""
        cart = self._current_cart()
        if cart is None or not cart.cheat_codes:
            return None
        cheat: CheatCode | None = None
        if self.focus_zone == "catalog":
            items = self.filtered_cheats(cart)
            if items:
                cheat = items[min(self.catalog_index, len(items) - 1)]
        if cheat is None:
            cheat = self._current_cheat(cart)
        if cheat is None:
            return None

        updated_cheat = cheat.with_favorite(not cheat.favorite)
        updated_cart = cart.with_updated_cheat(updated_cheat, activate=False)
        self._save_cart(updated_cart)
        self.selected_cheat_code = updated_cheat.code

        if self.group_filter == "FAVS" and not any(c.favorite for c in updated_cart.cheat_codes):
            self.group_filter = "ALL"

        refreshed = self.filtered_cheats(updated_cart)
        for idx, item in enumerate(refreshed):
            if item.code == updated_cheat.code:
                self.catalog_index = idx
                break
        else:
            self.catalog_index = max(0, min(self.catalog_index, max(0, len(refreshed) - 1)))

        if updated_cheat.favorite:
            self.status_message = f"★ FAVORITED {updated_cheat.code} · {updated_cheat.name} (pinned to top)"
        else:
            self.status_message = f"Unfavorited {updated_cheat.code} · {updated_cheat.name}"
        return updated_cheat

    def mint_cheat_code(self, name: str) -> CheatCode | None:
        cart = self._current_cart()
        clean = (name or "").strip()
        if cart is None or not clean:
            return None
        grp = self.group_filter if self.group_filter not in ("", "ALL", "FAVS") else "Custom"
        updated, created = cart.with_added_cheat(clean, group=grp, activate=True)
        self._save_cart(updated)
        self.selected_cheat_code = created.code
        self.status_message = f"★ MINTED {created.code} · {created.name} on {updated.name}"
        return created

    def clone_selected_cheat(self, name: str) -> CheatCode | None:
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        clean = (name or "").strip()
        if cart is None or cheat is None or not clean:
            return None
        updated, cloned = cart.with_cloned_cheat(cheat.code, clean, activate=True)
        self._save_cart(updated)
        self.selected_cheat_code = cloned.code
        self.status_message = f"★ CLONED {cheat.code} → {cloned.code} · {cloned.name} ({cloned.placement.label})"
        return cloned

    # -- workshop fields & keys ----------------------------------------------
    @staticmethod
    def _is_unsloth_cart(cart: CartridgeSpec | None) -> bool:
        return cart is not None and cart.application == "unsloth"

    @staticmethod
    def _is_llm_cart(cart: CartridgeSpec | None) -> bool:
        return cart is not None and cart.application not in ("comfyui", "unsloth")

    def _unsloth_model_choices(self, cheat: CheatCode | None) -> list[str]:
        seen: list[str] = []

        def _add(val: str) -> None:
            clean = str(val or "").strip()
            if clean and clean not in seen:
                seen.append(clean)

        if cheat is not None:
            _add(cheat.setting("base_model"))
            for dep in cheat.models:
                _add(dep.name)
        for preset in UNSLOTH_BASE_MODEL_PRESETS:
            _add(preset)
        for m in self.models:
            _add(m)
        return seen or list(UNSLOTH_BASE_MODEL_PRESETS)

    def _model_choices(
        self,
        cart: CartridgeSpec | None,
        cheat: CheatCode | None,
        *,
        allow_none: bool = False,
    ) -> list[str]:
        seen: list[str] = []

        def _add(val: str) -> None:
            clean = str(val or "").strip()
            if clean and clean != "(none)" and clean not in seen:
                seen.append(clean)

        if cheat is not None:
            _add(cheat.setting("primary_model"))
            _add(cheat.setting("secondary_model"))
            for dep in cheat.models:
                _add(dep.name)
        if cart is not None:
            for role in cart.roles:
                _add(role.model)
        for m in self.models:
            _add(m)

        if allow_none:
            return ["(none)", *seen]
        return seen or ["(default)"]

    @staticmethod
    def _llm_param(cart: CartridgeSpec | None, cheat: CheatCode, key: str) -> str:
        val = cheat.setting(key)
        if val:
            return val
        primary = cart.roles[0] if (cart is not None and cart.roles) else None
        secondary = cart.roles[1] if (cart is not None and len(cart.roles) > 1) else None
        if key == "primary_model":
            return (primary.model if primary is not None and primary.model else cheat.primary_model_name) or "(default)"
        if key == "primary_host":
            return (primary.target if primary is not None and primary.target else cheat.placement.diffusion_host) or "spire-gpu"
        if key == "secondary_model":
            return secondary.model if (secondary is not None and secondary.model) else "(none)"
        if key == "secondary_host":
            return (secondary.target if secondary is not None and secondary.target else cheat.placement.aux_host) or "spire-gpu"
        if key == "enable_thinking":
            if primary is not None:
                return "true" if primary.thinking else "false"
            return "false"
        if key == "reasoning_effort":
            return "auto"
        if key == "context_length":
            return str(primary.context_length) if (primary is not None and primary.context_length) else "131072"
        if key == "max_tokens":
            return str(primary.max_tokens) if (primary is not None and primary.max_tokens) else "auto"
        if key == "temperature":
            return "auto"
        if key == "top_p":
            return "auto"
        if key == "eval_batch_size":
            return "auto"
        if key == "concurrency":
            return str(primary.concurrency) if (primary is not None and primary.concurrency) else "1"
        if key == "structured_output":
            if primary is not None:
                return "true" if primary.structured_output else "false"
            return "false"
        return ""

    @staticmethod
    def _fmt_ctx(raw: str) -> str:
        s = str(raw or "").strip()
        if s.isdigit():
            n = int(s)
            return f"{n // 1024}k" if (n >= 1024 and n % 1024 == 0) else str(n)
        return s or "auto"

    @staticmethod
    def _placement_for_llm_hosts(primary_host: str, secondary_model: str, secondary_host: str, cur_plc: object) -> object:
        ph = (primary_host or "spire-gpu").strip().lower()
        sm = (secondary_model or "").strip()
        sh = (secondary_host or ph).strip().lower()
        if not sm or sm == "(none)":
            if ph == "spark-tp2":
                return placement_preset("sparks-tp")
            if ph == "spark-a":
                return placement_preset("spark-a")
            if ph == "spark-b":
                return placement_preset("spark-b")
            return placement_preset("local-5060ti")
        hosts = {ph, sh}
        if "spire-gpu" in hosts and any(h in ("spark-a", "spark-b", "spark-tp2") for h in hosts):
            mode = "hybrid-5060ti-sparks"
        elif ph == "spark-tp2" and sh == "spark-tp2":
            mode = "sparks-tp"
        elif ph != sh and all(h in ("spark-a", "spark-b", "spark-tp2") for h in hosts):
            mode = "sparks-split"
        elif ph == "spark-a":
            mode = "spark-a"
        elif ph == "spark-b":
            mode = "spark-b"
        else:
            mode = "local-5060ti"
        base = placement_preset(mode)
        return replace(base, diffusion_host=ph, encoder_host=ph, aux_host=sh)

    @staticmethod
    def _step(options: Sequence[object], cur: object, delta: int) -> object:
        if not options:
            return cur
        try:
            idx = list(options).index(cur)
        except ValueError:
            idx = 0
        return options[(idx + delta) % len(options)]

    def _fields(self) -> list[_GenieField]:
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        carts = self.library.list()
        cart_pos = (
            next((i + 1 for i, c in enumerate(carts) if cart is not None and c.cart_id == cart.cart_id), 0)
            if carts
            else 0
        )
        cart_lbl = f"{cart.name} ({cart_pos}/{len(carts)})" if cart is not None else "(no cart)"
        cheat_lbl = f"{cheat.code} · {cheat.name}" if cheat is not None else "(no cheat codes)"

        fields: list[_GenieField] = [
            _GenieField("cartridge", "cartridge", "cycle", cart_lbl),
            _GenieField("cheat", "cheat code", "cycle", cheat_lbl),
        ]
        if cheat is not None:
            plc = cheat.placement
            if self._is_unsloth_cart(cart):
                u_base = cheat.setting("base_model", "Qwen3-4B-Instruct-2507")
                u_method = cheat.setting("method", "sft_qlora")
                u_quant = cheat.setting("quant", "4bit-nf4")
                u_rank = cheat.setting("lora_r", "32")
                u_seq = self._fmt_ctx(cheat.setting("max_seq_len", "2048"))
                u_resp = cheat.setting("train_on_responses_only", "true").lower() in ("1", "true", "yes", "on")
                u_think = cheat.setting("think_tags", "true").lower() in ("1", "true", "yes", "on")
                u_lr = cheat.setting("learning_rate", "2e-4")
                u_ep = cheat.setting("epochs", "2")
                u_exp = cheat.setting("export_format", "gguf_lora")
                u_role = cheat.setting("canon_role", "general")
                u_teacher = cheat.setting("teacher_model", "DeepSeek-V4.1-Flash-1017")
                fields.extend(
                    [
                        _GenieField("placement", "placement mode", "cycle", plc.label),
                        _GenieField("unsloth_base_model", "base model", "cycle", u_base),
                        _GenieField("unsloth_method", "train method", "cycle", u_method),
                        _GenieField("unsloth_quant", "quantization", "cycle", u_quant),
                        _GenieField("unsloth_lora_r", "lora rank (r)", "cycle", u_rank),
                        _GenieField("unsloth_seq_len", "max seq len", "cycle", u_seq),
                        _GenieField("unsloth_responses_only", "mask prompt loss", "bool", "ON" if u_resp else "OFF"),
                        _GenieField("unsloth_think_tags", "<thought> tags", "bool", "ON" if u_think else "OFF"),
                        _GenieField("unsloth_lr", "learning rate", "cycle", u_lr),
                        _GenieField("unsloth_epochs", "epochs", "cycle", u_ep),
                        _GenieField("unsloth_export", "export format", "cycle", u_exp),
                        _GenieField("unsloth_role", "canon role", "cycle", u_role),
                        _GenieField("unsloth_teacher", "teacher model", "cycle", u_teacher),
                    ]
                )
            elif self._is_llm_cart(cart):
                prim_model = self._llm_param(cart, cheat, "primary_model")
                prim_host = self._llm_param(cart, cheat, "primary_host")
                sec_model = self._llm_param(cart, cheat, "secondary_model")
                sec_host = self._llm_param(cart, cheat, "secondary_host")
                think_on = self._llm_param(cart, cheat, "enable_thinking").strip().lower() in ("1", "true", "yes", "on")
                effort = self._llm_param(cart, cheat, "reasoning_effort") or "auto"
                ctx_lbl = self._fmt_ctx(self._llm_param(cart, cheat, "context_length"))
                max_tok = self._llm_param(cart, cheat, "max_tokens") or "auto"
                temp = self._llm_param(cart, cheat, "temperature") or "auto"
                top_p = self._llm_param(cart, cheat, "top_p") or "auto"
                batch = self._llm_param(cart, cheat, "eval_batch_size") or "auto"
                par = self._llm_param(cart, cheat, "concurrency") or "1"
                struct_on = self._llm_param(cart, cheat, "structured_output").strip().lower() in ("1", "true", "yes", "on")

                fields.extend(
                    [
                        _GenieField("placement", "placement mode", "cycle", plc.label),
                        _GenieField("primary_model", "primary model", "cycle", prim_model),
                        _GenieField("primary_host", "primary host", "cycle", prim_host),
                        _GenieField("secondary_model", "secondary model", "cycle", sec_model),
                    ]
                )
                if sec_model != "(none)" or plc.mode in ("sparks-split", "hybrid-5060ti-sparks"):
                    fields.append(_GenieField("secondary_host", "secondary host", "cycle", sec_host))
                fields.extend(
                    [
                        _GenieField("enable_thinking", "thinking", "bool", "ON" if think_on else "OFF"),
                        _GenieField("reasoning_effort", "reasoning effort", "cycle", effort),
                        _GenieField("context_length", "context length", "cycle", ctx_lbl),
                        _GenieField("max_tokens", "max tokens", "cycle", max_tok),
                        _GenieField("temperature", "temperature", "cycle", temp),
                        _GenieField("top_p", "top p", "cycle", top_p),
                        _GenieField("eval_batch_size", "eval batch size", "cycle", batch),
                        _GenieField("concurrency", "parallel / conc", "cycle", par),
                        _GenieField("structured_output", "structured json", "bool", "ON" if struct_on else "OFF"),
                    ]
                )
            else:
                fields.extend(
                    [
                        _GenieField("placement", "placement mode", "cycle", plc.label),
                        _GenieField("diffusion_host", "diffusion / unet", "cycle", plc.diffusion_host),
                        _GenieField("encoder_host", "text enc / vlm", "cycle", plc.encoder_host),
                        _GenieField("aux_host", "vae / pre / aux", "cycle", plc.aux_host),
                    ]
                )
                if plc.uses_sparks:
                    fields.extend(
                        [
                            _GenieField("spark_attention", "spark attention", "cycle", plc.spark_attention.upper()),
                            _GenieField("spark_reserve", "spark reserve", "cycle", f"{plc.spark_reserve_vram_gb} GB"),
                            _GenieField("spark_bf16", "spark bf16 fast", "bool", "ON" if plc.spark_bf16 else "OFF"),
                            _GenieField("spark_dynamic", "gb10 dynamicvram", "bool", "ON" if plc.spark_dynamic_vram else "OFF"),
                        ]
                    )

        is_booted = (
            self.deck is not None
            and self.deck.booted
            and self.deck.inserted is not None
            and cart is not None
            and self.deck.inserted.cart_id == cart.cart_id
        )
        apply_lbl = "★ APPLY & HOT-SWAP" if is_booted else "★ APPLY & ARM CHEAT"
        fields.append(_GenieField("apply", apply_lbl, "action", "apply template params & activate"))
        if cheat is not None:
            fields.append(_GenieField("clone_cheat", "⧉ CLONE CHEAT", "action", f"copy {cheat.code} into custom XXXX-XXXX"))
        fields.append(
            _GenieField(
                "resolve_models",
                "⛓ RESOLVE & LINK MODELS",
                "action",
                "model-mapper vault -> disk check -> cipher-crest",
            )
        )
        fields.append(_GenieField("new_cheat", "+ NEW CHEAT CODE", "action", "mint cart-unique XXXX-XXXX"))
        fields.append(_GenieField("refresh_hosts", "↻ AUDIT VRAM HOSTS", "action", "check 5060 Ti + spark-a + spark-b"))
        return fields

    def _adjust(self, field: _GenieField, delta: int) -> str:
        k = field.key
        cart = self._current_cart()
        if k == "cartridge":
            self.cycle_cartridge(delta)
            return "loaded"
        if k == "cheat":
            self.cycle_cheat(delta)
            return "nav"
        if k == "placement":
            def _apply_placement(c: CheatCode) -> CheatCode:
                next_mode = str(self._step(COMPUTE_PLACEMENTS, c.placement.mode, delta))
                new_plc = placement_preset(next_mode)
                updated = c.with_placement(new_plc)
                if self._is_llm_cart(cart):
                    updates: dict[str, str | None] = {
                        "primary_host": new_plc.diffusion_host,
                        "tp_size": "2" if next_mode == "sparks-tp" else None,
                    }
                    if next_mode in ("sparks-split", "hybrid-5060ti-sparks"):
                        updates["secondary_host"] = new_plc.aux_host
                    else:
                        updates["secondary_host"] = None
                    updated = updated.with_settings(updates)
                return updated

            self._update_cheat(_apply_placement)
            return "edit"
        if k == "unsloth_base_model":
            def _set_u_base(c: CheatCode) -> CheatCode:
                choices = self._unsloth_model_choices(c)
                cur_val = c.setting("base_model", choices[0])
                nxt = str(self._step(choices, cur_val, delta))
                repo_map = {
                    "Qwen3-4B-Instruct-2507": ("Qwen/Qwen3-4B-Instruct-2507", 7.6),
                    "unsloth/Phi-4-mini-instruct": ("unsloth/Phi-4-mini-instruct", 7.6),
                    "unsloth/Llama-3.2-3B-Instruct": ("unsloth/Llama-3.2-3B-Instruct", 6.4),
                    "unsloth/Llama-3.2-1B-Instruct": ("unsloth/Llama-3.2-1B-Instruct", 2.5),
                    "Qwen2.5-Coder-7B-Instruct": ("Qwen/Qwen2.5-Coder-7B-Instruct", 14.5),
                    "unsloth/Qwen3-1.7B": ("unsloth/Qwen3-1.7B", 3.4),
                    "unsloth/Qwen3-0.6B": ("unsloth/Qwen3-0.6B", 1.2),
                    "unsloth/gemma-3-4b-it": ("unsloth/gemma-3-4b-it", 8.0),
                }
                hf_repo, est_gb = repo_map.get(nxt, (nxt if "/" in nxt else "", 4.0))
                url = f"https://huggingface.co/{hf_repo}" if hf_repo else ""
                updated = c.with_settings({"base_model": nxt, "hf_repo": hf_repo})
                cur_dep = updated.models[0] if updated.models else CheatModelDep(nxt, "llm/safetensors")
                return replace(
                    updated,
                    size_gb=est_gb,
                    models=(replace(cur_dep, name=nxt, directory="llm/safetensors", url=url, size_gb=est_gb), *updated.models[1:]),
                )

            self._update_cheat(_set_u_base)
            return "edit"
        if k == "unsloth_method":
            self._update_cheat(
                lambda c: c.with_setting("method", str(self._step(UNSLOTH_METHOD_PRESETS, c.setting("method", "sft_qlora"), delta)))
            )
            return "edit"
        if k == "unsloth_quant":
            self._update_cheat(
                lambda c: c.with_setting("quant", str(self._step(UNSLOTH_QUANT_PRESETS, c.setting("quant", "4bit-nf4"), delta)))
            )
            return "edit"
        if k == "unsloth_lora_r":
            def _set_rank(c: CheatCode) -> CheatCode:
                nxt = str(self._step(UNSLOTH_LORA_RANK_PRESETS, c.setting("lora_r", "32"), delta))
                return c.with_settings({"lora_r": nxt, "lora_alpha": nxt})

            self._update_cheat(_set_rank)
            return "edit"
        if k == "unsloth_seq_len":
            self._update_cheat(
                lambda c: c.with_setting("max_seq_len", str(self._step(UNSLOTH_SEQ_LEN_PRESETS, c.setting("max_seq_len", "2048"), delta)))
            )
            return "edit"
        if k == "unsloth_responses_only":
            self._update_cheat(
                lambda c: c.with_setting(
                    "train_on_responses_only",
                    "false" if c.setting("train_on_responses_only", "true").lower() in ("1", "true", "yes", "on") else "true",
                )
            )
            return "edit"
        if k == "unsloth_think_tags":
            self._update_cheat(
                lambda c: c.with_setting(
                    "think_tags",
                    "false" if c.setting("think_tags", "true").lower() in ("1", "true", "yes", "on") else "true",
                )
            )
            return "edit"
        if k == "unsloth_lr":
            self._update_cheat(
                lambda c: c.with_setting("learning_rate", str(self._step(UNSLOTH_LR_PRESETS, c.setting("learning_rate", "2e-4"), delta)))
            )
            return "edit"
        if k == "unsloth_epochs":
            self._update_cheat(
                lambda c: c.with_setting("epochs", str(self._step(UNSLOTH_EPOCH_PRESETS, c.setting("epochs", "2"), delta)))
            )
            return "edit"
        if k == "unsloth_export":
            self._update_cheat(
                lambda c: c.with_setting("export_format", str(self._step(UNSLOTH_EXPORT_PRESETS, c.setting("export_format", "gguf_lora"), delta)))
            )
            return "edit"
        if k == "unsloth_role":
            roles = (
                "persona_actor",
                "companion_lora",
                "ambient_dialogue",
                "event_scribe",
                "continuity_auditor",
                "lore_auditor",
                "pacing_director",
                "scenario_generator",
                "intent_parser",
                "grpo_guard",
                "general",
            )
            self._update_cheat(
                lambda c: c.with_setting("canon_role", str(self._step(roles, c.setting("canon_role", "persona_actor"), delta)))
            )
            return "edit"
        if k == "unsloth_teacher":
            teachers = ("DeepSeek-V4.1-Flash-1017", "none (local-only)")
            self._update_cheat(
                lambda c: c.with_setting("teacher_model", str(self._step(teachers, c.setting("teacher_model", teachers[0]), delta)))
            )
            return "edit"
        if k == "primary_model":
            def _set_primary_model(c: CheatCode) -> CheatCode:
                choices = self._model_choices(cart, c, allow_none=False)
                cur_val = self._llm_param(cart, c, "primary_model")
                nxt = str(self._step(choices, cur_val, delta))
                updated = c.with_setting("primary_model", nxt)
                if nxt and nxt != "(default)":
                    rest = tuple(m for m in updated.models[1:]) if len(updated.models) > 1 else ()
                    cur_dep = updated.models[0] if updated.models else CheatModelDep(nxt, "tensorfold")
                    new_dep = replace(cur_dep, name=nxt)
                    updated = replace(updated, models=(new_dep, *rest))
                return updated

            self._update_cheat(_set_primary_model)
            return "edit"
        if k == "primary_host":
            def _set_primary_host(c: CheatCode) -> CheatCode:
                cur_host = self._llm_param(cart, c, "primary_host")
                nxt = str(self._step(_DIFFUSION_HOSTS, cur_host, delta))
                sec_model = self._llm_param(cart, c, "secondary_model")
                sec_host = self._llm_param(cart, c, "secondary_host")
                new_plc = self._placement_for_llm_hosts(nxt, sec_model, sec_host, c.placement)
                updated = c.with_placement(new_plc)  # type: ignore[arg-type]
                return updated.with_settings(
                    {
                        "primary_host": nxt,
                        "tp_size": "2" if nxt == "spark-tp2" else None,
                    }
                )

            self._update_cheat(_set_primary_host)
            return "edit"
        if k == "secondary_model":
            def _set_secondary_model(c: CheatCode) -> CheatCode:
                choices = self._model_choices(cart, c, allow_none=True)
                cur_val = self._llm_param(cart, c, "secondary_model")
                nxt = str(self._step(choices, cur_val, delta))
                prim_host = self._llm_param(cart, c, "primary_host")
                sec_host = self._llm_param(cart, c, "secondary_host")
                if nxt != "(none)" and (
                    sec_host == prim_host
                    or (prim_host == "spark-tp2" and sec_host in ("spark-a", "spark-b", "spark-tp2"))
                ):
                    sec_host = "spire-gpu" if prim_host != "spire-gpu" else "spark-a"
                new_plc = self._placement_for_llm_hosts(prim_host, nxt, sec_host, c.placement)
                updated = c.with_placement(new_plc)  # type: ignore[arg-type]
                return updated.with_settings(
                    {
                        "secondary_model": None if nxt == "(none)" else nxt,
                        "secondary_host": None if nxt == "(none)" else sec_host,
                    }
                )

            self._update_cheat(_set_secondary_model)
            return "edit"
        if k == "secondary_host":
            def _set_secondary_host(c: CheatCode) -> CheatCode:
                cur_host = self._llm_param(cart, c, "secondary_host")
                nxt = str(self._step(_DIFFUSION_HOSTS, cur_host, delta))
                prim_host = self._llm_param(cart, c, "primary_host")
                sec_model = self._llm_param(cart, c, "secondary_model")
                new_plc = self._placement_for_llm_hosts(prim_host, sec_model, nxt, c.placement)
                updated = c.with_placement(new_plc)  # type: ignore[arg-type]
                return updated.with_setting("secondary_host", nxt)

            self._update_cheat(_set_secondary_host)
            return "edit"
        if k == "enable_thinking":
            def _toggle_think(c: CheatCode) -> CheatCode:
                cur = self._llm_param(cart, c, "enable_thinking").strip().lower() in ("1", "true", "yes", "on")
                nxt = not cur
                cur_eff = self._llm_param(cart, c, "reasoning_effort").strip().lower()
                updates: dict[str, str | None] = {"enable_thinking": "true" if nxt else "false"}
                if not nxt:
                    updates["reasoning_effort"] = "none"
                elif cur_eff == "none":
                    updates["reasoning_effort"] = "auto"
                return c.with_settings(updates)

            self._update_cheat(_toggle_think)
            return "edit"
        if k == "reasoning_effort":
            def _step_effort(c: CheatCode) -> CheatCode:
                cur = self._llm_param(cart, c, "reasoning_effort") or "auto"
                nxt = str(self._step(LLM_REASONING_EFFORT_PRESETS, cur, delta))
                updates: dict[str, str | None] = {"reasoning_effort": nxt}
                if nxt == "none":
                    updates["enable_thinking"] = "false"
                elif nxt in ("minimal", "low", "medium", "high"):
                    updates["enable_thinking"] = "true"
                return c.with_settings(updates)

            self._update_cheat(_step_effort)
            return "edit"
        if k == "context_length":
            self._update_cheat(
                lambda c: c.with_setting(
                    "context_length",
                    str(self._step(LLM_CONTEXT_PRESETS, self._llm_param(cart, c, "context_length"), delta)),
                )
            )
            return "edit"
        if k == "max_tokens":
            self._update_cheat(
                lambda c: c.with_setting(
                    "max_tokens",
                    str(self._step(LLM_MAX_TOKENS_PRESETS, self._llm_param(cart, c, "max_tokens"), delta)),
                )
            )
            return "edit"
        if k == "temperature":
            self._update_cheat(
                lambda c: c.with_setting(
                    "temperature",
                    str(self._step(LLM_TEMPERATURE_PRESETS, self._llm_param(cart, c, "temperature"), delta)),
                )
            )
            return "edit"
        if k == "top_p":
            self._update_cheat(
                lambda c: c.with_setting(
                    "top_p",
                    str(self._step(LLM_TOP_P_PRESETS, self._llm_param(cart, c, "top_p"), delta)),
                )
            )
            return "edit"
        if k == "eval_batch_size":
            self._update_cheat(
                lambda c: c.with_setting(
                    "eval_batch_size",
                    str(self._step(LLM_EVAL_BATCH_PRESETS, self._llm_param(cart, c, "eval_batch_size"), delta)),
                )
            )
            return "edit"
        if k == "concurrency":
            self._update_cheat(
                lambda c: c.with_setting(
                    "concurrency",
                    str(self._step(LLM_CONCURRENCY_PRESETS, self._llm_param(cart, c, "concurrency"), delta)),
                )
            )
            return "edit"
        if k == "structured_output":
            self._update_cheat(
                lambda c: c.with_setting(
                    "structured_output",
                    "false"
                    if self._llm_param(cart, c, "structured_output").strip().lower() in ("1", "true", "yes", "on")
                    else "true",
                )
            )
            return "edit"
        if k == "diffusion_host":
            self._update_cheat_placement(
                lambda c: c.with_placement(
                    replace(c.placement, diffusion_host=str(self._step(_DIFFUSION_HOSTS, c.placement.diffusion_host, delta)))
                )
            )
            return "edit"
        if k == "encoder_host":
            self._update_cheat_placement(
                lambda c: c.with_placement(
                    replace(c.placement, encoder_host=str(self._step(_SINGLE_HOSTS, c.placement.encoder_host, delta)))
                )
            )
            return "edit"
        if k == "aux_host":
            self._update_cheat_placement(
                lambda c: c.with_placement(
                    replace(c.placement, aux_host=str(self._step(_SINGLE_HOSTS, c.placement.aux_host, delta)))
                )
            )
            return "edit"
        if k == "spark_attention":
            self._update_cheat_placement(
                lambda c: c.with_placement(
                    replace(c.placement, spark_attention=str(self._step(SPARK_ATTENTIONS, c.placement.spark_attention, delta)))
                )
            )
            return "edit"
        if k == "spark_reserve":
            self._update_cheat_placement(
                lambda c: c.with_placement(
                    replace(c.placement, spark_reserve_vram_gb=int(self._step(_RESERVE_PRESETS, c.placement.spark_reserve_vram_gb, delta)))  # type: ignore[arg-type]
                )
            )
            return "edit"
        if k == "spark_bf16":
            self._update_cheat_placement(
                lambda c: c.with_placement(replace(c.placement, spark_bf16=not c.placement.spark_bf16))
            )
            return "edit"
        if k == "spark_dynamic":
            self._update_cheat_placement(
                lambda c: c.with_placement(replace(c.placement, spark_dynamic_vram=not c.placement.spark_dynamic_vram))
            )
            return "edit"
        return "noop"

    def resolve_selected_models(self) -> ModelPipelinePlan | None:
        """Run Stage 1 (`model-mapper` vault hard-link + disk space check) for the selected Cheat Code."""
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        if cart is None or cheat is None:
            self.status_message = "No Cheat Code selected to resolve"
            return None
        if self._on_resolve_models is None:
            self.status_message = "model-mapper pipeline not attached"
            return None
        plan = self._on_resolve_models(cart, cheat)
        self.last_pipeline_plan = plan
        if plan.needs_user_download_confirm:
            self.pending_download_plan = plan
            if self.deck is not None and not (self.deck.download_job is not None and self.deck.download_job.is_active):
                self.deck.download_job = ModelDownloadJob.from_plan(cart.cart_id, cart.name, cheat.code, cheat.name, plan)
            self.status_message = (
                f"CONFIRM DOWNLOAD {len(plan.missing_items)} model(s) (~{plan.required_download_gb:.1f}G) · "
                f"{plan.vault_free_gb:.1f}G free · [Y/Enter] download+cipher-crest · [Esc/N] cancel"
            )
        else:
            self.pending_download_plan = None
            if self.deck is not None and plan.missing_items and not plan.has_disk_space:
                self.deck.download_job = ModelDownloadJob.from_plan(cart.cart_id, cart.name, cheat.code, cheat.name, plan)
            self.status_message = plan.summary or f"Resolved {plan.ready_count}/{len(plan.items)} models"
        return plan

    def confirm_pending_download(self) -> str:
        """Execute Stage 2 (download -> `cipher-crest` SHA-256 -> hard-link) after user confirmation."""
        plan = self.pending_download_plan
        self.pending_download_plan = None
        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        if plan is None or cart is None or cheat is None:
            return "noop"
        if self.deck is not None and self.deck._on_start_download is not None:
            if self.deck.download_job is None or self.deck.download_job.cheat_code != cheat.code:
                self.deck.download_job = ModelDownloadJob.from_plan(cart.cart_id, cart.name, cheat.code, cheat.name, plan)
            if self.deck.start_download_job(spec=cart, cheat=cheat):
                self.status_message = f"★ Downloading & verifying {len(plan.missing_items)} model(s) via cipher-crest…"
                return "select"
        if self._on_download_models is None:
            self.status_message = "Download handler not attached"
            return "noop"
        res = self._on_download_models(cart, cheat, plan)
        if isinstance(res, ModelPipelinePlan):
            self.last_pipeline_plan = res
            self.status_message = res.summary
        elif isinstance(res, str) and res:
            self.status_message = res
        else:
            self.status_message = f"★ Downloading & verifying {len(plan.missing_items)} model(s) via cipher-crest…"
        return "select"

    def handle_key(self, key: str, data: str = "") -> str | None:
        k = ConsoleDeckState._norm_action_key(key, data)

        # Two-step download confirmation prompt (only after disk space verified!)
        if self.pending_download_plan is not None:
            if k in ("y", "enter", "return"):
                return self.confirm_pending_download()
            if k in ("n", "escape", "esc"):
                self.pending_download_plan = None
                if self.deck is not None and self.deck.download_job is not None and self.deck.download_job.is_prompting:
                    self.deck.dismiss_download_job()
                self.status_message = "Download cancelled — vault & ComfyUI unchanged"
                return "menu-back"
            return "noop"

        # Shared interactive Output Viewer & Gallery controls
        if not self.creating and not self.search_active and self.deck is not None:
            ov_act = self.deck.handle_output_viewer_key(key, data)
            if ov_act is not None:
                return ov_act

        # Shared interactive Download Workflow controls (Confirm / Pause / Resume / Cancel / Retry / Dismiss)
        if not self.creating and not self.search_active and self.deck is not None and self.deck.download_job is not None:
            dl_act = self.deck.handle_download_key(key, data, allow_enter_confirm=False)
            if dl_act is not None:
                job = self.deck.download_job
                if job is not None:
                    self.status_message = job.status_detail
                elif dl_act == "download-dismiss":
                    self.status_message = "Download prompt dismissed — vault & ComfyUI unchanged"
                return dl_act

        # Inline new / clone Cheat Code name typing
        if self.creating:
            if k in ("escape", "esc"):
                self.creating = False
                self.creating_mode = "new"
                self.draft_name = ""
                return "menu-back"
            if k in ("enter", "return"):
                if self.creating_mode == "clone":
                    created = self.clone_selected_cheat(self.draft_name)
                else:
                    created = self.mint_cheat_code(self.draft_name)
                self.creating = False
                self.creating_mode = "new"
                self.draft_name = ""
                return "cheat-created" if created is not None else "noop"
            if k in ("backspace", "ctrl-h"):
                self.draft_name = self.draft_name[:-1]
                return "edit"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and len(self.draft_name) < 36:
                self.draft_name += ch
                return "edit"
            return "noop"

        # Inline catalog search typing
        if self.search_active:
            if k in ("escape", "esc"):
                self.search_active = False
                if self.search_query:
                    self.search_query = ""
                    self.catalog_index = 0
                return "menu-back"
            if k in ("enter", "return", "down"):
                self.search_active = False
                self.focus_zone = "catalog"
                self.catalog_index = 0
                return "nav"
            if k in ("backspace", "ctrl-h"):
                self.search_query = self.search_query[:-1]
                self.catalog_index = 0
                return "edit"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and len(self.search_query) < 32:
                self.search_query += ch
                self.catalog_index = 0
                return "edit"
            return "noop"

        if k in _FAVORITE_KEYS:
            return "select" if self.toggle_favorite_selected() is not None else "noop"

        if k in ("escape", "esc"):
            if self.focus_zone == "catalog":
                self.focus_zone = "workshop"
                return "menu-back"
            self.focused = False
            return "unfocus"

        if k == "/":
            self.focus_zone = "catalog"
            self.search_active = True
            return "edit"

        if k in _BENTO_JUMP_KEYS:
            self.focus_zone = "catalog" if self.focus_zone == "workshop" else "workshop"
            return "nav"

        if k in ("[", "]"):
            self.cycle_cartridge(-1 if k == "[" else 1)
            return "loaded"

        if self.focus_zone == "catalog":
            cart = self._current_cart()
            groups = self.available_groups(cart)
            if k == "left" and len(groups) > 1:
                idx = groups.index(self.group_filter) if self.group_filter in groups else 0
                self.group_filter = groups[(idx - 1) % len(groups)]
                self.catalog_index = 0
                self.catalog_scroll = 0
                return "nav"
            if k == "right" and len(groups) > 1:
                idx = groups.index(self.group_filter) if self.group_filter in groups else 0
                self.group_filter = groups[(idx + 1) % len(groups)]
                self.catalog_index = 0
                self.catalog_scroll = 0
                return "nav"
            items = self.filtered_cheats(cart)
            if not items:
                if k in ("up", "k"):
                    fields = self._fields()
                    self.focus_zone = "workshop"
                    self.cursor = max(0, len(fields) - 1)
                    return "nav"
                if k in ("down", "j"):
                    self.focus_zone = "workshop"
                    self.cursor = 0
                    return "nav"
                return "noop"
            if k in ("up", "k"):
                if self.catalog_index > 0:
                    self.catalog_index -= 1
                    self.selected_cheat_code = items[self.catalog_index].code
                else:
                    fields = self._fields()
                    self.focus_zone = "workshop"
                    self.cursor = max(0, len(fields) - 1)
                return "nav"
            if k in ("down", "j"):
                if self.catalog_index < len(items) - 1:
                    self.catalog_index += 1
                    self.selected_cheat_code = items[self.catalog_index].code
                else:
                    self.focus_zone = "workshop"
                    self.cursor = 0
                return "nav"
            if k in ("enter", "return", " "):
                chosen = items[min(self.catalog_index, len(items) - 1)]
                self.selected_cheat_code = chosen.code
                self.apply_selected_cheat()
                return "cheat-swap"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and ch.lower() not in ("j", "k", " "):
                self.search_active = True
                self.search_query += ch
                self.catalog_index = 0
                return "edit"
            return None

        # Workshop zone
        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))
        cur = fields[self.cursor]
        if k in ("up", "k"):
            if self.cursor > 0:
                self.cursor -= 1
            else:
                items = self.filtered_cheats(self._current_cart())
                if items:
                    self.focus_zone = "catalog"
                    self.catalog_index = len(items) - 1
                    self.selected_cheat_code = items[self.catalog_index].code
                else:
                    self.cursor = len(fields) - 1
            return "nav"
        if k in ("down", "j"):
            if self.cursor < len(fields) - 1:
                self.cursor += 1
            else:
                items = self.filtered_cheats(self._current_cart())
                if items:
                    self.focus_zone = "catalog"
                    self.catalog_index = 0
                    self.catalog_scroll = 0
                    self.selected_cheat_code = items[0].code
                else:
                    self.cursor = 0
            return "nav"
        if k == "left":
            return self._adjust(cur, -1) if cur.kind in ("cycle", "bool") else "noop"
        if k == "right":
            return self._adjust(cur, 1) if cur.kind in ("cycle", "bool") else "noop"
        if k in ("enter", "return", " "):
            if cur.key == "apply":
                return "cheat-swap" if self.apply_selected_cheat() is not None else "noop"
            if cur.key == "resolve_models":
                plan = self.resolve_selected_models()
                return "select" if plan is not None else "noop"
            if cur.key == "clone_cheat":
                self.creating = True
                self.creating_mode = "clone"
                cur_cheat = self._current_cheat(self._current_cart())
                self.draft_name = f"{cur_cheat.name[:24]} Custom" if cur_cheat is not None else ""
                return "edit"
            if cur.key == "new_cheat":
                self.creating = True
                self.creating_mode = "new"
                self.draft_name = ""
                return "edit"
            if cur.key == "refresh_hosts":
                if self._on_refresh_hosts is not None:
                    self._on_refresh_hosts()
                self.status_message = "Refreshed VRAM host model inventory (5060 Ti · spark-a · spark-b)"
                return "select"
            if cur.kind in ("cycle", "bool"):
                return self._adjust(cur, 1)
        return None

    # -- rendering -----------------------------------------------------------
    def _audit_bento(self, box_w: int, cart: CartridgeSpec | None, cheat: CheatCode | None) -> list[str]:
        inner_w = max(16, int(box_w) - 4)
        theme = get_active_theme()
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        blue = fg_hex(_CHEAT_BLUE_HEX)
        muted = default_role_sgr("muted")
        ok = default_role_sgr("ok")
        warn = default_role_sgr("warn")

        # Mini ROM Genie badge (red + lime green outline + white Tanukura)
        badge = (
            f"{_GENIE_SHELL_FG}┃{ANSI_RESET}"
            f"{_GENIE_RED_BG} {_GENIE_LIME_FG}┏{_GENIE_LIME_BG}{ANSI_BOLD}{_GENIE_RED_FG} ROM GENIE {ANSI_NORMAL_INTENSITY}"
            f"{_GENIE_RED_BG}{_GENIE_LIME_FG}┓  {ANSI_BOLD}{_GENIE_WHITE_FG}Tanukura{ANSI_NORMAL_INTENSITY} {ANSI_RESET}"
            f"{_GENIE_SHELL_FG}┃{ANSI_RESET}"
        )
        body: list[str] = [_pad(badge, inner_w), ""]

        def _fixed_audit_box(rows: list[str], *, active: bool) -> list[str]:
            clipped = rows[:_AUDIT_BENTO_BODY_ROWS]
            if len(clipped) < _AUDIT_BENTO_BODY_ROWS:
                clipped.extend([""] * (_AUDIT_BENTO_BODY_ROWS - len(clipped)))
            return _bento_box("検", "HOST AUDIT & API", clipped, box_w, active=active)

        if cheat is None:
            body.append(_pad(f"{muted}No Cheat Code selected.{ANSI_RESET}", inner_w))
            return _fixed_audit_box(body, active=False)

        body.append(_pad(f"{ANSI_BOLD}{blue}{cheat.code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  {cream}{cheat.name}{ANSI_RESET}", inner_w))
        sz = f" · ~{cheat.size_gb:.1f} GB" if cheat.size_gb > 0 else ""
        body.append(_pad(f"{muted}[{cheat.group}]{sz} · {cheat.placement.label}{ANSI_RESET}", inner_w))
        body.append("")

        body.append(_pad(f"{ANSI_BOLD}{red}VRAM HOST MODEL AUDIT{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
        audits = self.audit_cheat(cart, cheat)
        if not audits:
            body.append(_pad(f"{muted}no VRAM targets declared{ANSI_RESET}", inner_w))
        for audit in audits:
            line_sgr = warn if audit.has_warning else ok
            if audit.missing and audit.reachable:
                body.append(_pad(f"{line_sgr}⚠ MISSING on {audit.display_host} ({audit.present}/{audit.total}):{ANSI_RESET}", inner_w))
                for m_name in audit.missing[:3]:
                    body.append(_pad(f"  {warn}• {m_name}{ANSI_RESET}", inner_w))
                if len(audit.missing) > 3:
                    body.append(_pad(f"  {muted}+{len(audit.missing) - 3} more missing{ANSI_RESET}", inner_w))
            else:
                body.append(_pad(f"{line_sgr}{audit.summary_line()}{ANSI_RESET}", inner_w))

        body.append("")
        body.append(_pad(f"{ANSI_BOLD}{red}VAULT STORAGE HEADROOM{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
        vols: tuple[DiskVolume, ...] = ()
        if self._disk_provider is not None:
            try:
                vols = tuple(self._disk_provider())
            except Exception:  # noqa: BLE001
                vols = ()
        vault_vol = next((v for v in vols if v.model_vault), vols[0] if vols else None)
        if vault_vol is not None:
            req_gb = cheat.size_gb
            fits = vault_vol.fits(req_gb)
            fit_sgr = ok if fits else warn
            fit_tag = "✓ FITS" if fits else "⚠ LOW SPACE"
            req_part = f" · need ~{req_gb:.1f}G" if req_gb > 0 else ""
            body.append(
                _pad(
                    f"{fit_sgr}{fit_tag}{ANSI_RESET}  {cream}{vault_vol.mount} {vault_vol.free_label}{ANSI_RESET}{muted}{req_part}{ANSI_RESET}",
                    inner_w,
                )
            )
            if vault_vol.path:
                body.append(_pad(f"{muted}VAULT {vault_vol.path}{ANSI_RESET}", inner_w))
        elif self.last_pipeline_plan is not None and self.last_pipeline_plan.vault_total_gb > 0:
            p = self.last_pipeline_plan
            fit_sgr = ok if p.has_disk_space else warn
            body.append(
                _pad(
                    f"{fit_sgr}{'✓ FITS' if p.has_disk_space else '⚠ LOW SPACE'}{ANSI_RESET}  "
                    f"{cream}{p.vault_free_gb:.1f}G free{ANSI_RESET}",
                    inner_w,
                )
            )
        else:
            body.append(_pad(f"{muted}run ⛓ RESOLVE & LINK MODELS to inspect vault{ANSI_RESET}", inner_w))

        body.append("")
        body.append(_pad(f"{ANSI_BOLD}{red}COMPUTE SPLIT{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
        if self._is_llm_cart(cart):
            p_model = self._llm_param(cart, cheat, "primary_model")
            p_host = self._llm_param(cart, cheat, "primary_host")
            s_model = self._llm_param(cart, cheat, "secondary_model")
            s_host = self._llm_param(cart, cheat, "secondary_host")
            body.append(_pad(f"{cream}1° {p_model} {muted}@ {cream}{p_host}{ANSI_RESET}", inner_w))
            if s_model and s_model != "(none)":
                body.append(_pad(f"{cream}2° {s_model} {muted}@ {cream}{s_host}{ANSI_RESET}", inner_w))
            params_sum = cheat.llm_params_summary()
            if params_sum:
                body.append(_pad(f"{muted}PARAMS {cream}{params_sum}{ANSI_RESET}", inner_w))
        else:
            body.append(_pad(f"{cream}{cheat.placement.role_map_summary()}{ANSI_RESET}", inner_w))
            if cheat.placement.uses_sparks:
                flags = " ".join(cheat.placement.spark_cli_flags())
                body.append(_pad(f"{muted}GB10: {flags}{ANSI_RESET}", inner_w))

        body.append("")
        body.append(_pad(f"{ANSI_BOLD}{red}AGENT API & MCP{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
        ai = cheat.agent_interface
        if ai.is_configured:
            if ai.api_base:
                body.append(_pad(f"{muted}API  {cream}{ai.api_base} ({ai.scope}){ANSI_RESET}", inner_w))
            if ai.mcp_command:
                body.append(_pad(f"{muted}MCP  {cream}{ai.mcp_command}{ANSI_RESET}", inner_w))
            body.append(_pad(f"{muted}AUTH {ok}{ai.auth_mode}{muted} · {ai.callers}{ANSI_RESET}", inner_w))
        else:
            body.append(_pad(f"{muted}(no app API/MCP declared){ANSI_RESET}", inner_w))

        return _fixed_audit_box(body, active=any(a.has_warning for a in audits))

    def _catalog_bento(self, box_w: int, cart: CartridgeSpec | None, max_body_rows: int) -> list[str]:
        inner_w = max(24, int(box_w) - 4)
        theme = get_active_theme()
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        blue = fg_hex(_CHEAT_BLUE_HEX)
        muted = default_role_sgr("muted")
        ok = default_role_sgr("ok")
        warn = default_role_sgr("warn")
        cat_active = self.focused and self.focus_zone == "catalog"

        if cart is None:
            return _bento_box("覧", "CHEAT CODE CATALOG", [_pad(f"{muted}No cartridge found.{ANSI_RESET}", inner_w)], box_w)

        all_codes = cart.cheat_codes
        fav_total = sum(1 for c in all_codes if c.favorite)
        groups = self.available_groups(cart)
        if self.group_filter not in groups:
            self.group_filter = "ALL"
        filtered = self.filtered_cheats(cart)

        caret = f"{red}█{ANSI_RESET}" if (cat_active and self.search_active) else ""
        q_txt = (
            f"{ANSI_BOLD}{cream}{self.search_query}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{caret}"
            if (self.search_query or caret)
            else f"{muted}press / to search {len(all_codes)} templates · alt+f favorite...{ANSI_RESET}"
        )
        s_lbl = f"{ANSI_BOLD}{red}SEARCH{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if self.search_active else f"{muted}SEARCH{ANSI_RESET}"
        body: list[str] = [_pad(f"{s_lbl}  [ {q_txt} ]", inner_w)]

        from tanukura_tui.console_deck import _wrap_group_pills

        pills: list[tuple[str, int]] = []
        for grp in groups:
            if grp == "ALL":
                cnt = len(all_codes)
                lbl = f"ALL ({cnt})"
            elif grp == "FAVS":
                cnt = fav_total
                lbl = f"★ FAVS ({cnt})"
            else:
                cnt = sum(1 for c in all_codes if c.group == grp)
                lbl = f"{grp} ({cnt})"
            if grp == self.group_filter:
                pill_sgr = warn if grp == "FAVS" else blue
                pills.append((f"{ANSI_BOLD}{pill_sgr}[{lbl}]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", visual_cell_width(f"[{lbl}]")))
            else:
                pill_sgr = warn if grp == "FAVS" else muted
                pills.append((f"{pill_sgr}{lbl}{ANSI_RESET}", visual_cell_width(lbl)))
        group_lines = _wrap_group_pills(pills, inner_w, prefix_styled=f"{muted}GROUPS{ANSI_RESET}  ", prefix_w=8)
        body.extend(group_lines)

        # Compute fixed column widths from all_codes so scrolling never jitters horizontal alignment.
        prefix_w = 5  # "▸ ★▶ " / "  ·  "
        code_w = 9    # "XXXX-XXXX"
        gap = 2
        max_grp_w = max((visual_cell_width(f"[{c.group}]") for c in all_codes), default=9)
        max_plc_w = max((visual_cell_width(c.placement.label) for c in all_codes), default=19)
        if inner_w >= 124:
            grp_w = min(20, max(10, max_grp_w))
            vram_w = 7   # " 14G · " or 7 spaces when <1G
            plc_w = min(24, max(20, max_plc_w + 1))
        elif inner_w >= 90:
            grp_w = min(20, max(10, max_grp_w))
            vram_w = 7
            plc_w = max(20, min(22, max_plc_w + 1))
        elif inner_w >= 64:
            grp_w = min(14, max(10, max_grp_w))
            vram_w = 7
            plc_w = 16
        else:
            grp_w = min(12, max(8, max_grp_w))
            vram_w = 0
            plc_w = 0

        def _model_label(c: CheatCode) -> str:
            alias = c.primary_model_alias
            if not alias:
                return "—"
            if len(c.models) > 1:
                return f"{alias} (+{len(c.models) - 1})"
            return alias

        max_model_w = min(26, max(5, max((visual_cell_width(_model_label(c)) for c in all_codes), default=5)))
        fixed_w = prefix_w + code_w + gap + grp_w + gap + (gap + vram_w + plc_w if plc_w else 0)
        rem_w = max(10, inner_w - fixed_w)
        if rem_w >= 40 + gap + min(10, max_model_w):
            # Collapse MODEL snugly to the widest AKA present and give NAME (>=40) the slack so MODEL/VRAM/PLACEMENT sit flush right.
            model_w = min(max_model_w, rem_w - gap - 40)
            name_w = max(40, rem_w - gap - model_w)
        elif rem_w >= 28:
            model_w = min(max_model_w, max(10, (rem_w - gap) // 3))
            name_w = max(14, rem_w - gap - model_w)
        else:
            model_w = 0
            name_w = rem_w

        hdr_parts = [
            " " * prefix_w,
            f"{muted}{_clip_pad('CODE', code_w)}{ANSI_RESET}",
            " " * gap,
            f"{muted}{_clip_pad('GROUP', grp_w)}{ANSI_RESET}",
            " " * gap,
            f"{muted}{_clip_pad('NAME', name_w)}{ANSI_RESET}",
        ]
        if model_w:
            hdr_parts.extend([" " * gap, f"{muted}{_clip_pad('MODEL', model_w)}{ANSI_RESET}"])
        if plc_w:
            hdr_parts.extend(
                [
                    " " * gap,
                    f"{muted}{_clip_pad('VRAM', 4, right=True)}   {_clip_pad('PLACEMENT', plc_w)}{ANSI_RESET}",
                ]
            )
        body.append(_pad("".join(hdr_parts), inner_w))
        body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))

        self.catalog_index = max(0, min(self.catalog_index, max(0, len(filtered) - 1)))
        list_budget = max(4, max_body_rows - 4 - len(group_lines))
        if self.catalog_index < self.catalog_scroll:
            self.catalog_scroll = self.catalog_index
        elif self.catalog_index >= self.catalog_scroll + list_budget:
            self.catalog_scroll = self.catalog_index - list_budget + 1

        now_ts = self._clock()
        active_code = cart.active_cheat_code
        if not filtered:
            body.append(_pad(f"  {muted}No Cheat Codes match '{self.search_query}' in {self.group_filter}{ANSI_RESET}", inner_w))
        else:
            window = filtered[self.catalog_scroll : self.catalog_scroll + list_budget]
            for offset, cheat in enumerate(window):
                idx = self.catalog_scroll + offset
                selected = cat_active and idx == self.catalog_index
                is_active = cheat.code == active_code
                ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
                if cheat.favorite and is_active:
                    marks = f"{ANSI_BOLD}{warn}★{ANSI_NORMAL_INTENSITY}{ok}▶{ANSI_RESET}"
                elif cheat.favorite:
                    marks = f"{ANSI_BOLD}{warn}★{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                elif is_active:
                    marks = f"{ok}▶{ANSI_RESET} "
                else:
                    marks = f"{muted}·{ANSI_RESET} "

                code_col = f"{ANSI_BOLD}{blue}{_clip_pad(cheat.code, code_w)}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                grp_col = f"{muted}{_clip_pad(f'[{cheat.group}]', grp_w)}{ANSI_RESET}"
                name_sgr = f"{ANSI_BOLD}{cream}" if selected else cream
                name_col = f"{name_sgr}{_marquee_pad(cheat.name, name_w, now_ts)}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"

                parts = [f"{ptr} {marks} ", code_col, " " * gap, grp_col, " " * gap, name_col]
                if model_w:
                    m_txt = _model_label(cheat)
                    parts.extend([" " * gap, f"{muted}{_clip_pad(m_txt, model_w)}{ANSI_RESET}"])
                if plc_w:
                    if cheat.size_gb >= 1.0:
                        vram_txt = f"{_clip_pad(f'{cheat.size_gb:.0f}G', 4, right=True)} · "
                    else:
                        vram_txt = " " * vram_w
                    plc_txt = _clip_pad(cheat.placement.label, plc_w)
                    parts.extend([" " * gap, f"{muted}{vram_txt}{plc_txt}{ANSI_RESET}"])
                body.append(_pad("".join(parts), inner_w))

        fav_part = f" · ★ {fav_total}" if fav_total else ""
        title = (
            f"CHEAT CODE CATALOG ({len(filtered)}/{len(all_codes)}{fav_part}) · FOCUS"
            if cat_active
            else f"CHEAT CODE CATALOG ({len(filtered)}/{len(all_codes)}{fav_part})"
        )
        return _bento_box("覧", title, body, box_w, active=cat_active)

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

        cart = self._current_cart()
        cheat = self._current_cheat(cart)
        ws_active = self.focused and self.focus_zone == "workshop"

        from tanukura_tui.ui import get_bento_gap_cols, get_bento_gap_rows

        side_audit = w >= LEGEND_MIN_SIDE_BY_SIDE_WIDTH and h >= 16
        audit_w_target = max(LEGEND_OUTER_WIDTH, 40)
        gap_cols = min(get_bento_gap_cols(), max(1, w - audit_w_target - 26)) if side_audit else LEGEND_GAP_COLS
        if side_audit:
            audit_w = audit_w_target
            avail_main = max(24, w - audit_w - gap_cols - 2)
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pair_w = box_w + gap_cols + audit_w
            pad_left = max(1, (w - pair_w) // 2)
            audit_x = pad_left + box_w + gap_cols
            # Catalog expands wider than Workshop + Host Audit to fit full 40-char names + model AKAs cleanly.
            cat_w = max(pair_w, w - 2) if w >= 24 else w
            cat_pad_left = max(0, (w - cat_w) // 2)
        else:
            audit_w = 0
            avail_main = max(8, w - 2) if (origin is not None and w >= 24) else w
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pad_left = max(0, (w - box_w) // 2)
            audit_x = 0
            cat_w = max(box_w, w - 2) if w >= 24 else w
            cat_pad_left = max(0, (w - cat_w) // 2)

        inner_w = max(12, box_w - 4)
        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))

        ws_header: list[str] = [
            _pad(
                f"{muted}Configure {cream}Cheat Codes{muted}, model params & host placement ({cream}Shift+Tab{muted} catalog){ANSI_RESET}",
                inner_w,
            ),
            "",
        ]
        lbl_w = min(18, max(12, inner_w // 4))
        field_rows: list[tuple[int, str]] = []
        for idx, fld in enumerate(fields):
            selected = ws_active and idx == self.cursor
            ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
            if fld.kind == "action":
                if idx > 0 and fields[idx - 1].kind != "action":
                    field_rows.append((-1, ""))
                if self.creating and (
                    (fld.key == "new_cheat" and self.creating_mode == "new")
                    or (fld.key == "clone_cheat" and self.creating_mode == "clone")
                ):
                    prompt_lbl = "CLONE AS:" if self.creating_mode == "clone" else "NEW CHEAT:"
                    field_rows.append(
                        (
                            idx,
                            _pad(
                                f"{ptr} {ANSI_BOLD}{ok}{prompt_lbl}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                                f"{ANSI_BOLD}{cream}{self.draft_name}{red}█{ANSI_NORMAL_INTENSITY}{ANSI_RESET}",
                                inner_w,
                            ),
                        )
                    )
                    continue
                if fld.key == "resolve_models" and self.pending_download_plan is not None:
                    p = self.pending_download_plan
                    field_rows.append(
                        (
                            idx,
                            _pad(
                                f"{ptr} {ANSI_BOLD}{red}[ DOWNLOAD {len(p.missing_items)} (~{p.required_download_gb:.1f}G)? ]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  "
                                f"{ok}[Y/Enter] yes{ANSI_RESET} · {muted}[Esc/N] no{ANSI_RESET}",
                                inner_w,
                            ),
                        )
                    )
                    continue
                btn = f"{ANSI_BOLD}{red}[ {fld.label} ]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else f"{cream}[ {fld.label} ]{ANSI_RESET}"
                field_rows.append((idx, _pad(f"{ptr} {btn}  {muted}{fld.value_text}{ANSI_RESET}", inner_w)))
            else:
                lbl_sgr = f"{ANSI_BOLD}{cream}" if selected else muted
                lbl = f"{lbl_sgr}{fld.label:<{lbl_w}}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                if fld.kind == "cycle":
                    al = f"{red}◀ {ANSI_RESET}" if selected else "  "
                    ar = f"{red} ▶{ANSI_RESET}" if selected else ""
                    field_rows.append(
                        (
                            idx,
                            _pad(
                                f"{ptr} {lbl} {al}{ANSI_BOLD if selected else ''}{cream}{fld.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{ar}",
                                inner_w,
                            ),
                        )
                    )
                else:
                    vs = ok if fld.value_text == "ON" else muted
                    field_rows.append(
                        (
                            idx,
                            _pad(
                                f"{ptr} {lbl}   {ANSI_BOLD if selected else ''}{vs}{fld.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}",
                                inner_w,
                            ),
                        )
                    )

        # Keep Workshop bento strictly bounded to `_AUDIT_BENTO_OUTER_HEIGHT` (26 outer rows = 24 body rows)
        # so `HOST AUDIT & API` stays aligned and the double-height Catalog below never shifts down.
        viewport_h = max(6, _AUDIT_BENTO_BODY_ROWS - len(ws_header) - 2)
        cursor_row = next((i for i, (fi, _) in enumerate(field_rows) if fi == self.cursor), 0)
        if cursor_row < self.workshop_scroll:
            self.workshop_scroll = cursor_row
        elif cursor_row >= self.workshop_scroll + viewport_h:
            self.workshop_scroll = cursor_row - viewport_h + 1
        max_scroll = max(0, len(field_rows) - viewport_h)
        self.workshop_scroll = max(0, min(self.workshop_scroll, max_scroll))

        visible_fields = [row for _, row in field_rows[self.workshop_scroll : self.workshop_scroll + viewport_h]]
        if side_audit and len(visible_fields) < viewport_h:
            visible_fields.extend([""] * (viewport_h - len(visible_fields)))

        st_sgr = ok if "★" in self.status_message else muted
        ws_footer: list[str] = ["", _pad(f"{st_sgr}{self.status_message}{ANSI_RESET}", inner_w)]
        ws_body = [*ws_header, *visible_fields, *ws_footer]

        scroll_tag = f" · {self.cursor + 1}/{len(fields)} ↕" if len(field_rows) > viewport_h else ""
        ws_title = (
            f"ROM GENIE · CHEAT WORKSHOP{scroll_tag} · FOCUS"
            if ws_active
            else f"ROM GENIE · CHEAT WORKSHOP{scroll_tag}"
        )
        ws_box = _bento_box("秘", ws_title, ws_body, box_w, active=ws_active)
        audit_box = self._audit_bento(audit_w, cart, cheat) if side_audit else []

        top_push = 1 if h >= 6 else 0
        gap = get_bento_gap_rows(h)
        top_h = max(len(ws_box), len(audit_box)) if side_audit else len(ws_box)

        # Shared interactive Model Manifest Prompt / Live Download Workflow Bento when active
        preview_w = (box_w + gap_cols + audit_w) if side_audit else box_w
        preview_pad_left = pad_left
        dl_box: list[str] = []
        if self.deck is not None and self.deck.download_job is not None:
            dl_box = render_model_download_bento(self.deck.download_job, preview_w, active=self.focused)
        dl_block_h = (len(dl_box) + gap) if dl_box else 0

        # Shared interactive Generated Output Viewer Bento (auto-opens on ComfyUI generation!)
        viewer_box: list[str] = []
        if self.deck is not None and self.deck.output_viewer.visible and self.deck.output_viewer.current() is not None:
            cur_out = self.deck.output_viewer.current()
            out_prev: BraillePreview | None = None
            if cur_out is not None and self._output_preview_provider is not None:
                v_cols = min(88, max(36, preview_w - 6))
                v_rows = 28
                try:
                    out_prev = self._output_preview_provider(cur_out, v_cols, v_rows, self.deck.output_viewer.render_mode)
                except Exception:  # noqa: BLE001
                    out_prev = None
            viewer_box = render_output_viewer_bento(self.deck.output_viewer, out_prev, preview_w, active=self.focused)
        viewer_block_h = (len(viewer_box) + gap) if viewer_box else 0

        # Optional 3-point triangulated Braille preview directly underneath ROM GENIE when available
        preview_box: list[str] = []
        if not viewer_box and self._preview_provider is not None and cart is not None:
            preview_cheat = cheat
            if self.focus_zone == "catalog":
                f_items = self.filtered_cheats(cart)
                if 0 <= self.catalog_index < len(f_items):
                    preview_cheat = f_items[self.catalog_index]
            if preview_cheat is not None:
                art_cols = min(88, max(36, preview_w - 6))
                art_rows = 27
                try:
                    prev = self._preview_provider(cart, preview_cheat, art_cols, art_rows)
                except Exception:  # noqa: BLE001
                    prev = None
                if prev is not None and prev.lines:
                    preview_box = render_template_preview_bento(preview_cheat, prev, preview_w)

        preview_block_h = (len(preview_box) + gap) if preview_box else 0
        mid_block_h = dl_block_h + viewer_block_h + preview_block_h
        rem_h = max(14, h - top_push - top_h - gap - mid_block_h - 2) if mid_block_h else max(8, h - top_push - top_h - gap - 2)
        cat_box = self._catalog_bento(cat_w, cart, max_body_rows=min(_CATALOG_MAX_BODY_ROWS, rem_h))

        total_rows = max(h, top_push + top_h + gap + mid_block_h + len(cat_box))
        spacer = " " * w
        left_margin = " " * pad_left
        mid_gap = " " * gap_cols
        blank_ws = " " * box_w
        lines: list[str] = [spacer] * total_rows
        protected: list[tuple[int, int, int, int]] = []

        for i in range(top_h):
            r = top_push + i
            w_ln = ws_box[i] if i < len(ws_box) else blank_ws
            if side_audit:
                a_ln = audit_box[i] if i < len(audit_box) else (" " * audit_w)
                lines[r] = _pad(f"{left_margin}{w_ln}{mid_gap}{a_ln}", w)
            else:
                lines[r] = _pad(f"{left_margin}{w_ln}", w)
        protected.append((pad_left, top_push, box_w, len(ws_box)))
        if side_audit and audit_box:
            protected.append((audit_x, top_push, audit_w, len(audit_box)))

        if dl_box:
            dl_margin = " " * preview_pad_left
            dl_y0 = top_push + top_h + gap
            for i, d_ln in enumerate(dl_box):
                if dl_y0 + i < len(lines):
                    lines[dl_y0 + i] = _pad(f"{dl_margin}{d_ln}", w)
            protected.append((preview_pad_left, dl_y0, preview_w, len(dl_box)))

        if viewer_box:
            v_margin = " " * preview_pad_left
            v_y0 = top_push + top_h + gap + dl_block_h
            for i, v_ln in enumerate(viewer_box):
                if v_y0 + i < len(lines):
                    lines[v_y0 + i] = _pad(f"{v_margin}{v_ln}", w)
            protected.append((preview_pad_left, v_y0, preview_w, len(viewer_box)))

        if preview_box:
            prev_margin = " " * preview_pad_left
            prev_y0 = top_push + top_h + gap + dl_block_h + viewer_block_h
            for i, p_ln in enumerate(preview_box):
                if prev_y0 + i < len(lines):
                    lines[prev_y0 + i] = _pad(f"{prev_margin}{p_ln}", w)
            protected.append((preview_pad_left, prev_y0, preview_w, len(preview_box)))

        cat_left_margin = " " * cat_pad_left
        cat_y0 = top_push + top_h + gap + mid_block_h
        for i, c_ln in enumerate(cat_box):
            if cat_y0 + i < len(lines):
                lines[cat_y0 + i] = _pad(f"{cat_left_margin}{c_ln}", w)
        protected.append((cat_pad_left, cat_y0, cat_w, len(cat_box)))

        if origin is not None:
            lines = apply_canvas_circle_pattern(
                lines,
                w,
                protected_rects=protected,
                now_ts=self._clock(),
                origin=origin,
            )
        return lines
