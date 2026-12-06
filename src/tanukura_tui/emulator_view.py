"""`EmulatorPanel` — The `EMULATOR` tab: interactive Cartridge Blaster & Recipe Workshop (`tanukura-tui`).

Lets you assemble, preview, and **BLAST** (save) custom `tanukura.cartridge/v1` `.cart.toml`
recipes across all three workflows (`3-tier-hybrid`, `tp-cluster`, `single-node`), picking
discovered models, targets, engines, context lengths, thinking/structured-output flags, router
thresholds, compiler budgets, and retro cartridge shell colors. Saved cartridges immediately appear
in `TENSOR -> MENU -> CARTRIDGES`.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tanukura_tui.canvas import default_role_sgr
from tanukura_tui.cartridge import (
    APPLICATION_LABELS,
    APPLICATIONS,
    ENGINES,
    SHELL_COLOR_ORDER,
    SHELL_COLORS,
    WORKFLOW_LABELS,
    WORKFLOWS,
    CartridgeCompiler,
    CartridgeLibrary,
    CartridgeRole,
    CartridgeRouter,
    CartridgeSafety,
    CartridgeSpec,
    builtin_easel_comfyui,
    builtin_forma_forge,
    builtin_samurai_katana,
    cartridge_slug,
    is_protected_cartridge,
)
from tanukura_tui.compute_view import (
    BENTO_MAX_OUTER_WIDTH,
    LEGEND_GAP_COLS,
    LEGEND_MIN_SIDE_BY_SIDE_WIDTH,
    LEGEND_OUTER_WIDTH,
)
from tanukura_tui.console_deck import _bento_box, _pad
from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.rom_genie import default_cheat_codes_for_application
from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    apply_canvas_circle_pattern,
    fg_hex,
    get_active_theme,
)

DEFAULT_MODELS: tuple[str, ...] = (
    "DeepSeek-V4.1-Flash-1017",
    "prism-ml/bonsai-27b",
    "qwen3.5-9b",
)
DEFAULT_TARGETS: tuple[str, ...] = ("spark-tp2", "spire-gpu", "spark-a", "spark-b")
_CTX_PRESETS: tuple[int, ...] = (8192, 16384, 32768, 65536, 131072)
_THRESHOLD_PRESETS: tuple[int, ...] = (8000, 12000, 17000, 24000, 32000)
_CONCURRENCY_PRESETS: tuple[int, ...] = (1, 2, 4, 6, 8)
_BUDGET_PRESETS: tuple[tuple[int, int, int], ...] = (
    (24000, 2500, 12000),
    (16000, 2000, 8000),
    (32000, 4000, 16000),
)

_TARGET_ENDPOINTS: dict[str, str] = {
    "spark-tp2": "http://192.168.1.149:8888/v1",
    "spark-a": "http://192.168.1.149:8888/v1",
    "spark-b": "http://192.168.1.119:8888/v1",
    "spire-gpu": "http://127.0.0.1:1234/v1",
}

__all__ = ["EmulatorPanel"]


@dataclass
class _Field:
    key: str
    label: str
    kind: str  # "text" | "cycle" | "bool" | "action"
    value_text: str


class EmulatorPanel:
    """Interactive `EMULATOR` workshop for blasting new `.cart.toml` cartridges."""

    def __init__(
        self,
        library: CartridgeLibrary | None = None,
        *,
        models: Sequence[str] = (),
        targets: Sequence[str] = (),
        clock: Callable[[], float] = time.monotonic,
        on_blasted: Callable[[CartridgeSpec], None] | None = None,
    ) -> None:
        self.library = library if library is not None else CartridgeLibrary()
        self._clock = clock
        self._on_blasted = on_blasted
        self._models: list[str] = self._dedupe([*models, *DEFAULT_MODELS])
        self._targets: list[str] = self._dedupe([*targets, *DEFAULT_TARGETS])

        self.focused: bool = False
        self.cursor: int = 0
        self.status_message: str = "Press alt+t to focus · Tab tabs · ←/→ on SAVED CART to cycle cartridges"
        self.blasted_at: float = -10.0

        # Active saved cartridge ID (`""` means creating a brand-new cartridge).
        self.selected_cart_id: str = ""
        self.confirm_delete_id: str = ""

        # Editable draft state (initialized from SAMURAI-KATANA defaults so everything is valid immediately).
        self.name: str = "CUSTOM-KATANA"
        self.workflow: str = "3-tier-hybrid"
        self.application: str = ""
        self.shell_color: str = "indigo"

        self.compiler_model: str = "DeepSeek-V4.1-Flash-1017"
        self.compiler_target: str = "spark-tp2"
        self.compiler_engine: str = "tensorfold"
        self.compiler_ctx: int = 131072
        self.compiler_concurrency: int = 4
        self.compiler_thinking: bool = False
        self.compiler_structured: bool = False

        self.executor_model: str = "prism-ml/bonsai-27b"
        self.executor_target: str = "spire-gpu"
        self.executor_engine: str = "lmstudio"
        self.executor_ctx: int = 16384
        self.executor_thinking: bool = False
        self.executor_structured: bool = True

        self.threshold_tokens: int = 17000
        self.budget_idx: int = 0
        self.preserve_warm_cluster: bool = True

    @staticmethod
    def _dedupe(items: Sequence[str]) -> list[str]:
        out: list[str] = []
        for item in items:
            s = str(item or "").strip()
            if s and s not in out:
                out.append(s)
        return out

    def update_catalog(self, *, models: Sequence[str] = (), targets: Sequence[str] = ()) -> None:
        if models:
            self._models = self._dedupe([*models, *self._models])
        if targets:
            self._targets = self._dedupe([*targets, *self._targets])

    def load_spec(self, spec: CartridgeSpec) -> None:
        """Populate the blaster form from an existing cartridge template."""
        self.confirm_delete_id = ""
        self.selected_cart_id = spec.cart_id
        self.name = spec.name
        self.workflow = spec.workflow
        self.application = spec.application
        self.shell_color = spec.shell_color
        self.preserve_warm_cluster = spec.safety.preserve_warm_cluster
        self.threshold_tokens = spec.router.threshold_tokens
        comp = spec.role_by_name("compiler") or spec.role_by_name("primary")
        if comp is not None:
            self.compiler_model = comp.model or self.compiler_model
            self.compiler_target = comp.target or self.compiler_target
            self.compiler_engine = comp.engine
            self.compiler_ctx = comp.context_length
            self.compiler_concurrency = comp.concurrency
            self.compiler_thinking = comp.thinking
            self.compiler_structured = comp.structured_output
        exe = spec.role_by_name("executor") or (comp if spec.workflow == "single-node" else None)
        if exe is not None:
            self.executor_model = exe.model or self.executor_model
            self.executor_target = exe.target or self.executor_target
            self.executor_engine = exe.engine
            self.executor_ctx = exe.context_length
            self.executor_thinking = exe.thinking
            self.executor_structured = exe.structured_output
        self.status_message = f"Loaded cartridge: {spec.name} ({spec.cart_id}.cart.toml)"

    def start_new_draft(self) -> None:
        """Reset the workshop to a fresh `+ NEW CARTRIDGE` draft."""
        base = builtin_samurai_katana()
        self.load_spec(base)
        self.selected_cart_id = ""
        self.name = "CUSTOM-CART"
        self.shell_color = "indigo"
        self.status_message = "New cartridge draft · edit fields & press Enter on BLAST"

    def cycle_saved_cartridge(self, delta: int) -> CartridgeSpec | None:
        """Cycle through `+ NEW CARTRIDGE` and every saved cartridge in `CartridgeLibrary`."""
        carts = list(self.library.reload())
        slot_ids = ["", *[c.cart_id for c in carts]]
        cur_idx = slot_ids.index(self.selected_cart_id) if self.selected_cart_id in slot_ids else 0
        next_id = slot_ids[(cur_idx + delta) % len(slot_ids)]
        if not next_id:
            self.start_new_draft()
            return None
        spec = self.library.get(next_id)
        if spec is not None:
            self.load_spec(spec)
        return spec

    def request_delete_selected_cartridge(self) -> bool:
        """Arm a confirmation prompt before deleting the currently loaded custom cartridge."""
        cid = self.selected_cart_id
        if not cid or self.library.get(cid) is None:
            self.confirm_delete_id = ""
            self.status_message = "Select a saved custom cartridge to delete"
            return False
        if is_protected_cartridge(cid, self.library.get(cid)):
            self.confirm_delete_id = ""
            label = (self.name or cid).strip().upper()
            self.status_message = f"Cannot delete built-in {label}"
            return False
        self.confirm_delete_id = cid
        self.status_message = f"⚠ CONFIRM DELETE {self.name} ({cid}.cart.toml)? Press Y / Enter to delete · N / Esc to cancel"
        # Focus the delete button so the confirmation prompt is immediately highlighted.
        fields = self._fields()
        for idx, fld in enumerate(fields):
            if fld.key == "delete_cart":
                self.cursor = idx
                break
        return True

    def cancel_delete_confirmation(self) -> None:
        """Dismiss any pending cartridge delete confirmation without deleting."""
        if self.confirm_delete_id:
            self.confirm_delete_id = ""
            self.status_message = f"Cancelled delete of {self.name}"

    def delete_selected_cartridge(self) -> bool:
        """Delete the currently loaded custom cartridge (protected built-ins like `SAMURAI-KATANA` & `EASEL-COMFYUI` are locked)."""
        cid = self.selected_cart_id
        self.confirm_delete_id = ""
        if not cid or is_protected_cartridge(cid, self.library.get(cid)):
            label = (self.name or cid or "SAMURAI-KATANA").strip().upper()
            self.status_message = f"Cannot delete built-in {label}"
            return False
        name = self.name
        if self.library.delete(cid):
            self.start_new_draft()
            self.status_message = f"Deleted cartridge: {name} ({cid}.cart.toml)"
            return True
        return False

    def build_spec(self) -> CartridgeSpec:
        """Compile the current form fields into a validated `CartridgeSpec`."""
        title = (self.name or "CUSTOM-CART").strip().upper()
        chunk_b, pack_b, slice_b = _BUDGET_PRESETS[self.budget_idx % len(_BUDGET_PRESETS)]

        if self.application == "comfyui":
            base_easel = builtin_easel_comfyui()
            roles = base_easel.roles
            desc = base_easel.description
        elif self.workflow == "3-tier-hybrid":
            base_roles: list[CartridgeRole] = [
                CartridgeRole(
                    role="compiler",
                    model=self.compiler_model,
                    target=self.compiler_target,
                    engine=self.compiler_engine,
                    endpoint=_TARGET_ENDPOINTS.get(self.compiler_target, "http://192.168.1.149:8888/v1"),
                    context_length=self.compiler_ctx,
                    max_tokens=1024,
                    concurrency=self.compiler_concurrency,
                    thinking=self.compiler_thinking,
                    structured_output=self.compiler_structured,
                ),
                CartridgeRole(
                    role="executor",
                    model=self.executor_model,
                    target=self.executor_target,
                    engine=self.executor_engine,
                    endpoint=_TARGET_ENDPOINTS.get(self.executor_target, "http://127.0.0.1:1234/v1"),
                    context_length=self.executor_ctx,
                    max_tokens=4096,
                    concurrency=1,
                    thinking=self.executor_thinking,
                    structured_output=self.executor_structured,
                ),
            ]
            if self.application == "forma":
                forma_role = builtin_forma_forge().role_by_name("forma")
                if forma_role is not None:
                    base_roles.append(forma_role)
            roles = tuple(base_roles)
            desc = f"3-tier hybrid: {self.compiler_model} ({self.compiler_target}) + {self.executor_model} ({self.executor_target})."
        elif self.workflow == "tp-cluster":
            tp_roles: list[CartridgeRole] = [
                CartridgeRole(
                    role="primary",
                    model=self.compiler_model,
                    target=self.compiler_target,
                    engine=self.compiler_engine,
                    endpoint=_TARGET_ENDPOINTS.get(self.compiler_target, "http://192.168.1.149:8888/v1"),
                    context_length=self.compiler_ctx,
                    max_tokens=4096,
                    concurrency=self.compiler_concurrency,
                    thinking=self.compiler_thinking,
                    structured_output=self.compiler_structured,
                ),
            ]
            if self.application == "forma":
                forma_role = builtin_forma_forge().role_by_name("forma")
                if forma_role is not None:
                    tp_roles.append(forma_role)
            roles = tuple(tp_roles)
            desc = f"TP cluster stack: {self.compiler_model} on {self.compiler_target} ({self.compiler_engine})."
        else:
            sn_roles: list[CartridgeRole] = [
                CartridgeRole(
                    role="primary",
                    model=self.executor_model,
                    target=self.executor_target,
                    engine=self.executor_engine,
                    endpoint=_TARGET_ENDPOINTS.get(self.executor_target, "http://127.0.0.1:1234/v1"),
                    context_length=self.executor_ctx,
                    max_tokens=4096,
                    concurrency=1,
                    thinking=self.executor_thinking,
                    structured_output=self.executor_structured,
                ),
            ]
            if self.application == "forma":
                forma_role = builtin_forma_forge().role_by_name("forma")
                if forma_role is not None:
                    sn_roles.append(forma_role)
            roles = tuple(sn_roles)
            desc = f"Single-node stack: {self.executor_model} on {self.executor_target} ({self.executor_engine})."

        slug = cartridge_slug(title)
        cheat_codes = default_cheat_codes_for_application(self.application, cart_id=slug)

        return CartridgeSpec(
            name=title,
            cart_id=slug,
            workflow=self.workflow,
            application=self.application,
            description=desc,
            shell_color=self.shell_color,
            roles=roles,
            router=CartridgeRouter(threshold_tokens=self.threshold_tokens),
            compiler=CartridgeCompiler(
                chunk_token_budget=chunk_b,
                pack_token_budget=pack_b,
                slice_token_budget=slice_b,
            ),
            safety=CartridgeSafety(preserve_warm_cluster=self.preserve_warm_cluster),
            cheat_codes=cheat_codes,
            active_cheat_code=cheat_codes[0].code if cheat_codes else "",
        )

    def blast(self) -> CartridgeSpec:
        """Save (blast!) the current cartridge into `CartridgeLibrary` so `TTS -> MENU -> CARTRIDGES` lists it."""
        spec = self.build_spec()
        saved_path = self.library.save(spec)
        self.selected_cart_id = spec.cart_id
        self.blasted_at = float(self._clock())
        where = saved_path.name if saved_path is not None else f"{spec.cart_id}.cart.toml"
        self.status_message = f"★ BLASTED {spec.name} ({where}) — ready in TTS -> MENU -> CARTRIDGES!"
        if self._on_blasted is not None:
            self._on_blasted(spec)
        return spec

    def _fields(self) -> list[_Field]:
        chunk_b, pack_b, slice_b = _BUDGET_PRESETS[self.budget_idx % len(_BUDGET_PRESETS)]
        carts = list(self.library.list())
        if self.selected_cart_id:
            ids = [c.cart_id for c in carts]
            pos = (ids.index(self.selected_cart_id) + 1) if self.selected_cart_id in ids else 0
            cur_spec = self.library.get(self.selected_cart_id)
            label_name = cur_spec.name if cur_spec is not None else self.name
            saved_val = f"{label_name} ({pos}/{len(carts)})" if pos else f"{label_name}"
        else:
            saved_val = f"+ NEW CARTRIDGE ({len(carts)} saved)"
        fields: list[_Field] = [
            _Field("saved_cart", "saved cartridge", "cycle", saved_val),
            _Field("name", "cartridge name", "text", self.name),
            _Field("workflow", "workflow", "cycle", WORKFLOW_LABELS[self.workflow]),
            _Field("application", "application", "cycle", APPLICATION_LABELS.get(self.application, "NONE")),
            _Field("shell_color", "shell texture", "cycle", self.shell_color.upper()),
        ]
        if self.application == "comfyui":
            fields.extend(
                [
                    _Field("preserve_warm_cluster", "warm GB10 guard", "bool", "PROTECTED" if self.preserve_warm_cluster else "ALLOW SWAP"),
                ]
            )
        elif self.workflow == "3-tier-hybrid":
            fields.extend(
                [
                    _Field("compiler_model", "compiler model", "cycle", self.compiler_model),
                    _Field("compiler_target", "compiler target", "cycle", self.compiler_target),
                    _Field("compiler_engine", "compiler engine", "cycle", self.compiler_engine),
                    _Field("compiler_thinking", "compiler think", "bool", "ON" if self.compiler_thinking else "OFF"),
                    _Field("compiler_structured", "compiler schema", "bool", "ON" if self.compiler_structured else "OFF"),
                    _Field("executor_model", "executor model", "cycle", self.executor_model),
                    _Field("executor_target", "executor target", "cycle", self.executor_target),
                    _Field("executor_ctx", "executor ctx", "cycle", f"{self.executor_ctx:,}"),
                    _Field("executor_thinking", "executor think", "bool", "ON" if self.executor_thinking else "OFF"),
                    _Field("threshold_tokens", "route threshold", "cycle", f"{self.threshold_tokens:,} tok"),
                    _Field("budgets", "pack budgets", "cycle", f"{chunk_b // 1000}k / {pack_b / 1000:.1f}k / {slice_b // 1000}k"),
                    _Field("preserve_warm_cluster", "warm GB10 guard", "bool", "PROTECTED" if self.preserve_warm_cluster else "ALLOW SWAP"),
                ]
            )
        elif self.workflow == "tp-cluster":
            fields.extend(
                [
                    _Field("compiler_model", "cluster model", "cycle", self.compiler_model),
                    _Field("compiler_target", "tp target", "cycle", self.compiler_target),
                    _Field("compiler_engine", "engine", "cycle", self.compiler_engine),
                    _Field("compiler_ctx", "context length", "cycle", f"{self.compiler_ctx:,}"),
                    _Field("compiler_concurrency", "concurrency", "cycle", str(self.compiler_concurrency)),
                    _Field("compiler_thinking", "thinking", "bool", "ON" if self.compiler_thinking else "OFF"),
                    _Field("compiler_structured", "structured out", "bool", "ON" if self.compiler_structured else "OFF"),
                    _Field("preserve_warm_cluster", "warm GB10 guard", "bool", "PROTECTED" if self.preserve_warm_cluster else "ALLOW SWAP"),
                ]
            )
        else:
            fields.extend(
                [
                    _Field("executor_model", "model", "cycle", self.executor_model),
                    _Field("executor_target", "target", "cycle", self.executor_target),
                    _Field("executor_engine", "engine", "cycle", self.executor_engine),
                    _Field("executor_ctx", "context length", "cycle", f"{self.executor_ctx:,}"),
                    _Field("executor_thinking", "thinking", "bool", "ON" if self.executor_thinking else "OFF"),
                    _Field("executor_structured", "structured out", "bool", "ON" if self.executor_structured else "OFF"),
                ]
            )
        is_existing = bool(self.selected_cart_id and self.library.get(self.selected_cart_id) is not None)
        blast_label = "★ SAVE CHANGES" if is_existing else "★ BLAST CARTRIDGE"
        blast_hint = f"update {cartridge_slug(self.name)}.cart.toml" if is_existing else "save new .cart.toml"
        fields.append(_Field("blast", blast_label, "action", blast_hint))
        fields.append(_Field("new_cart", "+ NEW CARTRIDGE", "action", "start a blank draft"))
        if is_existing and not is_protected_cartridge(self.selected_cart_id, self.library.get(self.selected_cart_id)):
            if self.confirm_delete_id == self.selected_cart_id:
                fields.append(
                    _Field(
                        "delete_cart",
                        f"⚠ CONFIRM DELETE {self.name}?",
                        "action",
                        "Y / Enter confirm · N / Esc cancel",
                    )
                )
            else:
                fields.append(
                    _Field(
                        "delete_cart",
                        "✕ DELETE CARTRIDGE",
                        "action",
                        f"remove {self.selected_cart_id}.cart.toml",
                    )
                )
        return fields

    @staticmethod
    def _step_cycle(options: Sequence[object], current: object, delta: int) -> object:
        if not options:
            return current
        try:
            idx = list(options).index(current)
        except ValueError:
            idx = 0
        return options[(idx + delta) % len(options)]

    def _adjust(self, field: _Field, delta: int) -> None:
        key = field.key
        if key == "saved_cart":
            self.cycle_saved_cartridge(delta)
        elif key == "workflow":
            self.workflow = str(self._step_cycle(WORKFLOWS, self.workflow, delta))
        elif key == "application":
            self.application = str(self._step_cycle(APPLICATIONS, self.application, delta))
            if self.application == "comfyui":
                self.workflow = "single-node"
        elif key == "shell_color":
            self.shell_color = str(self._step_cycle(SHELL_COLOR_ORDER, self.shell_color, delta))
        elif key == "compiler_model":
            self.compiler_model = str(self._step_cycle(self._models, self.compiler_model, delta))
        elif key == "compiler_target":
            self.compiler_target = str(self._step_cycle(self._targets, self.compiler_target, delta))
        elif key == "compiler_engine":
            self.compiler_engine = str(self._step_cycle(ENGINES, self.compiler_engine, delta))
        elif key == "compiler_ctx":
            self.compiler_ctx = int(self._step_cycle(_CTX_PRESETS, self.compiler_ctx, delta))  # type: ignore[arg-type]
        elif key == "compiler_concurrency":
            self.compiler_concurrency = int(self._step_cycle(_CONCURRENCY_PRESETS, self.compiler_concurrency, delta))  # type: ignore[arg-type]
        elif key == "compiler_thinking":
            self.compiler_thinking = not self.compiler_thinking
        elif key == "compiler_structured":
            self.compiler_structured = not self.compiler_structured
        elif key == "executor_model":
            self.executor_model = str(self._step_cycle(self._models, self.executor_model, delta))
        elif key == "executor_target":
            self.executor_target = str(self._step_cycle(self._targets, self.executor_target, delta))
        elif key == "executor_engine":
            self.executor_engine = str(self._step_cycle(ENGINES, self.executor_engine, delta))
        elif key == "executor_ctx":
            self.executor_ctx = int(self._step_cycle(_CTX_PRESETS, self.executor_ctx, delta))  # type: ignore[arg-type]
        elif key == "executor_thinking":
            self.executor_thinking = not self.executor_thinking
        elif key == "executor_structured":
            self.executor_structured = not self.executor_structured
        elif key == "threshold_tokens":
            self.threshold_tokens = int(self._step_cycle(_THRESHOLD_PRESETS, self.threshold_tokens, delta))  # type: ignore[arg-type]
        elif key == "budgets":
            self.budget_idx = (self.budget_idx + delta) % len(_BUDGET_PRESETS)
        elif key == "preserve_warm_cluster":
            self.preserve_warm_cluster = not self.preserve_warm_cluster

    def handle_key(self, key: str, data: str = "") -> str | None:
        """Handle navigation, value cycling, text typing, blasting, and confirmed deletion while focused (`alt+t`)."""
        k = (key or "").lower()

        # When delete confirmation is armed, intercept Y/Enter (confirm) and N/Esc (cancel) first!
        if self.confirm_delete_id:
            if k in ("y", "enter", "return"):
                if self.confirm_delete_id == self.selected_cart_id:
                    return "eject" if self.delete_selected_cartridge() else "noop"
                self.confirm_delete_id = ""
                return "noop"
            if k in ("n", "escape", "esc"):
                self.cancel_delete_confirmation()
                return "nav"
            # Any other key dismisses confirmation before continuing normally.
            self.confirm_delete_id = ""

        if k in ("escape", "esc"):
            self.focused = False
            return "unfocus"

        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))
        cur = fields[self.cursor]

        if k in ("shift-tab", "backtab", "s-tab", "\x1b[z"):
            first_action = next((i for i, f in enumerate(fields) if f.kind == "action"), 0)
            self.cursor = 0 if cur.kind == "action" else first_action
            return "nav"
        if k == "up":
            self.cursor = (self.cursor - 1) % len(fields)
            return "nav"
        if k == "down":
            self.cursor = (self.cursor + 1) % len(fields)
            return "nav"
        if k == "left":
            if cur.kind in ("cycle", "bool"):
                self._adjust(cur, -1)
                return "edit"
            return "noop"
        if k == "right":
            if cur.kind in ("cycle", "bool"):
                self._adjust(cur, 1)
                return "edit"
            return "noop"
        if k in ("enter", "return"):
            if cur.key == "blast":
                self.blast()
                return "blasted"
            if cur.key == "new_cart":
                self.start_new_draft()
                return "loaded"
            if cur.key == "delete_cart":
                return "nav" if self.request_delete_selected_cartridge() else "noop"
            if cur.kind in ("cycle", "bool"):
                self._adjust(cur, 1)
                return "edit"
            return "nav"

        # Quick-delete selected custom cartridge with `Delete` (arms confirmation prompt)
        if cur.key != "name" and k in ("delete", "del"):
            return "nav" if self.request_delete_selected_cartridge() else "noop"

        # Quick-cycle saved cartridges with `[` / `]` from anywhere outside text-typing on `name`
        if cur.key != "name" and k in ("[", "]"):
            self.cycle_saved_cartridge(-1 if k == "[" else 1)
            return "loaded"

        # Editable cartridge name text input when cursor sits on `name`.
        if cur.key == "name":
            if k in ("backspace", "ctrl-h"):
                self.name = self.name[:-1]
                return "edit"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and len(self.name) < 22:
                if ch.isalnum() or ch in "-_ ":
                    self.name = (self.name + ch.upper().replace(" ", "-"))[:22]
                    return "edit"
        elif k == " ":
            if cur.key == "delete_cart":
                return "nav" if self.request_delete_selected_cartridge() else "noop"
            if cur.kind in ("cycle", "bool"):
                self._adjust(cur, 1)
                return "edit"
        return None

    def _preview_bento(self, box_w: int) -> list[str]:
        inner_w = max(12, int(box_w) - 4)
        theme = get_active_theme()
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        muted = default_role_sgr("muted")
        border = fg_hex(theme.border_zinc) if hasattr(theme, "border_zinc") else muted
        shell = fg_hex(SHELL_COLORS.get(self.shell_color, SHELL_COLORS["vermilion"]))

        cart_w = min(inner_w, 28)
        pad_l = " " * max(0, (inner_w - cart_w) // 2)
        inner_cart = max(4, cart_w - 6)
        face_name = truncate_ansi_cells((self.name or "UNNAMED").upper(), inner_cart).center(inner_cart)
        wf = truncate_ansi_cells(WORKFLOW_LABELS[self.workflow], inner_cart).center(inner_cart)

        flashing = (self._clock() - self.blasted_at) < 1.5
        cart_rows = [
            f"{pad_l}{shell}╭{'═' * (cart_w - 2)}╮{ANSI_RESET}",
            f"{pad_l}{shell}│▓{ANSI_RESET} {muted}{'─' * inner_cart}{ANSI_RESET} {shell}▓│{ANSI_RESET}",
            f"{pad_l}{shell}│▒{ANSI_RESET} {ANSI_BOLD}{cream}{face_name}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {shell}▒│{ANSI_RESET}",
            f"{pad_l}{shell}│░{ANSI_RESET} {shell}{'━' * inner_cart}{ANSI_RESET} {shell}░│{ANSI_RESET}",
            f"{pad_l}{shell}│≡{ANSI_RESET} {muted}{wf}{ANSI_RESET} {shell}≡│{ANSI_RESET}",
            f"{pad_l}{shell}│▓{ANSI_RESET} {border}{'▪' * inner_cart}{ANSI_RESET} {shell}▓│{ANSI_RESET}",
            f"{pad_l}{shell}└┬{'─' * (cart_w - 4)}┬┘{ANSI_RESET}",
        ]

        saved_carts = self.library.list()
        saved_count = len(saved_carts)
        body = [
            _pad(f"{ANSI_BOLD}{red}CARTRIDGE PREVIEW{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
            "",
            *cart_rows,
            "",
            _pad(f"{muted}spec {cream}tanukura.cartridge/v1{ANSI_RESET}", inner_w),
            _pad(f"{muted}file {cream}{cartridge_slug(self.name)}.cart.toml{ANSI_RESET}", inner_w),
            "",
            _pad(f"{ANSI_BOLD}{red}SAVED CARTS ({saved_count}){ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
        ]
        for spec in saved_carts[:5]:
            active_mark = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if spec.cart_id == self.selected_cart_id else " "
            dot = f"{fg_hex(spec.shell_hex)}■{ANSI_RESET}"
            body.append(_pad(f"{active_mark} {dot} {cream}{spec.name}{ANSI_RESET}", inner_w))
        if saved_count > 5:
            body.append(_pad(f"  {muted}+{saved_count - 5} more (←/→ to cycle){ANSI_RESET}", inner_w))
        body.extend(
            [
                "",
                _pad(f"{ANSI_BOLD}{red}WORKSHOP KEYS{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w),
                _pad(f"{cream}←/→{ANSI_RESET}   {red}cycle cart / value{ANSI_RESET}", inner_w),
                _pad(f"{cream}[ / ]{ANSI_RESET} {red}prev / next cart{ANSI_RESET}", inner_w),
                _pad(f"{cream}↑/↓{ANSI_RESET}   {red}pick field{ANSI_RESET}", inner_w),
                _pad(f"{cream}enter{ANSI_RESET} {red}blast / save{ANSI_RESET}", inner_w),
                _pad(f"{cream}del{ANSI_RESET}   {red}delete custom cart{ANSI_RESET}", inner_w),
                _pad(f"{cream}esc{ANSI_RESET}   {red}return to chat{ANSI_RESET}", inner_w),
            ]
        )
        return _bento_box("型", "BLASTED!" if flashing else "PREVIEW", body, box_w, active=flashing or self.focused)

    def render(self, width: int, height: int) -> list[str]:
        return self.render_at(width, height, origin=None)

    def render_at(self, width: int, height: int, origin: tuple[int, int] | None = None) -> list[str]:
        """Render the `EMULATOR` Cartridge Blaster centered over the continuous Wagara canvas."""
        w = max(8, int(width))
        h = max(3, int(height))
        theme = get_active_theme()
        cream = fg_hex(theme.cream)
        red = fg_hex(theme.primary)
        muted = default_role_sgr("muted")
        ok = default_role_sgr("ok")

        from tanukura_tui.ui import get_bento_gap_cols

        side_preview = w >= LEGEND_MIN_SIDE_BY_SIDE_WIDTH and h >= 18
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

        inner_w = max(8, box_w - 4)
        fields = self._fields()
        self.cursor = max(0, min(self.cursor, len(fields) - 1))

        body: list[str] = [
            _pad(
                f"{muted}Build a {cream}tanukura.cartridge/v1{muted} recipe & blast it to {cream}MENU -> CARTRIDGES{ANSI_RESET}",
                inner_w,
            ),
            "",
        ]
        lbl_w = min(20, max(12, inner_w // 4))
        for idx, field in enumerate(fields):
            selected = idx == self.cursor
            ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
            if field.kind == "action":
                if idx > 0 and fields[idx - 1].kind != "action":
                    body.append("")
                if selected:
                    btn = f"{ANSI_BOLD}{red}[ {field.label} ]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                else:
                    btn = f"{cream}[ {field.label} ]{ANSI_RESET}"
                body.append(_pad(f"{ptr} {btn}  {muted}{field.value_text}{ANSI_RESET}", inner_w))
            else:
                lbl_sgr = f"{ANSI_BOLD}{cream}" if selected else muted
                lbl = f"{lbl_sgr}{field.label:<{lbl_w}}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                if field.kind == "text":
                    caret = f"{red}█{ANSI_RESET}" if (selected and self.focused) else ""
                    val = f"{ANSI_BOLD}{cream}{field.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{caret}"
                elif field.kind == "cycle":
                    arrows = f"{red}◀ {ANSI_RESET}" if selected else "  "
                    arrows_r = f"{red} ▶{ANSI_RESET}" if selected else ""
                    val_sgr = fg_hex(SHELL_COLORS.get(self.shell_color, theme.cream)) if field.key == "shell_color" else cream
                    val = f"{arrows}{ANSI_BOLD if selected else ''}{val_sgr}{field.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{arrows_r}"
                else:
                    val_sgr = ok if field.value_text in ("ON", "PROTECTED") else muted
                    val = f"  {ANSI_BOLD if selected else ''}{val_sgr}{field.value_text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
                body.append(_pad(f"{ptr} {lbl} {val}", inner_w))

        body.append("")
        status_sgr = (
            f"{ANSI_BOLD}{red}"
            if "CONFIRM DELETE" in self.status_message
            else (ok if "BLASTED" in self.status_message else muted)
        )
        body.append(_pad(f"{status_sgr}{self.status_message}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))

        title = "EMULATOR · CARTRIDGE BLASTER · FOCUS" if self.focused else "EMULATOR · CARTRIDGE BLASTER"
        main_box = _bento_box("鋳", title, body, box_w, active=self.focused)
        preview_box = self._preview_bento(prev_w) if side_preview else []

        top_push = 1 if h >= 6 else 0
        total_rows = max(h, top_push + len(main_box), top_push + len(preview_box))
        protected: list[tuple[int, int, int, int]] = [(pad_left, top_push, box_w, len(main_box))]
        if side_preview and preview_box:
            protected.append((prev_x, top_push, prev_w, len(preview_box)))

        spacer = " " * w
        left_margin = " " * pad_left
        mid_gap = " " * gap_cols
        blank_main = " " * box_w

        result: list[str] = []
        for r in range(total_rows):
            mi = r - top_push
            m_piece = main_box[mi] if 0 <= mi < len(main_box) else None
            p_piece = preview_box[mi] if (side_preview and 0 <= mi < len(preview_box)) else None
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
