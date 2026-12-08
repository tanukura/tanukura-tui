"""`tanukura.cartridge/v1` — Declarative AI Inference Recipe Protocol & Cartridge Library (`tanukura-tui`).

A *Cartridge* packages a complete, reproducible inference stack ("recipe") as a single portable
`.cart.toml` document:

- **Workflow / Hardware Topology** (strictly pure compute topologies):
  - `3-tier-hybrid` (`3T`): Cluster Compiler (e.g. Spark TP2) + Local Executor (e.g. RTX 5060 Ti) + Bridge Router
  - `tp-cluster` (`TP`): Multi-node Tensor Parallel cluster (e.g. `spark-tp2`)
  - `single-node` (`1N`): Single GPU / local host node
- **Optional Application** (`""`, `"comfyui"`, `"forma"`):
  - Enables application-specific runtime settings and binds a **ROM Genie** catalog of named
    **Cheat Codes** (templates with cart-unique `XXXX-XXXX` Game Genie hex codes, model & custom
    node dependencies, and hot-swap support).
- **Assigned Models & Per-Model Settings**: target, engine (`tensorfold` / `vllm` / `lmstudio` /
  `comfyui` / `forma`), endpoint, context length, thinking/reasoning mode, structured output
  capability, concurrency, and extra request params.
- **Router & Compiler Budgets** (for `3-tier-hybrid`): measured token threshold, cross-file routing
  rules, chunk / pack / hydrated-slice token budgets.
- **Hardware Safety Guards**: e.g. `preserve_warm_cluster = true` so local boot/shutdown never stops
  a warm shared GB10 TensorFold engine behind the user's back.

Zero external dependencies: uses Python stdlib `tomllib` to parse and a deterministic pure-Python
TOML writer to save newly blasted cartridges.
"""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tanukura_tui.rom_genie import (
    CheatAgentInterface,
    CheatCode,
    CheatComputePlacement,
    CheatModelDep,
    HostModelAudit,
    builtin_comfyui_cheat_codes,
    builtin_dsf_v41_gb10_cheat_codes,
    builtin_forma_cheat_codes,
    builtin_samurai_cheat_codes,
    builtin_unsloth_cheat_codes,
    default_cheat_codes_for_application,
    generate_cheat_hex_code,
    normalize_cheat_hex_code,
    placement_preset,
)

SCHEMA_VERSION = "tanukura.cartridge/v1"

WORKFLOWS: tuple[str, ...] = ("3-tier-hybrid", "tp-cluster", "single-node")
WORKFLOW_LABELS: dict[str, str] = {
    "3-tier-hybrid": "3-TIER HYBRID",
    "tp-cluster": "TP CLUSTER",
    "single-node": "SINGLE NODE",
}

APPLICATIONS: tuple[str, ...] = ("", "comfyui", "forma", "unsloth")
APPLICATION_LABELS: dict[str, str] = {
    "": "NONE",
    "comfyui": "COMFYUI",
    "forma": "FORMA",
    "unsloth": "UNSLOTH",
}

ENGINES: tuple[str, ...] = ("tensorfold", "vllm", "lmstudio", "comfyui", "forma", "unsloth")

SHELL_COLORS: dict[str, str] = {
    "vermilion": "#E63946",
    "indigo": "#4EA1FF",
    "jade": "#57C785",
    "amber": "#E8B949",
    "obsidian": "#A89F91",
}
SHELL_COLOR_ORDER: tuple[str, ...] = tuple(SHELL_COLORS.keys())

DEVICE_LED_STATES: tuple[str, ...] = ("off", "ready", "ok", "warn", "crit")
DEVICE_LED_HEX: dict[str, str] = {
    "off": "#787882",    # grey  — powered off / empty slot
    "ready": "#4EA1FF",  # blue  — cartridge seated, ready to boot
    "ok": "#57C785",     # green — booted & healthy
    "warn": "#E8B949",   # yellow — degraded / throttle / pressure
    "crit": "#E63946",   # red   — error / OOM / engine unreachable
}

__all__ = [
    "APPLICATIONS",
    "APPLICATION_LABELS",
    "DEVICE_LED_HEX",
    "DEVICE_LED_STATES",
    "ENGINES",
    "PROTECTED_CARTRIDGE_IDS",
    "SCHEMA_VERSION",
    "SHELL_COLORS",
    "SHELL_COLOR_ORDER",
    "WORKFLOWS",
    "WORKFLOW_LABELS",
    "CartridgeCompiler",
    "CartridgeLibrary",
    "CartridgeRole",
    "CartridgeRouter",
    "CartridgeSafety",
    "CartridgeSpec",
    "CheatAgentInterface",
    "CheatCode",
    "CheatComputePlacement",
    "CheatModelDep",
    "HostModelAudit",
    "builtin_dsf_v41_gb10",
    "builtin_easel_comfyui",
    "builtin_forma_forge",
    "builtin_samurai_katana",
    "builtin_unsloth_forge",
    "cartridge_from_toml",
    "cartridge_slug",
    "cartridge_to_toml",
    "is_protected_cartridge",
]


PROTECTED_CARTRIDGE_IDS: frozenset[str] = frozenset({"samurai-katana", "easel-comfyui", "comfyui"})


def is_protected_cartridge(cart_id: str, spec: CartridgeSpec | None = None) -> bool:
    """Return True if a built-in cartridge (`SAMURAI-KATANA`, `EASEL-COMFYUI` / ComfyUI) cannot be deleted."""
    cid = (cart_id or "").strip().lower()
    if cid in PROTECTED_CARTRIDGE_IDS:
        return True
    if spec is not None:
        if spec.cart_id.strip().lower() in PROTECTED_CARTRIDGE_IDS:
            return True
        if (spec.name or "").strip().upper() in {"SAMURAI-KATANA", "EASEL-COMFYUI", "COMFYUI"}:
            return True
    return False


def cartridge_slug(name: str) -> str:
    """Turn a cartridge title (`SAMURAI-KATANA`) into a safe filename slug (`samurai-katana`)."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (name or "").strip()).strip("-").lower()
    return cleaned or "custom-cart"


@dataclass(frozen=True)
class CartridgeRole:
    """One model + hardware target + engine configuration inside a cartridge recipe."""

    role: str
    model: str
    target: str = ""
    engine: str = "lmstudio"
    endpoint: str = ""
    context_length: int = 16384
    max_tokens: int = 2048
    concurrency: int = 4
    thinking: bool = False
    structured_output: bool = True
    extra_params: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", str(self.role or "primary").strip().lower())
        object.__setattr__(self, "model", str(self.model or "").strip())
        object.__setattr__(self, "target", str(self.target or "").strip())
        eng = str(self.engine or "lmstudio").strip().lower()
        object.__setattr__(self, "engine", eng if eng in ENGINES else "lmstudio")
        object.__setattr__(self, "endpoint", str(self.endpoint or "").strip())
        object.__setattr__(self, "context_length", max(512, int(self.context_length)))
        object.__setattr__(self, "max_tokens", max(64, int(self.max_tokens)))
        object.__setattr__(self, "concurrency", max(1, int(self.concurrency)))
        object.__setattr__(self, "thinking", bool(self.thinking))
        object.__setattr__(self, "structured_output", bool(self.structured_output))
        if isinstance(self.extra_params, Mapping):
            pairs = tuple((str(k), str(v)) for k, v in self.extra_params.items())
        else:
            pairs = tuple((str(k), str(v)) for k, v in self.extra_params)
        object.__setattr__(self, "extra_params", pairs)


@dataclass(frozen=True)
class CartridgeRouter:
    """Routing & OpenAI-compatible bridge policy for `3-tier-hybrid` cartridges."""

    bridge_endpoint: str = "http://127.0.0.1:8766/v1"
    bridge_model_id: str = "tanukura-tensor"
    status_endpoint: str = "http://127.0.0.1:8765/status"
    threshold_tokens: int = 17000
    cross_file_min_tokens: int = 12000
    cross_file_min_files: int = 3


@dataclass(frozen=True)
class CartridgeCompiler:
    """Map/reduce/hydrate ContextPack token budgets for `3-tier-hybrid` cartridges."""

    chunk_token_budget: int = 24000
    pack_token_budget: int = 2500
    slice_token_budget: int = 12000


@dataclass(frozen=True)
class CartridgeSafety:
    """Hardware & cluster safety invariants enforced on Boot / Shutdown."""

    preserve_warm_cluster: bool = True
    vram_margin_gb: float = 1.5


@dataclass(frozen=True)
class CartridgeSpec:
    """One complete `tanukura.cartridge/v1` inference recipe + ROM Genie Cheat Codes."""

    name: str
    workflow: str = "3-tier-hybrid"
    description: str = ""
    shell_color: str = "vermilion"
    roles: tuple[CartridgeRole, ...] = ()
    router: CartridgeRouter = field(default_factory=CartridgeRouter)
    compiler: CartridgeCompiler = field(default_factory=CartridgeCompiler)
    safety: CartridgeSafety = field(default_factory=CartridgeSafety)
    cart_id: str = ""
    builtin: bool = False
    schema: str = SCHEMA_VERSION
    application: str = ""
    cheat_codes: tuple[CheatCode, ...] = ()
    active_cheat_code: str = ""

    def __post_init__(self) -> None:
        raw_title = (self.name or "").strip()
        title = raw_title if raw_title else "CUSTOM-CART"
        object.__setattr__(self, "name", title)
        raw_wf = str(self.workflow or "3-tier-hybrid").strip().lower()
        app = str(self.application or "").strip().lower()
        # Migrate legacy `comfyui-studio` pseudo-workflow into clean `single-node` + `application="comfyui"`.
        if raw_wf == "comfyui-studio":
            raw_wf = "single-node"
            if not app:
                app = "comfyui"
        object.__setattr__(self, "workflow", raw_wf if raw_wf in WORKFLOWS else "3-tier-hybrid")
        object.__setattr__(self, "application", app if app in APPLICATIONS else "")
        color = str(self.shell_color or "vermilion").strip().lower()
        object.__setattr__(self, "shell_color", color if color in SHELL_COLORS else "vermilion")
        object.__setattr__(self, "roles", tuple(self.roles))
        cid = (self.cart_id or cartridge_slug(title)).strip().lower()
        object.__setattr__(self, "cart_id", cid)
        object.__setattr__(self, "schema", SCHEMA_VERSION)

        codes = tuple(self.cheat_codes)
        object.__setattr__(self, "cheat_codes", codes)
        norm_active = normalize_cheat_hex_code(self.active_cheat_code)
        if codes:
            valid_codes = {c.code for c in codes}
            if norm_active not in valid_codes:
                norm_active = codes[0].code
        object.__setattr__(self, "active_cheat_code", norm_active)

    @property
    def workflow_label(self) -> str:
        return WORKFLOW_LABELS.get(self.workflow, self.workflow.upper())

    @property
    def application_label(self) -> str:
        return APPLICATION_LABELS.get(self.application, self.application.upper() or "NONE")

    @property
    def shell_hex(self) -> str:
        return SHELL_COLORS.get(self.shell_color, SHELL_COLORS["vermilion"])

    @property
    def active_cheat(self) -> CheatCode | None:
        """Return the currently enabled ROM Genie Cheat Code for this cartridge (1 active at a time)."""
        if not self.cheat_codes:
            return None
        if self.active_cheat_code:
            for item in self.cheat_codes:
                if item.code == self.active_cheat_code:
                    return item
        return self.cheat_codes[0]

    def cheat_by_code(self, code: str) -> CheatCode | None:
        target = normalize_cheat_hex_code(code)
        if not target:
            return None
        for item in self.cheat_codes:
            if item.code == target:
                return item
        return None

    def with_active_cheat(self, code: str) -> CartridgeSpec:
        """Return a new `CartridgeSpec` with `code` selected as the single active Cheat Code."""
        found = self.cheat_by_code(code)
        if found is None:
            return self
        return replace(self, active_cheat_code=found.code)

    def with_updated_cheat(self, updated_cheat: CheatCode, *, activate: bool = False) -> CartridgeSpec:
        """Replace an existing Cheat Code (matched by `code`) or append it if new."""
        replaced = False
        new_codes: list[CheatCode] = []
        for item in self.cheat_codes:
            if item.code == updated_cheat.code:
                new_codes.append(updated_cheat)
                replaced = True
            else:
                new_codes.append(item)
        if not replaced:
            new_codes.append(updated_cheat)
        return replace(
            self,
            cheat_codes=tuple(new_codes),
            active_cheat_code=updated_cheat.code if activate else self.active_cheat_code,
        )

    def with_added_cheat(
        self,
        name: str,
        *,
        group: str = "Custom",
        template_id: str = "",
        description: str = "",
        template_url: str = "",
        models: tuple[CheatModelDep, ...] = (),
        custom_nodes: tuple[str, ...] = (),
        node_types: tuple[str, ...] = (),
        settings: tuple[tuple[str, str], ...] = (),
        placement: CheatComputePlacement | None = None,
        agent_interface: CheatAgentInterface | None = None,
        activate: bool = True,
    ) -> tuple[CartridgeSpec, CheatCode]:
        """Mint a new cart-unique `XXXX-XXXX` Cheat Code and attach it to this cartridge."""
        from tanukura_tui.rom_genie import (
            comfyui_local_agent_interface,
            llm_agent_interface_for_placement,
            placement_preset,
        )

        existing = [c.code for c in self.cheat_codes]
        seed = template_id or name or f"custom-{len(existing) + 1}"
        hex_code = generate_cheat_hex_code(self.cart_id, seed, existing_codes=existing)

        eff_plc = placement
        if eff_plc is None:
            if self.workflow == "tp-cluster":
                eff_plc = placement_preset("sparks-tp")
            elif self.workflow == "3-tier-hybrid":
                eff_plc = placement_preset("hybrid-5060ti-sparks")
            else:
                eff_plc = placement_preset("local-5060ti")

        eff_iface = agent_interface
        if eff_iface is None:
            if self.application == "comfyui":
                eff_iface = comfyui_local_agent_interface(eff_plc)
            elif self.roles:
                eff_iface = llm_agent_interface_for_placement(eff_plc)
            else:
                eff_iface = CheatAgentInterface()

        eff_settings = settings
        if not eff_settings and self.application != "comfyui" and self.roles:
            primary = self.roles[0]
            default_pairs: list[tuple[str, str]] = [
                ("primary_model", primary.model),
                ("primary_host", primary.target or eff_plc.diffusion_host),
                ("enable_thinking", "true" if primary.thinking else "false"),
                ("reasoning_effort", "auto" if primary.thinking else "none"),
                ("context_length", str(primary.context_length)),
                ("max_tokens", str(primary.max_tokens)),
                ("temperature", "auto"),
                ("top_p", "auto"),
                ("eval_batch_size", "auto"),
                ("concurrency", str(primary.concurrency)),
                ("structured_output", "true" if primary.structured_output else "false"),
            ]
            if len(self.roles) > 1:
                sec = self.roles[1]
                default_pairs.extend(
                    [
                        ("secondary_model", sec.model),
                        ("secondary_host", sec.target or eff_plc.aux_host),
                    ]
                )
            eff_settings = tuple(default_pairs)

        eff_models = models
        if not eff_models and self.application != "comfyui" and self.roles and self.roles[0].model:
            eff_models = (CheatModelDep(self.roles[0].model, self.roles[0].engine or "llm"),)

        created = CheatCode(
            code=hex_code,
            name=name,
            group=group,
            template_id=template_id or cartridge_slug(name),
            description=description,
            template_url=template_url,
            models=eff_models,
            custom_nodes=custom_nodes,
            node_types=node_types,
            settings=eff_settings,
            placement=eff_plc,
            agent_interface=eff_iface,
        )
        updated = replace(
            self,
            cheat_codes=(*self.cheat_codes, created),
            active_cheat_code=created.code if activate else self.active_cheat_code,
        )
        return updated, created

    def with_cloned_cheat(
        self,
        source_code: str,
        name: str,
        *,
        activate: bool = True,
    ) -> tuple[CartridgeSpec, CheatCode]:
        """Clone an existing Cheat Code (all params, models & placement) under a fresh `XXXX-XXXX` code."""
        src = self.cheat_by_code(source_code)
        if src is None:
            return self.with_added_cheat(name, activate=activate)
        existing = [c.code for c in self.cheat_codes]
        clean_name = (name or "").strip() or f"{src.name} Custom"
        hex_code = generate_cheat_hex_code(
            self.cart_id,
            f"clone-{src.code}-{clean_name}",
            existing_codes=existing,
        )
        cloned = replace(
            src,
            code=hex_code,
            name=clean_name,
            template_id=cartridge_slug(clean_name),
            favorite=False,
        )
        updated = replace(
            self,
            cheat_codes=(*self.cheat_codes, cloned),
            active_cheat_code=cloned.code if activate else self.active_cheat_code,
        )
        return updated, cloned

    def role_by_name(self, name: str) -> CartridgeRole | None:
        target = name.strip().lower()
        for role in self.roles:
            if role.role == target:
                return role
        return None


def builtin_samurai_katana() -> CartridgeSpec:
    """The flagship built-in cartridge: Tanukura's 3-tier hybrid coding stack (`tanukura-tensor`)."""
    codes = builtin_samurai_cheat_codes()
    return CartridgeSpec(
        name="SAMURAI-KATANA",
        cart_id="samurai-katana",
        workflow="3-tier-hybrid",
        application="",
        description="3-tier hybrid coding stack: Spark TP2 ContextPack compiler + RTX 5060 Ti executor + Bridge.",
        shell_color="vermilion",
        roles=(
            CartridgeRole(
                role="compiler",
                model="DeepSeek-V4.1-Flash-1017",
                target="spark-tp2",
                engine="tensorfold",
                endpoint="http://192.168.1.149:8888/v1",
                context_length=131072,
                max_tokens=1024,
                concurrency=4,
                thinking=False,
                structured_output=False,
            ),
            CartridgeRole(
                role="executor",
                model="prism-ml/bonsai-27b",
                target="spire-gpu",
                engine="lmstudio",
                endpoint="http://127.0.0.1:1234/v1",
                context_length=16384,
                max_tokens=4096,
                concurrency=1,
                thinking=False,
                structured_output=True,
            ),
        ),
        router=CartridgeRouter(
            bridge_endpoint="http://127.0.0.1:8766/v1",
            bridge_model_id="tanukura-tensor",
            status_endpoint="http://127.0.0.1:8765/status",
            threshold_tokens=17000,
            cross_file_min_tokens=12000,
            cross_file_min_files=3,
        ),
        compiler=CartridgeCompiler(
            chunk_token_budget=24000,
            pack_token_budget=2500,
            slice_token_budget=12000,
        ),
        safety=CartridgeSafety(
            preserve_warm_cluster=True,
            vram_margin_gb=1.5,
        ),
        cheat_codes=codes,
        active_cheat_code=codes[0].code,
        builtin=True,
    )


def builtin_easel_comfyui() -> CartridgeSpec:
    """Built-in ComfyUI application cartridge (`EASEL-COMFYUI`, `single-node` + `application="comfyui"`).

    Boots the CPU GUI front end (`:8188`) + RTX 5060 Ti CUDA worker (`:8189`), frees local LM Studio
    VRAM on the 5060 Ti before loading, and loads/hot-swaps grouped ComfyUI workflow templates
    ("Cheat Codes") through the ROM Genie while strictly protecting the warm GB10 Sparks cluster.
    """
    codes = builtin_comfyui_cheat_codes()
    required_models = ",".join(
        (
            "diffusion_models/trellis_2_int8_convrot.safetensors",
            "diffusion_models/pixal3d_int8_convrot.safetensors",
            "vae/trellis_2_shape_vae_bf16.safetensors",
            "vae/trellis_2_texture_vae_bf16.safetensors",
            "clip_vision/dino_v3_L_naf_fp32.safetensors",
            "background_removal/birefnet.safetensors",
            "geometry_estimation/moge_2_vitl_normal_fp16.safetensors",
        )
    )
    templates = ",".join(
        (
            "3d_pixal3d_trellis2_image_to_model",
            "3d_pixal3d_multi_views",
            "3d_moge_perspective_to_mesh",
            "3d_moge_panorama_to_mesh",
        )
    )
    return CartridgeSpec(
        name="EASEL-COMFYUI",
        cart_id="easel-comfyui",
        workflow="single-node",
        application="comfyui",
        description="ComfyUI Studio (tanukura-easel): GUI :8188 + 5060 Ti worker :8189 + ROM Genie templates.",
        shell_color="jade",
        roles=(
            CartridgeRole(
                role="server",
                model="ComfyUI GUI (CPU)",
                target="spire-cpu",
                engine="comfyui",
                endpoint="http://127.0.0.1:8188",
                context_length=4096,
                max_tokens=1024,
                concurrency=1,
                thinking=False,
                structured_output=False,
                extra_params=(("easel_role", "server"),),
            ),
            CartridgeRole(
                role="worker",
                model="ComfyUI CUDA Worker (5060 Ti)",
                target="spire-gpu",
                engine="comfyui",
                endpoint="http://127.0.0.1:8189",
                context_length=4096,
                max_tokens=1024,
                concurrency=1,
                thinking=False,
                structured_output=False,
                extra_params=(
                    ("easel_role", "worker"),
                    ("unload_local_llm", "true"),
                    ("templates", templates),
                    ("required_models", required_models),
                ),
            ),
        ),
        safety=CartridgeSafety(
            preserve_warm_cluster=True,
            vram_margin_gb=2.0,
        ),
        cheat_codes=codes,
        active_cheat_code=codes[0].code,  # 1991-001E: Anima: Anime Text to Image
        builtin=True,
    )


def builtin_forma_forge() -> CartridgeSpec:
    """Built-in Forma headless 3D CAD cartridge (`FORMA-FORGE`, `3-tier-hybrid` (`3T`) + `application="forma"`).

    Uses a strictly separated `3-tier-hybrid` layout (never merging the local RTX 5060 Ti into
    the GB10 Sparks TP2 cluster):
    - **Compiler (`spark-tp2`)**: `DeepSeek-V4.1-Flash-1017` via TensorFold (`:8888`, `ctx 128k`)
    - **Executor (`spire-gpu`)**: `qwen3.5-9b` via LM Studio (`:1234`, `ctx 32k`, vision-capable)
    - **CAD Kernel (`spire-cpu`)**: Native pure-Rust `forma` CLI / `forma-mcp` / `forma-server` /
      `forma-print` binaries in `F:\\REPOS\\forma` (zero GPU, GBNF grammar ready).
    """
    codes = builtin_forma_cheat_codes()
    return CartridgeSpec(
        name="FORMA-FORGE",
        cart_id="forma-forge",
        workflow="3-tier-hybrid",
        application="forma",
        description="Forma pure-Rust 3D CAD: Spark TP2 planner + standalone 5060 Ti VLM executor + CPU MCP/HTTP.",
        shell_color="indigo",
        roles=(
            CartridgeRole(
                role="compiler",
                model="DeepSeek-V4.1-Flash-1017",
                target="spark-tp2",
                engine="tensorfold",
                endpoint="http://192.168.1.149:8888/v1",
                context_length=131072,
                max_tokens=2048,
                concurrency=4,
                thinking=False,
                structured_output=False,
            ),
            CartridgeRole(
                role="executor",
                model="qwen3.5-9b",
                target="spire-gpu",
                engine="lmstudio",
                endpoint="http://127.0.0.1:1234/v1",
                context_length=32768,
                max_tokens=4096,
                concurrency=1,
                thinking=False,
                structured_output=True,
                extra_params=(
                    ("vision", "true"),
                    ("fallback_model", "prism-ml/bonsai-27b"),
                    ("gbnf_grammar", r"F:\REPOS\forma\grammar\forma_pipe.gbnf"),
                ),
            ),
            CartridgeRole(
                role="forma",
                model="Forma 0.4.4 (Rust CPU · MCP + HTTP)",
                target="spire-cpu",
                engine="forma",
                endpoint="http://127.0.0.1:8080",
                context_length=4096,
                max_tokens=1024,
                concurrency=4,
                thinking=False,
                structured_output=True,
                extra_params=(
                    ("repo_dir", r"F:\REPOS\forma"),
                    ("cli_bin", r"F:\REPOS\forma\target\release\forma.exe"),
                    ("mcp_bin", r"F:\REPOS\forma\target\release\forma-mcp.exe"),
                    ("server_bin", r"F:\REPOS\forma\target\release\forma-server.exe"),
                    ("print_bin", r"F:\REPOS\forma\target\release\forma-print.exe"),
                    ("gbnf_grammar", r"F:\REPOS\forma\grammar\forma_pipe.gbnf"),
                    ("skill_doc", r"F:\REPOS\forma\SKILL.md"),
                ),
            ),
        ),
        router=CartridgeRouter(
            bridge_endpoint="http://127.0.0.1:8766/v1",
            bridge_model_id="tanukura-tensor",
            status_endpoint="http://127.0.0.1:8765/status",
            threshold_tokens=12000,
            cross_file_min_tokens=8000,
            cross_file_min_files=3,
        ),
        compiler=CartridgeCompiler(
            chunk_token_budget=24000,
            pack_token_budget=2500,
            slice_token_budget=12000,
        ),
        safety=CartridgeSafety(
            preserve_warm_cluster=True,
            vram_margin_gb=2.0,
        ),
        cheat_codes=codes,
        active_cheat_code=codes[0].code,
        builtin=True,
    )


def builtin_dsf_v41_gb10() -> CartridgeSpec:
    """Built-in direct dual-GB10 Sparks TensorFold TP2 cartridge (`DSF-V4.1-1017 x2 (GB10)`).

    Routes directly to the warm TensorFold TP=2 cluster across `hot-stuff-aa24` (rank 0, head `:8888`)
    and `stud-muffin-c82a` (rank 1) over 200GbE ConnectX-7 — bypassing the local 5060 Ti executor and
    local 3-tier bridge when you want straight DeepSeek-V4.1-Flash-1017 inference.
    """
    codes = builtin_dsf_v41_gb10_cheat_codes()
    return CartridgeSpec(
        name="DSF-V4.1-1017 x2 (GB10)",
        cart_id="dsf-v4-1-1017-x2-gb10",
        workflow="tp-cluster",
        application="",
        description="Direct DeepSeek-V4.1-Flash-1017 EXL3 TensorFold TP2 across both GB10 Sparks (hot-stuff-aa24 + stud-muffin-c82a).",
        shell_color="amber",
        roles=(
            CartridgeRole(
                role="primary",
                model="DeepSeek-V4.1-Flash-1017",
                target="spark-tp2",
                engine="tensorfold",
                endpoint="http://192.168.1.149:8888/v1",
                context_length=131072,
                max_tokens=4096,
                concurrency=4,
                thinking=False,
                structured_output=False,
                extra_params=(
                    ("tp_size", "2"),
                    ("members", "spark-a,spark-b"),
                    ("model_key", "dsv41-1017-exl3"),
                    ("enable_thinking", "false"),
                ),
            ),
        ),
        safety=CartridgeSafety(
            preserve_warm_cluster=True,
            vram_margin_gb=1.5,
        ),
        cheat_codes=codes,
        active_cheat_code=codes[0].code,
        builtin=True,
    )


def builtin_unsloth_forge() -> CartridgeSpec:
    """Built-in standalone Unsloth Fine-Tuning & Canon Manifest Foundry cartridge (`UNSLOTH-FORGE`).

    Trains domain-grounded, character-consistent, or schema-constrained small models (0.6B–8B QLoRA,
    bf16 LoRA, GRPO, DPO) using centralized Model Vault weights, an optional OpenAI-compatible Teacher
    endpoint for synthetic dataset generation & adversarial evaluation, and hot-swappable GGUF LoRA export.
    """
    codes = builtin_unsloth_cheat_codes()
    return CartridgeSpec(
        name="UNSLOTH-FORGE",
        cart_id="unsloth-forge",
        workflow="single-node",
        application="unsloth",
        description=(
            "Unsloth Fine-Tuning Foundry: QLoRA / GRPO student trainer + Canon Manifest integrity engine + "
            "optional Teacher synthesis & hot-swappable GGUF LoRA export."
        ),
        shell_color="jade",
        roles=(
            CartridgeRole(
                role="trainer",
                model="Qwen3-4B-Instruct-2507",
                target="spire-gpu",
                engine="unsloth",
                endpoint="wsl://NVIDIA-Workbench/unsloth",
                context_length=4096,
                max_tokens=1024,
                concurrency=1,
                thinking=True,
                structured_output=True,
                extra_params=(
                    ("method", "sft_qlora"),
                    ("quant", "4bit-nf4"),
                    ("train_on_responses_only", "true"),
                    ("export_format", "gguf_lora"),
                ),
            ),
            CartridgeRole(
                role="teacher",
                model="DeepSeek-V4.1-Flash-1017",
                target="spark-tp2",
                engine="tensorfold",
                endpoint="http://192.168.1.149:8888/v1",
                context_length=131072,
                max_tokens=4096,
                concurrency=4,
                thinking=False,
                structured_output=True,
                extra_params=(("read_only_inference", "true"),),
            ),
        ),
        safety=CartridgeSafety(
            preserve_warm_cluster=True,
            vram_margin_gb=1.5,
        ),
        cheat_codes=codes,
        active_cheat_code=codes[0].code,
        builtin=True,
    )


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _toml_bool(value: bool) -> str:
    return "true" if value else "false"


def _toml_str_list(items: tuple[str, ...]) -> str:
    return "[" + ", ".join(_toml_str(v) for v in items) + "]"


def cartridge_to_toml(spec: CartridgeSpec) -> str:
    """Serialize a `CartridgeSpec` into deterministic, human-readable `tanukura.cartridge/v1` TOML."""
    lines = [
        f"schema = {_toml_str(SCHEMA_VERSION)}",
        "",
        "[cartridge]",
        f"id = {_toml_str(spec.cart_id)}",
        f"name = {_toml_str(spec.name)}",
        f"workflow = {_toml_str(spec.workflow)}",
    ]
    if spec.application:
        lines.append(f"application = {_toml_str(spec.application)}")
    lines.extend(
        [
            f"shell_color = {_toml_str(spec.shell_color)}",
            f"description = {_toml_str(spec.description)}",
            "",
        ]
    )
    for role in spec.roles:
        lines.extend(
            [
                f"[roles.{role.role}]",
                f"model = {_toml_str(role.model)}",
                f"target = {_toml_str(role.target)}",
                f"engine = {_toml_str(role.engine)}",
                f"endpoint = {_toml_str(role.endpoint)}",
                f"context_length = {role.context_length}",
                f"max_tokens = {role.max_tokens}",
                f"concurrency = {role.concurrency}",
                f"thinking = {_toml_bool(role.thinking)}",
                f"structured_output = {_toml_bool(role.structured_output)}",
            ]
        )
        if role.extra_params:
            kv = ", ".join(f"{k} = {_toml_str(v)}" for k, v in role.extra_params)
            lines.append(f"extra_params = {{ {kv} }}")
        lines.append("")

    if spec.workflow == "3-tier-hybrid":
        lines.extend(
            [
                "[router]",
                f"bridge_endpoint = {_toml_str(spec.router.bridge_endpoint)}",
                f"bridge_model_id = {_toml_str(spec.router.bridge_model_id)}",
                f"status_endpoint = {_toml_str(spec.router.status_endpoint)}",
                f"threshold_tokens = {spec.router.threshold_tokens}",
                f"cross_file_min_tokens = {spec.router.cross_file_min_tokens}",
                f"cross_file_min_files = {spec.router.cross_file_min_files}",
                "",
                "[compiler]",
                f"chunk_token_budget = {spec.compiler.chunk_token_budget}",
                f"pack_token_budget = {spec.compiler.pack_token_budget}",
                f"slice_token_budget = {spec.compiler.slice_token_budget}",
                "",
            ]
        )

    lines.extend(
        [
            "[safety]",
            f"preserve_warm_cluster = {_toml_bool(spec.safety.preserve_warm_cluster)}",
            f"vram_margin_gb = {spec.safety.vram_margin_gb}",
            "",
        ]
    )

    if spec.cheat_codes or spec.active_cheat_code:
        lines.append("[rom_genie]")
        if spec.active_cheat_code:
            lines.append(f"active_code = {_toml_str(spec.active_cheat_code)}")
        # Compact catalog mode for large bundled ComfyUI catalog (277 templates):
        # reference the bundled catalog and serialize ONLY user-modified or custom Cheat Codes!
        use_catalog = spec.application == "comfyui" and len(spec.cheat_codes) > 32
        if use_catalog:
            lines.append('catalog = "comfyui-official"')
            base_map = {c.code: c for c in builtin_comfyui_cheat_codes()}
            codes_to_write = tuple(c for c in spec.cheat_codes if base_map.get(c.code) != c)
        else:
            codes_to_write = spec.cheat_codes
        lines.append("")
        for cheat in codes_to_write:
            lines.extend(
                [
                    "[[rom_genie.codes]]",
                    f"code = {_toml_str(cheat.code)}",
                    f"name = {_toml_str(cheat.name)}",
                    f"group = {_toml_str(cheat.group)}",
                ]
            )
            if cheat.template_id:
                lines.append(f"template_id = {_toml_str(cheat.template_id)}")
            if cheat.description:
                lines.append(f"description = {_toml_str(cheat.description)}")
            if cheat.template_url:
                lines.append(f"template_url = {_toml_str(cheat.template_url)}")
            if cheat.custom_nodes:
                lines.append(f"custom_nodes = {_toml_str_list(cheat.custom_nodes)}")
            if cheat.node_types:
                lines.append(f"node_types = {_toml_str_list(cheat.node_types)}")
            if cheat.node_count:
                lines.append(f"node_count = {cheat.node_count}")
            if cheat.link_count:
                lines.append(f"link_count = {cheat.link_count}")
            if cheat.min_app_version:
                lines.append(f"min_app_version = {_toml_str(cheat.min_app_version)}")
            if cheat.size_gb > 0:
                lines.append(f"size_gb = {cheat.size_gb}")
            if cheat.favorite:
                lines.append("favorite = true")
            plc = cheat.placement
            plc_parts = [
                f"mode = {_toml_str(plc.mode)}",
                f"diffusion_host = {_toml_str(plc.diffusion_host)}",
                f"encoder_host = {_toml_str(plc.encoder_host)}",
                f"aux_host = {_toml_str(plc.aux_host)}",
                f"spark_attention = {_toml_str(plc.spark_attention)}",
                f"spark_reserve_vram_gb = {plc.spark_reserve_vram_gb}",
                f"spark_bf16 = {_toml_bool(plc.spark_bf16)}",
                f"spark_dynamic_vram = {_toml_bool(plc.spark_dynamic_vram)}",
            ]
            lines.append(f"placement = {{ {', '.join(plc_parts)} }}")
            if cheat.settings:
                kv = ", ".join(f"{k} = {_toml_str(v)}" for k, v in cheat.settings)
                lines.append(f"settings = {{ {kv} }}")
            if cheat.models:
                model_tables = []
                for m in cheat.models:
                    parts = [f"name = {_toml_str(m.name)}", f"directory = {_toml_str(m.directory)}"]
                    if m.url:
                        parts.append(f"url = {_toml_str(m.url)}")
                    if m.size_gb > 0:
                        parts.append(f"size_gb = {m.size_gb}")
                    model_tables.append("{ " + ", ".join(parts) + " }")
                lines.append(f"models = [{', '.join(model_tables)}]")
            if cheat.agent_interface.is_configured:
                ai = cheat.agent_interface
                ai_parts = [f"protocol = {_toml_str(ai.protocol)}", f"scope = {_toml_str(ai.scope)}"]
                if ai.api_base:
                    ai_parts.append(f"api_base = {_toml_str(ai.api_base)}")
                if ai.endpoints:
                    ai_parts.append(f"endpoints = {_toml_str_list(ai.endpoints)}")
                if ai.mcp_command:
                    ai_parts.append(f"mcp_command = {_toml_str(ai.mcp_command)}")
                if ai.mcp_url:
                    ai_parts.append(f"mcp_url = {_toml_str(ai.mcp_url)}")
                if ai.auth_mode:
                    ai_parts.append(f"auth_mode = {_toml_str(ai.auth_mode)}")
                if ai.callers:
                    ai_parts.append(f"callers = {_toml_str(ai.callers)}")
                if ai.docs:
                    ai_parts.append(f"docs = {_toml_str_list(ai.docs)}")
                lines.append(f"agent_interface = {{ {', '.join(ai_parts)} }}")
            lines.append("")

    return "\n".join(lines)


def cartridge_from_toml(text: str, *, builtin: bool = False) -> CartridgeSpec:
    """Parse a `tanukura.cartridge/v1` TOML document into a validated `CartridgeSpec`."""
    raw = tomllib.loads(text)
    meta = raw.get("cartridge") or {}
    if not isinstance(meta, dict):
        meta = {}
    name = str(meta.get("name") or meta.get("id") or "CUSTOM-CART")
    cart_id = str(meta.get("id") or cartridge_slug(name))
    workflow = str(meta.get("workflow") or "3-tier-hybrid")
    application = str(meta.get("application") or "")
    shell_color = str(meta.get("shell_color") or "vermilion")
    description = str(meta.get("description") or "")

    # Migrate legacy `comfyui-studio` workflow into `single-node` + `application="comfyui"`.
    if workflow.strip().lower() == "comfyui-studio":
        workflow = "single-node"
        if not application:
            application = "comfyui"

    raw_roles = raw.get("roles") or {}
    roles: list[CartridgeRole] = []
    if isinstance(raw_roles, dict):
        for role_name, entry in raw_roles.items():
            if not isinstance(entry, dict):
                continue
            extra_raw = entry.get("extra_params")
            extra_pairs: tuple[tuple[str, str], ...] = ()
            if isinstance(extra_raw, dict):
                extra_pairs = tuple((str(k), str(v)) for k, v in extra_raw.items())
            roles.append(
                CartridgeRole(
                    role=str(role_name),
                    model=str(entry.get("model") or ""),
                    target=str(entry.get("target") or ""),
                    engine=str(entry.get("engine") or "lmstudio"),
                    endpoint=str(entry.get("endpoint") or ""),
                    context_length=int(entry.get("context_length") or 16384),
                    max_tokens=int(entry.get("max_tokens") or 2048),
                    concurrency=int(entry.get("concurrency") or 4),
                    thinking=bool(entry.get("thinking", False)),
                    structured_output=bool(entry.get("structured_output", True)),
                    extra_params=extra_pairs,
                )
            )

    # Infer application from role engines when upgrading pre-ROM-Genie TOML files on disk.
    if not application:
        engines_seen = {r.engine for r in roles}
        if "comfyui" in engines_seen:
            application = "comfyui"
        elif "forma" in engines_seen:
            application = "forma"

    r_raw = raw.get("router") or {}
    if not isinstance(r_raw, dict):
        r_raw = {}
    router = CartridgeRouter(
        bridge_endpoint=str(r_raw.get("bridge_endpoint") or "http://127.0.0.1:8766/v1"),
        bridge_model_id=str(r_raw.get("bridge_model_id") or "tanukura-tensor"),
        status_endpoint=str(r_raw.get("status_endpoint") or "http://127.0.0.1:8765/status"),
        threshold_tokens=int(r_raw.get("threshold_tokens") or 17000),
        cross_file_min_tokens=int(r_raw.get("cross_file_min_tokens") or 12000),
        cross_file_min_files=int(r_raw.get("cross_file_min_files") or 3),
    )

    c_raw = raw.get("compiler") or {}
    if not isinstance(c_raw, dict):
        c_raw = {}
    compiler = CartridgeCompiler(
        chunk_token_budget=int(c_raw.get("chunk_token_budget") or 24000),
        pack_token_budget=int(c_raw.get("pack_token_budget") or 2500),
        slice_token_budget=int(c_raw.get("slice_token_budget") or 12000),
    )

    s_raw = raw.get("safety") or {}
    if not isinstance(s_raw, dict):
        s_raw = {}
    safety = CartridgeSafety(
        preserve_warm_cluster=bool(s_raw.get("preserve_warm_cluster", True)),
        vram_margin_gb=float(s_raw.get("vram_margin_gb") or 1.5),
    )

    rg_raw = raw.get("rom_genie") or {}
    if not isinstance(rg_raw, dict):
        rg_raw = {}
    active_code = str(rg_raw.get("active_code") or "")
    catalog_ref = str(rg_raw.get("catalog") or "").strip().lower()
    parsed_codes: list[CheatCode] = []
    raw_codes = rg_raw.get("codes")
    if isinstance(raw_codes, list):
        for entry in raw_codes:
            if not isinstance(entry, dict):
                continue
            raw_models = entry.get("models")
            models: list[CheatModelDep] = []
            if isinstance(raw_models, list):
                for m_item in raw_models:
                    if isinstance(m_item, dict) and m_item.get("name"):
                        models.append(
                            CheatModelDep(
                                name=str(m_item.get("name") or ""),
                                directory=str(m_item.get("directory") or "diffusion_models"),
                                url=str(m_item.get("url") or ""),
                                size_gb=float(m_item.get("size_gb") or 0.0),
                            )
                        )
            raw_settings = entry.get("settings")
            settings_pairs: tuple[tuple[str, str], ...] = ()
            if isinstance(raw_settings, dict):
                settings_pairs = tuple((str(k), str(v)) for k, v in raw_settings.items())
            raw_ai = entry.get("agent_interface")
            if isinstance(raw_ai, dict):
                agent_iface = CheatAgentInterface(
                    protocol=str(raw_ai.get("protocol") or ""),
                    scope=str(raw_ai.get("scope") or "local-lan"),
                    api_base=str(raw_ai.get("api_base") or ""),
                    endpoints=tuple(str(x) for x in (raw_ai.get("endpoints") or []) if x),
                    mcp_command=str(raw_ai.get("mcp_command") or ""),
                    mcp_url=str(raw_ai.get("mcp_url") or ""),
                    auth_mode=str(raw_ai.get("auth_mode") or "none-local"),
                    callers=str(raw_ai.get("callers") or ""),
                    docs=tuple(str(x) for x in (raw_ai.get("docs") or []) if x),
                )
            else:
                agent_iface = CheatAgentInterface()
            raw_plc = entry.get("placement")
            if isinstance(raw_plc, dict):
                plc = CheatComputePlacement(
                    mode=str(raw_plc.get("mode") or "local-5060ti"),
                    diffusion_host=str(raw_plc.get("diffusion_host") or "spire-gpu"),
                    encoder_host=str(raw_plc.get("encoder_host") or "spire-gpu"),
                    aux_host=str(raw_plc.get("aux_host") or "spire-gpu"),
                    spark_attention=str(raw_plc.get("spark_attention") or "sage"),
                    spark_reserve_vram_gb=int(raw_plc.get("spark_reserve_vram_gb") or 8),
                    spark_bf16=bool(raw_plc.get("spark_bf16", True)),
                    spark_dynamic_vram=bool(raw_plc.get("spark_dynamic_vram", True)),
                )
            else:
                plc = placement_preset("local-5060ti")
            parsed_codes.append(
                CheatCode(
                    code=str(entry.get("code") or ""),
                    name=str(entry.get("name") or "Unnamed Cheat"),
                    group=str(entry.get("group") or "General"),
                    template_id=str(entry.get("template_id") or ""),
                    description=str(entry.get("description") or ""),
                    template_url=str(entry.get("template_url") or ""),
                    models=tuple(models),
                    custom_nodes=tuple(str(x) for x in (entry.get("custom_nodes") or []) if x),
                    node_types=tuple(str(x) for x in (entry.get("node_types") or []) if x),
                    node_count=int(entry.get("node_count") or 0),
                    link_count=int(entry.get("link_count") or 0),
                    min_app_version=str(entry.get("min_app_version") or ""),
                    size_gb=float(entry.get("size_gb") or 0.0),
                    settings=settings_pairs,
                    agent_interface=agent_iface,
                    placement=plc,
                    favorite=bool(entry.get("favorite", False)),
                )
            )

    if catalog_ref == "comfyui-official" or (application == "comfyui" and len(parsed_codes) < 32):
        base_codes = list(builtin_comfyui_cheat_codes())
        by_code = {c.code: idx for idx, c in enumerate(base_codes)}
        for override in parsed_codes:
            if override.code in by_code:
                base_codes[by_code[override.code]] = override
            else:
                base_codes.append(override)
        cheat_codes_tuple = tuple(base_codes)
    else:
        cheat_codes_tuple = tuple(parsed_codes)
        if not cheat_codes_tuple:
            cheat_codes_tuple = default_cheat_codes_for_application(application, cart_id=cart_id)

    return CartridgeSpec(
        name=name,
        cart_id=cart_id,
        workflow=workflow,
        application=application,
        description=description,
        shell_color=shell_color,
        roles=tuple(roles),
        router=router,
        compiler=compiler,
        safety=safety,
        cheat_codes=cheat_codes_tuple,
        active_cheat_code=active_code,
        builtin=builtin,
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cart-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class CartridgeLibrary:
    """In-memory + on-disk library of `.cart.toml` recipes, always seeded with `SAMURAI-KATANA`."""

    def __init__(self, directory: Path | None = None) -> None:
        self._dir = Path(directory) if directory is not None else None
        self._items: dict[str, CartridgeSpec] = {}
        self.reload()

    @property
    def directory(self) -> Path | None:
        return self._dir

    def reload(self) -> tuple[CartridgeSpec, ...]:
        """Load built-in templates plus every `*.cart.toml` saved in `directory`."""
        loaded: dict[str, CartridgeSpec] = {}
        samurai = builtin_samurai_katana()
        loaded[samurai.cart_id] = samurai

        if self._dir is not None:
            # Ensure the built-in SAMURAI-KATANA file exists on disk as a readable reference.
            samurai_path = self._dir / f"{samurai.cart_id}.cart.toml"
            if not samurai_path.exists():
                try:
                    _atomic_write_text(samurai_path, cartridge_to_toml(samurai))
                except OSError:
                    pass
            if self._dir.is_dir():
                for path in sorted(self._dir.glob("*.cart.toml")):
                    try:
                        spec = cartridge_from_toml(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    loaded[spec.cart_id] = spec

        self._items = loaded
        return self.list()

    def list(self) -> tuple[CartridgeSpec, ...]:
        """Return cartridges in display order: `SAMURAI-KATANA` first, then alphabetical."""
        def _sort_key(spec: CartridgeSpec) -> tuple[int, str]:
            return (0 if spec.cart_id == "samurai-katana" else 1, spec.name)

        return tuple(sorted(self._items.values(), key=_sort_key))

    def get(self, cart_id: str) -> CartridgeSpec | None:
        return self._items.get((cart_id or "").strip().lower())

    def save(self, spec: CartridgeSpec) -> Path | None:
        """Blast (persist) a cartridge to `<directory>/<cart_id>.cart.toml` and register it live."""
        self._items[spec.cart_id] = spec
        if self._dir is None:
            return None
        target = self._dir / f"{spec.cart_id}.cart.toml"
        _atomic_write_text(target, cartridge_to_toml(spec))
        return target

    def delete(self, cart_id: str) -> bool:
        """Remove a custom cartridge from memory and `<directory>/<cart_id>.cart.toml` (protected built-ins cannot be deleted)."""
        cid = (cart_id or "").strip().lower()
        if not cid or is_protected_cartridge(cid, self._items.get(cid)):
            return False
        removed = self._items.pop(cid, None)
        if self._dir is not None:
            target = self._dir / f"{cid}.cart.toml"
            try:
                if target.is_file():
                    target.unlink()
                    return True
            except OSError:
                return False
        return removed is not None

    def as_dicts(self) -> list[dict[str, Any]]:
        """Compact summary dicts for diagnostics or external callers."""
        return [
            {
                "id": c.cart_id,
                "name": c.name,
                "workflow": c.workflow,
                "application": c.application,
                "shell_color": c.shell_color,
                "roles": [r.role for r in c.roles],
                "active_cheat_code": c.active_cheat_code,
                "cheat_code_count": len(c.cheat_codes),
            }
            for c in self.list()
        ]
