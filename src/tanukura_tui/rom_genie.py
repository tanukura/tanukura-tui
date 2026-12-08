"""ROM Genie & Cheat Code engine (`tanukura-tui`) — full 277-template ComfyUI catalog, multi-host Spark/5060 Ti placement & agent API/MCP contracts.

A *Cartridge* owns its hardware topology (`3-tier-hybrid`, `tp-cluster`, `single-node`) and optional
*Application* (`""`, `"comfyui"`, `"forma"`). The permanently seated **ROM Genie** sits between the
Cartridge and the **Tanukura Tensor System** console and holds a catalog of **Cheat Codes** — named
application templates carrying:
- A cart-unique 8-digit hex Game Genie code (`XXXX-XXXX`) woven with iconic retro game bytes.
- Real model dependencies (`CheatModelDep`), custom nodes (`cnr_id`), node/link graph metadata,
  and per-template settings.
- **Multi-Host Compute Placement (`CheatComputePlacement`)**:
  - `local-5060ti`: RTX 5060 Ti (`spire-gpu`, 16 GB VRAM)
  - `spark-a`: DGX Spark A (`hot-stuff-aa24`, 128 GB unified GB10)
  - `spark-b`: DGX Spark B (`stud-muffin-c82a`, 128 GB unified GB10)
  - `sparks-tp`: Dual-Spark TP / xDiT Ring-USP Parallel over 200GbE ConnectX-7 (`10.100.32.x`)
  - `sparks-split`: Pipeline Split across Spark A (Diffusion) + Spark B (Encoders / Upscale / Audio)
  - `hybrid-5060ti-sparks`: Heavy UNet/DiT on Spark (128 GB) + pre/post/VAE/ControlNet on 5060 Ti
    (strictly separated over ComfyUI HTTP API — never merges 5060 Ti into Spark TP!)
- **GB10 Unified-Memory Best Practices** (synthesized from Apache-2.0 `NVIDIA/dgx-spark-playbooks`,
  MIT `bjarkebolding/spark-comfyui`, and MIT `Triplany/comfyui-dgx-spark`):
  `--reserve-vram 8`, `SPARK_ATTENTION=sage|sdpa|ck`, `SPARK_BF16=1`, `comfy-aimdo` DynamicVRAM
  (never `--gpu-only`), and `SHM_SIZE=16g`.
- **Local/LAN Agent Interface (`CheatAgentInterface`)**: HTTP/WS API routes + stdio MCP commands +
  `auth_mode="none-local"` so host PC, Sparks, and local coding agents can call your running
  local ComfyUI / Forma instances with zero paid API keys.

Zero external dependencies: Python stdlib only.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

__all__ = [
    "COMFYUI_GROUPS",
    "COMPUTE_PLACEMENTS",
    "COMPUTE_PLACEMENT_LABELS",
    "HOST_DISPLAY_NAMES",
    "ICONIC_GENIE_HALF_WORDS",
    "LLM_CONCURRENCY_PRESETS",
    "LLM_CONTEXT_PRESETS",
    "LLM_EVAL_BATCH_PRESETS",
    "LLM_HOST_ENDPOINTS",
    "LLM_MAX_TOKENS_PRESETS",
    "LLM_REASONING_EFFORT_PRESETS",
    "LLM_TEMPERATURE_PRESETS",
    "LLM_TOP_P_PRESETS",
    "MODEL_DISPLAY_ALIASES",
    "SPARK_ATTENTIONS",
    "UNSLOTH_BASE_MODEL_PRESETS",
    "UNSLOTH_EPOCH_PRESETS",
    "UNSLOTH_EXPORT_PRESETS",
    "UNSLOTH_LORA_RANK_PRESETS",
    "UNSLOTH_LR_PRESETS",
    "UNSLOTH_METHOD_PRESETS",
    "UNSLOTH_QUANT_PRESETS",
    "UNSLOTH_SEQ_LEN_PRESETS",
    "VRAM_HOSTS",
    "CheatAgentInterface",
    "CheatCode",
    "CheatComputePlacement",
    "CheatModelDep",
    "GeneratedOutput",
    "HostModelAudit",
    "ModelDownloadJob",
    "ModelFileProgress",
    "ModelPipelinePlan",
    "ModelResolutionItem",
    "OutputViewerState",
    "builtin_comfyui_cheat_codes",
    "builtin_dsf_v41_gb10_cheat_codes",
    "builtin_forma_cheat_codes",
    "builtin_samurai_cheat_codes",
    "builtin_unsloth_cheat_codes",
    "comfyui_local_agent_interface",
    "default_cheat_codes_for_application",
    "forma_local_agent_interface",
    "generate_cheat_hex_code",
    "group_cheat_codes",
    "llm_agent_interface_for_placement",
    "model_display_alias",
    "normalize_cheat_hex_code",
    "parse_comfyui_workflow_json",
    "placement_preset",
    "samurai_bridge_agent_interface",
    "sparks_tp2_agent_interface",
    "search_cheat_codes",
    "sort_cheat_codes",
    "unsloth_local_agent_interface",
]

ICONIC_GENIE_HALF_WORDS: tuple[str, ...] = (
    "1991",  # Game Genie release year
    "001E",  # Contra 30 lives (0x1E)
    "0063",  # 99 lives (0x63)
    "6502",  # NES 6502 CPU
    "6581",  # SNES 65816 / C64 SID
    "1985",  # NES US launch
    "1990",  # Super Famicom launch
    "00FF",  # Max 8-bit stat
    "7FFF",  # Max signed 16-bit HP
    "C0DE",
    "CAFE",
    "BEEF",
    "1337",
    "FACE",
    "F00D",
    "BABE",
    "A5A5",
    "5A5A",
    "8088",
    "2600",
    "7777",
    "99FF",
    "0420",
    "DEAD",
)

COMFYUI_GROUPS: tuple[str, ...] = (
    "Image",
    "ControlNet",
    "Image Tools",
    "3D Model",
    "Video",
    "Video Tools",
    "Audio",
    "LLM",
    "Utility",
    "Characters & Brand",
)

COMPUTE_PLACEMENTS: tuple[str, ...] = (
    "local-5060ti",
    "spark-a",
    "spark-b",
    "sparks-tp",
    "sparks-split",
    "hybrid-5060ti-sparks",
)

COMPUTE_PLACEMENT_LABELS: dict[str, str] = {
    "local-5060ti": "5060 Ti (16G)",
    "spark-a": "SPARK-A (128G)",
    "spark-b": "SPARK-B (128G)",
    "sparks-tp": "SPARKS TP2 (256G)",
    "sparks-split": "SPARKS SPLIT (A+B)",
    "hybrid-5060ti-sparks": "HYBRID 5060Ti+SPARK",
}

VRAM_HOSTS: tuple[str, ...] = ("spire-gpu", "spark-a", "spark-b")
HOST_DISPLAY_NAMES: dict[str, str] = {
    "spire-gpu": "5060 Ti",
    "spark-a": "spark-a (hot-stuff)",
    "spark-b": "spark-b (stud-muffin)",
    "spark-tp2": "sparks-tp2 (A+B)",
}

SPARK_ATTENTIONS: tuple[str, ...] = ("sage", "sdpa", "ck")

LLM_CONTEXT_PRESETS: tuple[str, ...] = ("8192", "16384", "32768", "65536", "131072", "262144")
LLM_MAX_TOKENS_PRESETS: tuple[str, ...] = ("auto", "1024", "2048", "4096", "8192", "16384", "32768")
LLM_TEMPERATURE_PRESETS: tuple[str, ...] = ("auto", "0.0", "0.2", "0.4", "0.6", "0.7", "0.8", "1.0")
LLM_TOP_P_PRESETS: tuple[str, ...] = ("auto", "0.8", "0.9", "0.95", "1.0")
LLM_EVAL_BATCH_PRESETS: tuple[str, ...] = ("auto", "256", "512", "1024", "2048", "4096", "8192")
LLM_CONCURRENCY_PRESETS: tuple[str, ...] = ("1", "2", "4", "6", "8")
LLM_REASONING_EFFORT_PRESETS: tuple[str, ...] = ("auto", "none", "minimal", "low", "medium", "high")
LLM_HOST_ENDPOINTS: dict[str, str] = {
    "spire-gpu": "http://127.0.0.1:1234/v1",
    "spark-a": "http://192.168.1.149:8888/v1",
    "spark-b": "http://192.168.1.119:8888/v1",
    "spark-tp2": "http://192.168.1.149:8888/v1",
}

_HEX_CODE_RE = re.compile(r"^[0-9A-F]{4}-[0-9A-F]{4}$")
_MD_MODEL_LINK_RE = re.compile(
    r"\[([^\]]+\.(?:safetensors|ckpt|pt|pth|bin|onnx|gguf))\]\((https?://[^)\s]+)\)",
    re.IGNORECASE,
)


def normalize_cheat_hex_code(raw: str) -> str:
    """Normalize an 8-digit hex Game Genie code into `XXXX-XXXX` uppercase, or `""` if invalid."""
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", (raw or "").strip()).upper()
    if len(cleaned) != 8:
        return ""
    return f"{cleaned[:4]}-{cleaned[4:]}"


_WEIGHT_EXTENSIONS: tuple[str, ...] = (".safetensors", ".ckpt", ".gguf", ".pt", ".pth", ".bin", ".onnx")

MODEL_DISPLAY_ALIASES: dict[str, str] = {
    "anima-base-v1.0.safetensors": "Anima Base v1",
    "anima-preview3-base.safetensors": "Anima Preview 3",
    "minimax_h3_fl2va_pruned_int8_convrot.safetensors": "MiniMax H3 FL2VA",
    "moge_2_vitl_normal_fp16.safetensors": "MoGe-2 ViT-L",
    "pixal3d_int8_convrot.safetensors": "Pixal3D Int8",
    "trellis_2_int8_convrot.safetensors": "TRELLIS.2 Int8",
    "z_image_turbo_bf16.safetensors": "Z-Image-Turbo",
}

_NOISY_MODEL_SUFFIXES: tuple[str, ...] = (
    "_pruned_int8_convrot",
    "_int8_convrot",
    "_convrot",
    "_comfyui_bf16",
    "_comfyui_fp16",
    "_comfyui",
    "_fp8_e4m3fn",
    "_e4m3fn",
    "_scaled",
    "_pruned",
)


def model_display_alias(name: str) -> str:
    """Return a concise, human-readable AKA for a model filename or index label."""
    raw = Path(str(name or "").strip()).name if str(name or "").strip() else ""
    if not raw:
        return ""
    low = raw.lower()
    if low in MODEL_DISPLAY_ALIASES:
        return MODEL_DISPLAY_ALIASES[low]
    for ext in _WEIGHT_EXTENSIONS:
        if low.endswith(ext):
            stem = raw[: -len(ext)]
            stem_low = stem.lower()
            for suffix in _NOISY_MODEL_SUFFIXES:
                if stem_low.endswith(suffix):
                    stem = stem[: -len(suffix)]
                    stem_low = stem.lower()
            return stem.replace("_", " ").strip()
    return raw


def generate_cheat_hex_code(
    cart_id: str,
    seed_key: str,
    existing_codes: Sequence[str] = (),
) -> str:
    """Generate a deterministic, cart-unique 8-digit hex Game Genie code (`XXXX-XXXX`)."""
    taken = {c.upper() for c in existing_codes if c}
    base = f"{(cart_id or 'cart').strip().lower()}::{(seed_key or 'cheat').strip().lower()}"
    for attempt in range(256):
        digest = hashlib.sha256(f"{base}#{attempt}".encode()).digest()
        iconic = ICONIC_GENIE_HALF_WORDS[digest[0] % len(ICONIC_GENIE_HALF_WORDS)]
        tail = f"{int.from_bytes(digest[1:3], 'big'):04X}"
        candidate = f"{iconic}-{tail}" if attempt % 2 == 0 else f"{tail}-{iconic}"
        if candidate not in taken and _HEX_CODE_RE.match(candidate):
            return candidate
    fallback = hashlib.sha256(f"{base}#fallback#{len(taken)}".encode()).hexdigest()[:8].upper()
    return f"{fallback[:4]}-{fallback[4:]}"


@dataclass(frozen=True)
class CheatModelDep:
    """One model dependency declared by a workflow template (e.g. ComfyUI `properties.models`)."""

    name: str
    directory: str = "diffusion_models"
    url: str = ""
    size_gb: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", str(self.name or "").strip())
        object.__setattr__(self, "directory", str(self.directory or "diffusion_models").strip().strip("/\\"))
        object.__setattr__(self, "url", str(self.url or "").strip())
        object.__setattr__(self, "size_gb", max(0.0, float(self.size_gb or 0.0)))

    @property
    def rel_path(self) -> str:
        if not self.name:
            return ""
        if "/" in self.name or "\\" in self.name:
            return self.name.replace("\\", "/")
        return f"{self.directory}/{self.name}" if self.directory else self.name


@dataclass(frozen=True)
class CheatComputePlacement:
    """Multi-host VRAM execution placement for a Cheat Code across 5060 Ti + Dual GB10 Sparks.

    Supports single-node (`local-5060ti`, `spark-a`, `spark-b`), dual-Spark distributed
    (`sparks-tp` over 200GbE ConnectX-7), model-per-Spark pipeline split (`sparks-split`), and
    hybrid desktop + Spark split (`hybrid-5060ti-sparks` over local/LAN HTTP API — never merging
    the 5060 Ti into Spark TP).
    """

    mode: str = "local-5060ti"
    diffusion_host: str = "spire-gpu"
    encoder_host: str = "spire-gpu"
    aux_host: str = "spire-gpu"
    spark_attention: str = "sage"  # sage (sm_121) | sdpa | ck (Comfy Kitchen INT8)
    spark_reserve_vram_gb: int = 8  # Critical on GB10 unified memory to prevent hard OOM hangs
    spark_bf16: bool = True
    spark_dynamic_vram: bool = True  # comfy-aimdo DynamicVRAM + async offload (avoid --gpu-only)

    def __post_init__(self) -> None:
        m = str(self.mode or "local-5060ti").strip().lower()
        object.__setattr__(self, "mode", m if m in COMPUTE_PLACEMENTS else "local-5060ti")
        object.__setattr__(self, "diffusion_host", str(self.diffusion_host or "spire-gpu").strip().lower())
        object.__setattr__(self, "encoder_host", str(self.encoder_host or self.diffusion_host).strip().lower())
        object.__setattr__(self, "aux_host", str(self.aux_host or self.diffusion_host).strip().lower())
        attn = str(self.spark_attention or "sage").strip().lower()
        object.__setattr__(self, "spark_attention", attn if attn in SPARK_ATTENTIONS else "sage")
        object.__setattr__(self, "spark_reserve_vram_gb", max(0, min(64, int(self.spark_reserve_vram_gb))))
        object.__setattr__(self, "spark_bf16", bool(self.spark_bf16))
        object.__setattr__(self, "spark_dynamic_vram", bool(self.spark_dynamic_vram))

    @property
    def label(self) -> str:
        return COMPUTE_PLACEMENT_LABELS.get(self.mode, self.mode.upper())

    @property
    def target_hosts(self) -> tuple[str, ...]:
        """Concrete VRAM hosts that must have models verified for this placement."""
        hosts: list[str] = []
        for h in (self.diffusion_host, self.encoder_host, self.aux_host):
            if h == "spark-tp2":
                for sp in ("spark-a", "spark-b"):
                    if sp not in hosts:
                        hosts.append(sp)
            elif h in VRAM_HOSTS and h not in hosts:
                hosts.append(h)
        if self.mode == "sparks-tp":
            for sp in ("spark-a", "spark-b"):
                if sp not in hosts:
                    hosts.append(sp)
        return tuple(hosts) or ("spire-gpu",)

    @property
    def uses_sparks(self) -> bool:
        return any(h in ("spark-a", "spark-b") for h in self.target_hosts)

    def role_map_summary(self) -> str:
        if self.mode == "local-5060ti":
            return "all on 5060 Ti (16G)"
        if self.mode == "spark-a":
            return "all on spark-a (128G GB10)"
        if self.mode == "spark-b":
            return "all on spark-b (128G GB10)"
        if self.mode == "sparks-tp":
            return "TP/xDiT on spark-a + spark-b (200GbE 10.100.32.x)"
        if self.mode == "sparks-split":
            return f"UNet:{self.diffusion_host} · Enc:{self.encoder_host} · Aux:{self.aux_host}"
        return f"UNet:{self.diffusion_host} · Enc:{self.encoder_host} · Pre/VAE:{self.aux_host}"

    def spark_env_vars(self) -> dict[str, str]:
        """Recommended GB10 Spark environment variables (MIT spark-comfyui / comfyui-dgx-spark)."""
        env = {
            "SPARK_ATTENTION": self.spark_attention,
            "SPARK_RESERVE_VRAM": str(self.spark_reserve_vram_gb),
            "SPARK_BF16": "1" if self.spark_bf16 else "0",
            "SPARK_STATIC_VRAM": "0" if self.spark_dynamic_vram else "1",
            "SHM_SIZE": "16g",
        }
        if self.mode == "sparks-tp":
            env["NCCL_SOCKET_IFNAME"] = "enp1s0f1np1"
            env["MASTER_ADDR"] = "10.100.32.1"
            env["WORLD_SIZE"] = "2"
        return env

    def spark_cli_flags(self) -> tuple[str, ...]:
        """Recommended ComfyUI CLI flags for DGX Spark GB10 unified memory (never `--gpu-only`)."""
        flags = ["--reserve-vram", str(self.spark_reserve_vram_gb)]
        if self.spark_bf16:
            flags.append("--bf16-unet")
        if self.spark_attention == "sage":
            flags.append("--use-sage-attention")
        return tuple(flags)


def placement_preset(mode: str) -> CheatComputePlacement:
    """Build a battle-tested default `CheatComputePlacement` for any of the 6 hardware modes."""
    m = (mode or "local-5060ti").strip().lower()
    if m == "spark-a":
        return CheatComputePlacement(
            mode="spark-a",
            diffusion_host="spark-a",
            encoder_host="spark-a",
            aux_host="spark-a",
        )
    if m == "spark-b":
        return CheatComputePlacement(
            mode="spark-b",
            diffusion_host="spark-b",
            encoder_host="spark-b",
            aux_host="spark-b",
        )
    if m == "sparks-tp":
        return CheatComputePlacement(
            mode="sparks-tp",
            diffusion_host="spark-tp2",
            encoder_host="spark-a",
            aux_host="spark-a",
        )
    if m == "sparks-split":
        return CheatComputePlacement(
            mode="sparks-split",
            diffusion_host="spark-a",
            encoder_host="spark-b",
            aux_host="spark-b",
        )
    if m == "hybrid-5060ti-sparks":
        return CheatComputePlacement(
            mode="hybrid-5060ti-sparks",
            diffusion_host="spark-a",
            encoder_host="spark-a",
            aux_host="spire-gpu",
        )
    return CheatComputePlacement(
        mode="local-5060ti",
        diffusion_host="spire-gpu",
        encoder_host="spire-gpu",
        aux_host="spire-gpu",
    )


@dataclass(frozen=True)
class HostModelAudit:
    """Per-VRAM-host model availability check (drives missing-model warnings on 5060 Ti, spark-a, spark-b)."""

    host: str
    present: int = 0
    total: int = 0
    missing: tuple[str, ...] = ()
    reachable: bool = True
    note: str = ""

    @property
    def has_warning(self) -> bool:
        return (not self.reachable) or bool(self.missing)

    @property
    def display_host(self) -> str:
        return HOST_DISPLAY_NAMES.get(self.host, self.host)

    def summary_line(self) -> str:
        if not self.reachable:
            return f"⚠ {self.display_host}: unreachable ({self.note or 'offline'})"
        if self.total == 0:
            return f"✓ {self.display_host}: no external checkpoints needed"
        if self.missing:
            shown = ", ".join(self.missing[:2])
            extra = f" +{len(self.missing) - 2} more" if len(self.missing) > 2 else ""
            return f"⚠ MISSING on {self.display_host} ({self.present}/{self.total}): {shown}{extra}"
        return f"✓ {self.display_host}: {self.present}/{self.total} models ready"


@dataclass(frozen=True)
class ModelResolutionItem:
    """One model dependency's state across ComfyUI -> model-mapper Vault -> HF download -> cipher-crest."""

    dep: CheatModelDep
    status: str = "missing"  # linked | newly_linked | missing | downloaded_verified | hash_mismatch | insufficient_space | error
    target_path: str = ""
    vault_path: str = ""
    expected_sha256: str = ""
    actual_sha256: str = ""
    size_gb: float = 0.0
    message: str = ""

    @property
    def needs_download(self) -> bool:
        return self.status == "missing"

    @property
    def is_ready(self) -> bool:
        return self.status in ("linked", "newly_linked", "downloaded_verified")


@dataclass(frozen=True)
class ModelPipelinePlan:
    """Result of checking a Cheat Code through `model-mapper`, Disk Space check, and `cipher-crest`."""

    cart_id: str
    cheat_code: str
    comfyui_models_dir: str = ""
    vault_root: str = ""
    vault_free_gb: float = 0.0
    vault_total_gb: float = 0.0
    required_download_gb: float = 0.0
    headroom_gb: float = 2.0
    has_disk_space: bool = True
    items: tuple[ModelResolutionItem, ...] = ()
    summary: str = ""

    @property
    def missing_items(self) -> tuple[ModelResolutionItem, ...]:
        return tuple(i for i in self.items if i.needs_download)

    @property
    def newly_linked_count(self) -> int:
        return sum(1 for i in self.items if i.status == "newly_linked")

    @property
    def ready_count(self) -> int:
        return sum(1 for i in self.items if i.is_ready)

    @property
    def needs_user_download_confirm(self) -> bool:
        return bool(self.missing_items) and self.has_disk_space


@dataclass
class ModelFileProgress:
    """Mutable per-file progress state inside a live `ModelDownloadJob`."""

    dep: CheatModelDep
    status: str = "queued"  # linked | newly_linked | queued | downloading | paused | verifying | downloaded_verified | cancelled | hash_mismatch | insufficient_space | error
    bytes_done: int = 0
    bytes_total: int = 0
    message: str = ""
    sha256_prefix: str = ""
    vault_path: str = ""
    target_path: str = ""

    @property
    def is_ready(self) -> bool:
        return self.status in ("linked", "newly_linked", "downloaded_verified")

    @property
    def needs_download(self) -> bool:
        return self.status in ("missing", "queued", "downloading", "paused", "verifying", "cancelled", "error")

    @property
    def percent(self) -> float:
        if self.is_ready:
            return 100.0
        if self.bytes_total <= 0:
            return 0.0
        return max(0.0, min(100.0, (self.bytes_done / self.bytes_total) * 100.0))


class ModelDownloadJob:
    """Thread-safe interactive model manifest prompt & live download workflow (confirm -> progress -> pause/resume/cancel).

    Shared across both the `TTS` and `ROM GENIE` tabs so a ROM load or Cheat Code swap that detects
    missing weights actively asks the user to download them and streams live byte-level progress,
    transfer rate, ETA, SHA-256 verification, pause/resume (HTTP Range), and instant cancel.
    """

    def __init__(
        self,
        *,
        cart_id: str,
        cart_name: str,
        cheat_code: str,
        cheat_name: str,
        plan: ModelPipelinePlan,
        stage: str = "confirm",
        files: Sequence[ModelFileProgress] = (),
        status_detail: str = "",
    ) -> None:
        self._lock = threading.Lock()
        self._unpaused = threading.Event()
        self._unpaused.set()
        self._cancelled = threading.Event()

        self.cart_id: str = str(cart_id or "")
        self.cart_name: str = str(cart_name or "")
        self.cheat_code: str = str(cheat_code or "")
        self.cheat_name: str = str(cheat_name or "")
        self.plan: ModelPipelinePlan = plan
        self.stage: str = stage
        self.files: list[ModelFileProgress] = list(files)
        self.active_index: int = -1
        self.speed_bps: float = 0.0
        self.verify_bytes_done: int = 0
        self.verify_bytes_total: int = 0
        self.status_detail: str = status_detail or plan.summary
        self.started_at: float = 0.0
        self.finished_at: float = 0.0
        self.result_plan: ModelPipelinePlan | None = None

    @classmethod
    def from_plan(
        cls,
        cart_id: str,
        cart_name: str,
        cheat_code: str,
        cheat_name: str,
        plan: ModelPipelinePlan,
    ) -> ModelDownloadJob:
        """Build a live manifest confirmation / download job from a Stage-1 `ModelPipelinePlan`."""
        gib = 1024**3
        entries: list[ModelFileProgress] = []
        for item in plan.items:
            est_bytes = int(round(max(0.0, float(item.size_gb or item.dep.size_gb)) * gib))
            entries.append(
                ModelFileProgress(
                    dep=item.dep,
                    status=item.status,
                    bytes_done=est_bytes if item.is_ready else 0,
                    bytes_total=est_bytes,
                    message=item.message,
                    sha256_prefix=(item.actual_sha256 or item.expected_sha256)[:12],
                    vault_path=item.vault_path,
                    target_path=item.target_path,
                )
            )
        if not plan.missing_items:
            stage = "completed"
        elif not plan.has_disk_space:
            stage = "insufficient_space"
        else:
            stage = "confirm"
        return cls(
            cart_id=cart_id,
            cart_name=cart_name,
            cheat_code=cheat_code,
            cheat_name=cheat_name,
            plan=plan,
            stage=stage,
            files=entries,
            status_detail=plan.summary,
        )

    # -- control signals -----------------------------------------------------
    @property
    def is_prompting(self) -> bool:
        with self._lock:
            return self.stage == "confirm"

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self.stage in ("queued", "downloading", "paused", "verifying")

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self.stage == "paused" or (not self._unpaused.is_set() and not self._cancelled.is_set())

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    @property
    def is_terminal(self) -> bool:
        with self._lock:
            return self.stage in ("completed", "cancelled", "failed", "insufficient_space")

    def begin_download(self) -> None:
        """Transition into active download (`confirm` / `cancelled` / `failed` -> `queued`)."""
        with self._lock:
            self._cancelled.clear()
            self._unpaused.set()
            self.stage = "queued"
            self.active_index = -1
            self.speed_bps = 0.0
            self.verify_bytes_done = 0
            self.verify_bytes_total = 0
            self.started_at = time.monotonic()
            self.finished_at = 0.0
            self.result_plan = None
            for fp in self.files:
                if not fp.is_ready:
                    fp.status = "queued"
                    fp.bytes_done = 0
                    fp.message = "queued for download"
            pending = sum(1 for fp in self.files if not fp.is_ready)
            self.status_detail = f"Starting download of {pending} missing model(s) -> cipher-crest SHA-256…"

    def pause(self) -> bool:
        """Pause an active download while keeping the `.part` file on disk for HTTP Range resume."""
        with self._lock:
            if self.stage not in ("queued", "downloading"):
                return False
            self._unpaused.clear()
            self.stage = "paused"
            self.speed_bps = 0.0
            if 0 <= self.active_index < len(self.files):
                self.files[self.active_index].status = "paused"
                self.files[self.active_index].message = "paused (press R/P to resume)"
            self.status_detail = "⏸ Download paused · [R/P] Resume · [C/Esc] Cancel"
            return True

    def resume(self) -> bool:
        """Resume a paused download seamlessly from the existing byte offset."""
        with self._lock:
            if self.stage != "paused":
                return False
            self.stage = "downloading"
            if 0 <= self.active_index < len(self.files):
                self.files[self.active_index].status = "downloading"
                self.files[self.active_index].message = "resuming…"
            self.status_detail = "Resuming download…"
            self._unpaused.set()
            return True

    def toggle_pause(self) -> str:
        """Toggle between downloading and paused; returns `'paused'`, `'resumed'`, or `'noop'`."""
        with self._lock:
            if self.stage == "paused":
                self.stage = "downloading"
                if 0 <= self.active_index < len(self.files):
                    self.files[self.active_index].status = "downloading"
                    self.files[self.active_index].message = "resuming…"
                self.status_detail = "Resuming download…"
                self._unpaused.set()
                return "resumed"
            if self.stage in ("queued", "downloading"):
                self._unpaused.clear()
                self.stage = "paused"
                self.speed_bps = 0.0
                if 0 <= self.active_index < len(self.files):
                    self.files[self.active_index].status = "paused"
                    self.files[self.active_index].message = "paused (press R/P to resume)"
                self.status_detail = "⏸ Download paused · [R/P] Resume · [C/Esc] Cancel"
                return "paused"
            return "noop"

    def cancel(self) -> bool:
        """Cancel the download immediately, waking any paused worker so `.part` is cleaned."""
        with self._lock:
            if self.stage in ("completed", "cancelled"):
                return False
            self._cancelled.set()
            self._unpaused.set()
            self.speed_bps = 0.0
            self.stage = "cancelled"
            self.finished_at = time.monotonic()
            for fp in self.files:
                if fp.status in ("queued", "downloading", "paused", "verifying"):
                    fp.status = "cancelled"
                    fp.message = "cancelled by user"
            self.status_detail = "✕ Download cancelled · partial staging cleaned"
            return True

    def wait_if_paused(self, poll_s: float = 0.05) -> bool:
        """Block cleanly while paused. Returns `False` if cancelled, `True` when active."""
        while not self._unpaused.is_set():
            if self._cancelled.is_set():
                return False
            self._unpaused.wait(timeout=poll_s)
        return not self._cancelled.is_set()

    # -- worker progress updates ---------------------------------------------
    def update_file(
        self,
        index: int,
        *,
        stage: str | None = None,
        status: str | None = None,
        bytes_done: int | None = None,
        bytes_total: int | None = None,
        speed_bps: float | None = None,
        message: str | None = None,
        sha256_prefix: str | None = None,
        detail: str | None = None,
        verify_done: int | None = None,
        verify_total: int | None = None,
    ) -> None:
        with self._lock:
            if self._cancelled.is_set():
                return
            self.active_index = index
            if stage is not None and not (self.stage == "paused" and stage == "downloading"):
                self.stage = stage
            if 0 <= index < len(self.files):
                fp = self.files[index]
                if status is not None and not (self.stage == "paused" and status == "downloading"):
                    fp.status = status
                if bytes_done is not None:
                    fp.bytes_done = max(0, int(bytes_done))
                if bytes_total is not None and bytes_total >= 0:
                    fp.bytes_total = int(bytes_total)
                if message is not None:
                    fp.message = str(message)
                if sha256_prefix is not None:
                    fp.sha256_prefix = str(sha256_prefix)
            if speed_bps is not None:
                self.speed_bps = max(0.0, float(speed_bps))
            if verify_done is not None:
                self.verify_bytes_done = max(0, int(verify_done))
            if verify_total is not None:
                self.verify_bytes_total = max(0, int(verify_total))
            if detail is not None and self.stage != "paused":
                self.status_detail = str(detail)

    def finish(
        self,
        stage: str,
        summary: str,
        *,
        result_plan: ModelPipelinePlan | None = None,
    ) -> None:
        with self._lock:
            if self._cancelled.is_set() and stage != "cancelled":
                stage = "cancelled"
            self.stage = stage
            self.speed_bps = 0.0
            self.finished_at = time.monotonic()
            self.status_detail = str(summary or "")
            if result_plan is not None:
                self.result_plan = result_plan
                self.plan = result_plan

    # -- read snapshots for 20 FPS TUI rendering -----------------------------
    def snapshot(self) -> dict[str, Any]:
        """Return a thread-safe snapshot for rendering progress bars, speed, ETA, and file manifest."""
        with self._lock:
            files_copy = [replace(fp) for fp in self.files]
            stage = self.stage
            active_idx = self.active_index
            speed_bps = self.speed_bps
            detail = self.status_detail
            v_done = self.verify_bytes_done
            v_tot = self.verify_bytes_total

        dl_files = [f for f in files_copy if f.status not in ("linked", "newly_linked")]
        done_files = sum(1 for f in dl_files if f.status == "downloaded_verified")
        total_dl_files = len(dl_files)
        ready_total = sum(1 for f in files_copy if f.is_ready)
        missing_total = len(files_copy) - ready_total

        # Overall batch percent across files that actually need downloading
        known_tot = sum(f.bytes_total for f in dl_files if f.bytes_total > 0)
        known_done = sum(min(f.bytes_done, f.bytes_total) if f.bytes_total > 0 else f.bytes_done for f in dl_files)
        if stage == "completed":
            overall_pct = 100.0
        elif known_tot > 0:
            overall_pct = max(0.0, min(100.0, (known_done / known_tot) * 100.0))
        elif total_dl_files > 0:
            overall_pct = max(0.0, min(100.0, sum(f.percent for f in dl_files) / total_dl_files))
        else:
            overall_pct = 100.0

        active_file = files_copy[active_idx] if 0 <= active_idx < len(files_copy) else None
        if stage == "verifying" and v_tot > 0:
            file_pct = max(0.0, min(100.0, (v_done / v_tot) * 100.0))
        elif active_file is not None:
            file_pct = active_file.percent
        else:
            file_pct = overall_pct

        remaining_bytes = max(0, known_tot - known_done) if known_tot > 0 else 0
        eta_s = (remaining_bytes / speed_bps) if (speed_bps > 1024.0 and remaining_bytes > 0 and stage == "downloading") else None

        return {
            "stage": stage,
            "files": files_copy,
            "active_index": active_idx,
            "active_file": active_file,
            "done_dl_files": done_files,
            "total_dl_files": total_dl_files,
            "ready_total": ready_total,
            "missing_total": missing_total,
            "bytes_done": known_done,
            "bytes_total": known_tot,
            "overall_percent": overall_pct,
            "file_percent": file_pct,
            "speed_mb_s": speed_bps / (1024.0 * 1024.0),
            "eta_seconds": eta_s,
            "detail": detail,
            "verify_done": v_done,
            "verify_total": v_tot,
        }


@dataclass(frozen=True)
class GeneratedOutput:
    """One generated image / media artifact produced by a ComfyUI ROM Genie Cheat Code."""

    file_path: str
    cheat_code: str = ""
    cheat_name: str = ""
    prompt: str = ""
    negative_prompt: str = ""
    seed: int = -1
    width: int = 0
    height: int = 0
    steps: int = 0
    cfg: float = 0.0
    elapsed_s: float = 0.0
    model_name: str = ""
    created_at: str = ""

    @property
    def filename(self) -> str:
        return Path(self.file_path).name if self.file_path else ""


class OutputViewerState:
    """Thread-safe interactive TUI Output Viewer & Gallery shared across `TTS` and `ROM GENIE` tabs."""

    def __init__(self, max_items: int = 32) -> None:
        self._lock = threading.Lock()
        self._max_items = max(4, int(max_items))
        self.outputs: list[GeneratedOutput] = []
        self.index: int = 0
        self.visible: bool = False
        self.render_mode: str = "truecolor"  # "truecolor" (24-bit half-block) | "braille" (3-pt triad)
        self.notice: str = ""

    def show_output(self, item: GeneratedOutput, *, open_viewer: bool = True) -> None:
        """Push a newly generated output to the front of the gallery and optionally pop up the viewer."""
        with self._lock:
            norm = str(item.file_path or "").strip()
            self.outputs = [o for o in self.outputs if o.file_path != norm]
            self.outputs.insert(0, item)
            if len(self.outputs) > self._max_items:
                self.outputs = self.outputs[: self._max_items]
            self.index = 0
            if open_viewer:
                self.visible = True
            self.notice = f"★ Generated {item.filename}" if item.filename else ""

    def current(self) -> GeneratedOutput | None:
        with self._lock:
            if not self.outputs:
                return None
            self.index = max(0, min(self.index, len(self.outputs) - 1))
            return self.outputs[self.index]

    def count(self) -> int:
        with self._lock:
            return len(self.outputs)

    def step(self, delta: int) -> GeneratedOutput | None:
        with self._lock:
            if not self.outputs:
                return None
            self.index = (self.index + delta) % len(self.outputs)
            return self.outputs[self.index]

    def toggle_mode(self) -> str:
        with self._lock:
            self.render_mode = "braille" if self.render_mode == "truecolor" else "truecolor"
            self.notice = f"Viewer mode: {self.render_mode.upper()}"
            return self.render_mode

    def open(self) -> bool:
        with self._lock:
            if not self.outputs:
                return False
            self.visible = True
            return True

    def close(self) -> None:
        with self._lock:
            self.visible = False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            cur = self.outputs[self.index] if (0 <= self.index < len(self.outputs)) else None
            return {
                "visible": self.visible,
                "current": cur,
                "index": self.index,
                "count": len(self.outputs),
                "render_mode": self.render_mode,
                "notice": self.notice,
            }


@dataclass(frozen=True)
class CheatAgentInterface:
    """How AI agents, Sparks, or local host services talk to the running application (API / MCP / CLI)."""

    protocol: str = ""
    scope: str = "local-lan"  # "local-lan" | "stdio-mcp" | "remote"
    api_base: str = ""
    endpoints: tuple[str, ...] = ()
    mcp_command: str = ""
    mcp_url: str = ""
    auth_mode: str = "none-local"
    callers: str = "host-pc,spark-a,spark-b"
    docs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "protocol", str(self.protocol or "").strip())
        object.__setattr__(self, "scope", str(self.scope or "local-lan").strip())
        object.__setattr__(self, "api_base", str(self.api_base or "").strip())
        object.__setattr__(self, "endpoints", tuple(str(e).strip() for e in self.endpoints if str(e).strip()))
        object.__setattr__(self, "mcp_command", str(self.mcp_command or "").strip())
        object.__setattr__(self, "mcp_url", str(self.mcp_url or "").strip())
        object.__setattr__(self, "auth_mode", str(self.auth_mode or "none-local").strip())
        object.__setattr__(self, "callers", str(self.callers or "").strip())
        object.__setattr__(self, "docs", tuple(str(d).strip() for d in self.docs if str(d).strip()))

    @property
    def is_configured(self) -> bool:
        return bool(self.protocol or self.api_base or self.mcp_command or self.mcp_url)

    def summary_tag(self) -> str:
        parts: list[str] = []
        if self.api_base:
            parts.append(f"API {self.api_base}")
        if self.mcp_command:
            parts.append("MCP")
        return " · ".join(parts) or self.protocol or "local"


def comfyui_local_agent_interface(placement: CheatComputePlacement | None = None) -> CheatAgentInterface:
    """Local/LAN ComfyUI HTTP + WebSocket + local MCP contract tailored to the Cheat Code's placement."""
    mode = placement.mode if placement is not None else "local-5060ti"
    if mode == "spark-a":
        api_base = "http://192.168.1.149:8190"
    elif mode == "spark-b":
        api_base = "http://192.168.1.119:8190"
    elif mode in ("sparks-tp", "sparks-split"):
        api_base = "http://192.168.1.149:8190"
    else:
        api_base = "http://127.0.0.1:8189"
    return CheatAgentInterface(
        protocol="comfyui-http+mcp",
        scope="local-lan",
        api_base=api_base,
        endpoints=(
            "POST /prompt",
            "GET /history/{prompt_id}",
            "GET /view",
            "GET /object_info",
            "GET /system_stats",
            "POST /free",
            "WS /ws",
        ),
        mcp_command="comfy mcp",
        auth_mode="none-local",
        callers="host-pc,spark-a,spark-b,local-agents",
        docs=(
            "https://docs.comfy.org/agent-tools",
            "https://docs.comfy.org/development/comfy-router/quickstart",
        ),
    )


def forma_local_agent_interface() -> CheatAgentInterface:
    """Native Forma MCP + headless HTTP worker contract (callable by host & Spark agents)."""
    return CheatAgentInterface(
        protocol="forma-mcp+http",
        scope="local-lan",
        api_base="http://127.0.0.1:8080",
        endpoints=("POST /v1/eval", "POST /v1/process", "GET /health"),
        mcp_command=r"F:\REPOS\forma\target\release\forma-mcp.exe",
        auth_mode="none-local",
        callers="host-pc,spark-a,spark-b,local-agents",
        docs=(r"F:\REPOS\forma\SKILL.md", r"F:\REPOS\forma\AGENTS.md"),
    )


def samurai_bridge_agent_interface() -> CheatAgentInterface:
    """OpenAI-compatible `tanukura-tensor` bridge contract."""
    return CheatAgentInterface(
        protocol="openai-http",
        scope="local-lan",
        api_base="http://127.0.0.1:8766/v1",
        endpoints=("POST /v1/chat/completions", "GET /v1/models", "POST /repo", "GET /status"),
        auth_mode="none-local",
        callers="host-pc,code-puppy,local-agents",
    )


def sparks_tp2_agent_interface() -> CheatAgentInterface:
    """Direct OpenAI-compatible TensorFold TP2 endpoint on the dual-GB10 Sparks (`hot-stuff-aa24` + `stud-muffin-c82a`)."""
    return CheatAgentInterface(
        protocol="openai-http",
        scope="local-lan",
        api_base="http://192.168.1.149:8888/v1",
        endpoints=("POST /v1/chat/completions", "GET /v1/models", "GET /health", "GET /metrics"),
        auth_mode="none-local",
        callers="host-pc,code-puppy,spark-a,spark-b,local-agents",
    )


def llm_agent_interface_for_placement(placement: CheatComputePlacement | None = None) -> CheatAgentInterface:
    """OpenAI-compatible endpoint contract tailored to an LLM Cheat Code's VRAM placement."""
    mode = placement.mode if placement is not None else "local-5060ti"
    if mode == "hybrid-5060ti-sparks":
        return samurai_bridge_agent_interface()
    if mode == "sparks-tp":
        return sparks_tp2_agent_interface()
    if mode == "spark-b":
        api_base = LLM_HOST_ENDPOINTS["spark-b"]
    elif mode in ("spark-a", "sparks-split"):
        api_base = LLM_HOST_ENDPOINTS["spark-a"]
    else:
        api_base = LLM_HOST_ENDPOINTS["spire-gpu"]
    return CheatAgentInterface(
        protocol="openai-http",
        scope="local-lan",
        api_base=api_base,
        endpoints=("POST /v1/chat/completions", "GET /v1/models"),
        auth_mode="none-local",
        callers="host-pc,code-puppy,local-agents",
    )


@dataclass(frozen=True)
class CheatCode:
    """One ROM Genie template ("Cheat Code") bound to a Cartridge."""

    code: str
    name: str
    group: str = "General"
    template_id: str = ""
    description: str = ""
    template_url: str = ""
    models: tuple[CheatModelDep, ...] = ()
    custom_nodes: tuple[str, ...] = ()
    node_types: tuple[str, ...] = ()
    node_count: int = 0
    link_count: int = 0
    min_app_version: str = ""
    size_gb: float = 0.0
    settings: tuple[tuple[str, str], ...] = ()
    agent_interface: CheatAgentInterface = field(default_factory=CheatAgentInterface)
    placement: CheatComputePlacement = field(default_factory=CheatComputePlacement)
    favorite: bool = False

    def __post_init__(self) -> None:
        norm = normalize_cheat_hex_code(self.code)
        if not norm:
            norm = generate_cheat_hex_code(self.group or "cart", self.template_id or self.name or "cheat")
        object.__setattr__(self, "code", norm)
        object.__setattr__(self, "name", str(self.name or "Unnamed Cheat").strip())
        object.__setattr__(self, "group", str(self.group or "General").strip())
        object.__setattr__(self, "template_id", str(self.template_id or "").strip())
        object.__setattr__(self, "description", str(self.description or "").strip())
        object.__setattr__(self, "template_url", str(self.template_url or "").strip())
        object.__setattr__(self, "models", tuple(self.models))
        object.__setattr__(self, "custom_nodes", tuple(str(n).strip() for n in self.custom_nodes if str(n).strip()))
        object.__setattr__(self, "node_types", tuple(str(n).strip() for n in self.node_types if str(n).strip()))
        object.__setattr__(self, "node_count", max(0, int(self.node_count or 0)))
        object.__setattr__(self, "link_count", max(0, int(self.link_count or 0)))
        object.__setattr__(self, "min_app_version", str(self.min_app_version or "").strip())
        est_sz = float(self.size_gb or 0.0)
        if est_sz <= 0.0 and self.models:
            est_sz = round(sum(m.size_gb for m in self.models), 2)
        object.__setattr__(self, "size_gb", max(0.0, est_sz))
        if isinstance(self.settings, Mapping):
            pairs = tuple((str(k), str(v)) for k, v in self.settings.items())
        else:
            pairs = tuple((str(k), str(v)) for k, v in self.settings)
        object.__setattr__(self, "settings", pairs)
        object.__setattr__(self, "favorite", bool(self.favorite))

    def settings_dict(self) -> dict[str, str]:
        return dict(self.settings)

    def setting(self, key: str, default: str = "") -> str:
        """Return the string value for `key` in `self.settings`, or `default` when absent."""
        want = str(key or "").strip()
        for k, v in self.settings:
            if k == want:
                return v
        return default

    def with_setting(self, key: str, value: str | None) -> CheatCode:
        """Return a new `CheatCode` with `key` updated (or removed when `value` is `None` or empty)."""
        return self.with_settings({key: value})

    def with_settings(self, updates: Mapping[str, str | None]) -> CheatCode:
        """Return a new `CheatCode` with multiple settings updated/removed in deterministic order."""
        cur = dict(self.settings)
        for raw_k, raw_v in updates.items():
            k = str(raw_k or "").strip()
            if not k:
                continue
            if raw_v is None or str(raw_v).strip() == "":
                cur.pop(k, None)
            else:
                cur[k] = str(raw_v).strip()
        return replace(self, settings=tuple(cur.items()))

    def llm_params_summary(self) -> str:
        """Concise one-line summary of active LLM inference settings on this Cheat Code."""
        s = self.settings_dict()
        parts: list[str] = []
        raw_think = s.get("enable_thinking")
        if raw_think is not None:
            on = raw_think.strip().lower() in ("1", "true", "yes", "on")
            parts.append(f"think:{'ON' if on else 'OFF'}")
        effort = s.get("reasoning_effort", "").strip().lower()
        if effort and effort != "auto":
            parts.append(f"effort:{effort}")
        ctx = s.get("context_length", "").strip()
        if ctx.isdigit():
            ctx_i = int(ctx)
            parts.append(f"ctx:{ctx_i // 1024}k" if ctx_i >= 1024 else f"ctx:{ctx_i}")
        max_tok = s.get("max_tokens", "").strip()
        if max_tok and max_tok != "auto":
            parts.append(f"max:{max_tok}")
        temp = s.get("temperature", "").strip()
        if temp and temp != "auto":
            parts.append(f"temp:{temp}")
        top_p = s.get("top_p", "").strip()
        if top_p and top_p != "auto":
            parts.append(f"top_p:{top_p}")
        batch = s.get("eval_batch_size", "").strip()
        if batch and batch != "auto":
            parts.append(f"batch:{batch}")
        par = s.get("concurrency", "").strip()
        if par:
            parts.append(f"par:{par}")
        return " · ".join(parts)

    @property
    def required_model_paths(self) -> tuple[str, ...]:
        return tuple(m.rel_path for m in self.models if m.rel_path)

    @property
    def primary_model_name(self) -> str:
        """Short filename of the primary model dependency, or empty string when none."""
        override = self.setting("primary_model")
        if override:
            return override
        if not self.models:
            return ""
        raw = self.models[0].name.strip()
        if not raw:
            return ""
        return Path(raw).name

    @property
    def primary_model_alias(self) -> str:
        """Concise human-readable AKA for the primary model dependency."""
        return model_display_alias(self.primary_model_name)

    def with_placement(self, placement: CheatComputePlacement) -> CheatCode:
        iface = self.agent_interface
        if iface.protocol == "comfyui-http+mcp":
            iface = comfyui_local_agent_interface(placement)
        elif iface.protocol == "openai-http":
            iface = llm_agent_interface_for_placement(placement)
        return replace(self, placement=placement, agent_interface=iface)

    def with_favorite(self, favorite: bool) -> CheatCode:
        return replace(self, favorite=bool(favorite))


def parse_comfyui_workflow_json(
    raw_json: str | Mapping[str, Any],
    *,
    cart_id: str = "easel-comfyui",
    name: str = "",
    group: str = "Image",
    template_id: str = "",
    template_url: str = "",
    existing_codes: Sequence[str] = (),
    placement_mode: str = "local-5060ti",
) -> CheatCode:
    """Parse an official ComfyUI workflow template JSON into a structured `CheatCode`."""
    data: Any = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    if not isinstance(data, Mapping):
        raise ValueError("ComfyUI workflow JSON must decode to an object")

    all_nodes: list[Mapping[str, Any]] = []
    top_nodes = data.get("nodes")
    if isinstance(top_nodes, list):
        all_nodes.extend(n for n in top_nodes if isinstance(n, Mapping))

    defs = data.get("definitions")
    if isinstance(defs, Mapping):
        subgraphs = defs.get("subgraphs")
        if isinstance(subgraphs, list):
            for sg in subgraphs:
                if isinstance(sg, Mapping) and isinstance(sg.get("nodes"), list):
                    all_nodes.extend(n for n in sg["nodes"] if isinstance(n, Mapping))

    links = data.get("links")
    link_count = len(links) if isinstance(links, list) else int(data.get("last_link_id") or 0)
    if isinstance(defs, Mapping) and isinstance(defs.get("subgraphs"), list):
        for sg in defs["subgraphs"]:
            if isinstance(sg, Mapping) and isinstance(sg.get("links"), list):
                link_count += len(sg["links"])

    seen_models: dict[str, CheatModelDep] = {}
    custom_nodes: list[str] = []
    node_types: list[str] = []

    for node in all_nodes:
        ntype = str(node.get("type") or "").strip()
        if ntype and ntype not in node_types and len(ntype) < 48:
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", ntype):
                node_types.append(ntype)

        props = node.get("properties")
        if isinstance(props, Mapping):
            cnr = str(props.get("cnr_id") or "").strip()
            if cnr and cnr.lower() != "comfy-core" and cnr not in custom_nodes:
                custom_nodes.append(cnr)

            raw_models = props.get("models")
            if isinstance(raw_models, list):
                for item in raw_models:
                    if not isinstance(item, Mapping):
                        continue
                    m_name = str(item.get("name") or "").strip()
                    m_dir = str(item.get("directory") or "diffusion_models").strip()
                    m_url = str(item.get("url") or "").strip()
                    if m_name:
                        dep = CheatModelDep(name=m_name, directory=m_dir, url=m_url)
                        seen_models.setdefault(dep.rel_path, dep)

        if ntype == "MarkdownNote" and isinstance(node.get("widgets_values"), list):
            for val in node["widgets_values"]:
                if not isinstance(val, str):
                    continue
                for m_name, m_url in _MD_MODEL_LINK_RE.findall(val):
                    guess_dir = "diffusion_models"
                    for candidate_dir in (
                        "text_encoders",
                        "vae",
                        "loras",
                        "clip_vision",
                        "checkpoints",
                        "controlnet",
                        "upscale_models",
                        "audio_encoders",
                        "diffusion_models",
                    ):
                        if f"/{candidate_dir}/" in m_url:
                            guess_dir = candidate_dir
                            break
                    dep = CheatModelDep(name=m_name.strip(), directory=guess_dir, url=m_url.strip())
                    seen_models.setdefault(dep.rel_path, dep)

    slug = template_id or str(data.get("id") or name or "comfy-template")
    title = name or slug.replace("_", " ").title()
    code = generate_cheat_hex_code(cart_id, slug, existing_codes=existing_codes)
    plc = placement_preset(placement_mode)

    return CheatCode(
        code=code,
        name=title,
        group=group,
        template_id=slug,
        description=f"ComfyUI workflow: {len(all_nodes)} nodes, {link_count} links, {len(seen_models)} models.",
        template_url=template_url,
        models=tuple(seen_models.values()),
        custom_nodes=tuple(custom_nodes),
        node_types=tuple(node_types[:16]),
        node_count=len(all_nodes),
        link_count=link_count,
        placement=plc,
        agent_interface=comfyui_local_agent_interface(plc),
    )


@functools.lru_cache(maxsize=1)
def builtin_comfyui_cheat_codes() -> tuple[CheatCode, ...]:
    """Load the full bundled 277-template open-source `Comfy-Org/workflow_templates` catalog."""
    catalog_path = Path(__file__).resolve().parent / "data" / "comfyui_templates_catalog.json"
    if catalog_path.is_file():
        try:
            raw = json.loads(catalog_path.read_text(encoding="utf-8"))
            templates = raw.get("templates") if isinstance(raw, dict) else None
            if isinstance(templates, list) and templates:
                out: list[CheatCode] = []
                for item in templates:
                    if not isinstance(item, dict):
                        continue
                    plc = placement_preset(str(item.get("placement") or "local-5060ti"))
                    models = tuple(
                        CheatModelDep(
                            name=str(m.get("name") or ""),
                            directory=str(m.get("directory") or "diffusion_models"),
                            url=str(m.get("url") or ""),
                            size_gb=float(m.get("size_gb") or 0.0),
                        )
                        for m in (item.get("models") or [])
                        if isinstance(m, dict) and m.get("name")
                    )
                    out.append(
                        CheatCode(
                            code=str(item.get("code") or ""),
                            name=str(item.get("name") or item.get("template_id") or "Template"),
                            group=str(item.get("group") or "Image"),
                            template_id=str(item.get("template_id") or ""),
                            description=str(item.get("description") or ""),
                            template_url=str(item.get("template_url") or ""),
                            models=models,
                            min_app_version=str(item.get("min_app_version") or ""),
                            size_gb=float(item.get("size_gb") or 0.0),
                            placement=plc,
                            agent_interface=comfyui_local_agent_interface(plc),
                        )
                    )
                if out:
                    return tuple(out)
        except (OSError, ValueError):
            pass

    # Minimal fallback if data file is unavailable
    plc = placement_preset("local-5060ti")
    return (
        CheatCode(
            code="1991-001E",
            name="Anima: Anime Text to Image",
            group="Image",
            template_id="image_anima_base_v1",
            description="Anima base v1.0 anime T2I + Turbo LoRA.",
            template_url="https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/image_anima_base_v1.json",
            models=(
                CheatModelDep("anima-base-v1.0.safetensors", "diffusion_models", size_gb=3.89),
                CheatModelDep("qwen_3_06b_base.safetensors", "text_encoders", size_gb=1.11),
                CheatModelDep("qwen_image_vae.safetensors", "vae", size_gb=0.24),
                CheatModelDep("anima-turbo-lora-v0.2.safetensors", "loras", size_gb=0.14),
            ),
            placement=plc,
            agent_interface=comfyui_local_agent_interface(plc),
        ),
    )


def builtin_forma_cheat_codes() -> tuple[CheatCode, ...]:
    """Built-in ROM Genie CAD preset Cheat Codes for `FORMA-FORGE` (with MCP + local HTTP API contract)."""
    iface = forma_local_agent_interface()
    plc = placement_preset("hybrid-5060ti-sparks")
    return (
        CheatCode(
            code="C0DE-1991",
            name="Precision MM CAD + Strict Lint",
            group="Mechanical",
            template_id="forma_mm_strict_cad",
            description="Metric mm engineering parts with --strict manifold check, quad PNG & SVG blueprint.",
            settings=(("unit", "mm"), ("strict", "true"), ("critique", "true"), ("view", "quad")),
            placement=plc,
            agent_interface=iface,
        ),
        CheatCode(
            code="6502-001E",
            name="Bambu P1S PLA Print-Ready",
            group="3D Print",
            template_id="forma_bambu_p1s_pla",
            description="Auto-runs forma-print DFM check (overhangs, walls, bed adhesion) + .3mf export.",
            settings=(("unit", "mm"), ("printer", "bambu_p1s"), ("material", "PLA"), ("export", "3mf")),
            placement=plc,
            agent_interface=iface,
        ),
        CheatCode(
            code="1337-CAFE",
            name="Involute Gear & Assembly Kit",
            group="Mechanical",
            template_id="forma_gear_assembly",
            description="Multi-part parametric gear train with clearance() & pairwise contact-graph lint.",
            settings=(("unit", "mm"), ("scene", "true"), ("lint", "true"), ("view", "iso")),
            placement=plc,
            agent_interface=iface,
        ),
        CheatCode(
            code="7FFF-BEEF",
            name="Blender & GLB PBR Studio",
            group="Export",
            template_id="forma_glb_pbr_studio",
            description="Exports Y-up glTF 2.0 .glb + Blender bridge .blend with triplanar UVs.",
            settings=(("unit", "m"), ("export", "glb,blend"), ("view", "quad")),
            placement=plc,
            agent_interface=iface,
        ),
    )


def builtin_samurai_cheat_codes() -> tuple[CheatCode, ...]:
    """Built-in ROM Genie coding profiles for `SAMURAI-KATANA`."""
    iface = samurai_bridge_agent_interface()
    plc = placement_preset("hybrid-5060ti-sparks")
    return (
        CheatCode(
            code="1985-C0DE",
            name="Strict ContextPack Hybrid",
            group="Coding",
            template_id="samurai_contextpack_strict",
            description="Default 3T split: Spark TP2 compiles ContextPacks, 5060 Ti executes hydrated slices.",
            settings=(
                ("primary_model", "DeepSeek-V4.1-Flash-1017"),
                ("primary_host", "spark-tp2"),
                ("secondary_model", "prism-ml/bonsai-27b"),
                ("secondary_host", "spire-gpu"),
                ("enable_thinking", "false"),
                ("reasoning_effort", "none"),
                ("context_length", "16384"),
                ("max_tokens", "4096"),
                ("temperature", "0.2"),
                ("top_p", "0.95"),
                ("eval_batch_size", "1024"),
                ("concurrency", "1"),
                ("structured_output", "true"),
                ("threshold_tokens", "17000"),
                ("cross_file_min_files", "3"),
            ),
            placement=plc,
            agent_interface=iface,
        ),
        CheatCode(
            code="001E-1337",
            name="Aggressive Spark Planner",
            group="Coding",
            template_id="samurai_spark_heavy",
            description="Routes multi-file & medium prompts (>8k tok) early to Spark TP2 compiler.",
            settings=(
                ("primary_model", "DeepSeek-V4.1-Flash-1017"),
                ("primary_host", "spark-tp2"),
                ("secondary_model", "prism-ml/bonsai-27b"),
                ("secondary_host", "spire-gpu"),
                ("enable_thinking", "false"),
                ("reasoning_effort", "low"),
                ("context_length", "16384"),
                ("max_tokens", "4096"),
                ("temperature", "0.2"),
                ("top_p", "0.95"),
                ("eval_batch_size", "1024"),
                ("concurrency", "1"),
                ("structured_output", "true"),
                ("threshold_tokens", "8000"),
                ("cross_file_min_files", "2"),
            ),
            placement=plc,
            agent_interface=iface,
        ),
    )


def builtin_dsf_v41_gb10_cheat_codes() -> tuple[CheatCode, ...]:
    """Built-in ROM Genie profiles for `DSF-V4.1-1017 x2 (GB10)` direct TensorFold TP2 on both Sparks."""
    iface = sparks_tp2_agent_interface()
    plc = placement_preset("sparks-tp")
    model_dep = (
        CheatModelDep(
            "DeepSeek-V4.1-Flash-1017",
            "tensorfold",
            size_gb=197.0,
        ),
    )
    return (
        CheatCode(
            code="1017-F457",
            name="Direct TP2 Fast Coding (No-Think)",
            group="Coding",
            template_id="dsf_v41_tp2_fast_coding",
            description="Direct dual-GB10 TensorFold TP2 (128k ctx) with thinking disabled for fast tool-calling.",
            models=model_dep,
            settings=(
                ("primary_model", "DeepSeek-V4.1-Flash-1017"),
                ("primary_host", "spark-tp2"),
                ("tp_size", "2"),
                ("enable_thinking", "false"),
                ("reasoning_effort", "none"),
                ("context_length", "131072"),
                ("max_tokens", "8192"),
                ("temperature", "0.2"),
                ("top_p", "0.95"),
                ("eval_batch_size", "2048"),
                ("concurrency", "4"),
                ("structured_output", "false"),
            ),
            placement=plc,
            agent_interface=iface,
        ),
        CheatCode(
            code="1017-D33P",
            name="Direct TP2 Deep Reasoning",
            group="Reasoning",
            template_id="dsf_v41_tp2_deep_reasoning",
            description="Direct dual-GB10 TensorFold TP2 (128k ctx) with DeepSeek reasoning tokens enabled.",
            models=model_dep,
            settings=(
                ("primary_model", "DeepSeek-V4.1-Flash-1017"),
                ("primary_host", "spark-tp2"),
                ("tp_size", "2"),
                ("enable_thinking", "true"),
                ("reasoning_effort", "high"),
                ("context_length", "131072"),
                ("max_tokens", "16384"),
                ("temperature", "0.6"),
                ("top_p", "0.95"),
                ("eval_batch_size", "2048"),
                ("concurrency", "2"),
                ("structured_output", "false"),
            ),
            placement=plc,
            agent_interface=iface,
        ),
    )


def unsloth_local_agent_interface() -> CheatAgentInterface:
    """Default local/hybrid agent interface for Unsloth training & Canon Manifest studio."""
    return CheatAgentInterface(
        protocol="unsloth-cli+mcp",
        scope="local-lan",
        api_base="http://127.0.0.1:8760",
        endpoints=(
            "unsloth_prepare",
            "unsloth_canon_validate",
            "unsloth_synth_dataset",
            "unsloth_train",
            "unsloth_eval",
        ),
        mcp_command="tanukura-bento unsloth-studio",
        auth_mode="none-local",
        callers="host-pc,local-agents,teacher-openai-http",
    )


UNSLOTH_METHOD_PRESETS: tuple[str, ...] = ("sft_qlora", "sft_lora_bf16", "grpo", "dpo")
UNSLOTH_QUANT_PRESETS: tuple[str, ...] = ("4bit-nf4", "bf16", "fp8")
UNSLOTH_LORA_RANK_PRESETS: tuple[str, ...] = ("8", "16", "32", "64")
UNSLOTH_SEQ_LEN_PRESETS: tuple[str, ...] = ("1024", "2048", "4096", "8192", "16384")
UNSLOTH_LR_PRESETS: tuple[str, ...] = ("2e-4", "1e-4", "5e-5", "2e-5", "5e-6")
UNSLOTH_EPOCH_PRESETS: tuple[str, ...] = ("1", "2", "3", "5")
UNSLOTH_EXPORT_PRESETS: tuple[str, ...] = ("gguf_lora", "lora_safetensors", "merged_gguf_q4_k_m", "merged_16bit")
UNSLOTH_BASE_MODEL_PRESETS: tuple[str, ...] = (
    "Qwen3-4B-Instruct-2507",
    "unsloth/Phi-4-mini-instruct",
    "unsloth/Llama-3.2-3B-Instruct",
    "unsloth/Llama-3.2-1B-Instruct",
    "unsloth/Qwen3-1.7B",
    "unsloth/Qwen3-0.6B",
    "Qwen2.5-Coder-7B-Instruct",
    "unsloth/gemma-3-4b-it",
)


def builtin_unsloth_cheat_codes() -> tuple[CheatCode, ...]:
    """Built-in standalone ROM Genie training recipe presets for `UNSLOTH-FORGE`.

    Designed for general-purpose domain-grounded & multi-LoRA model fine-tuning (shared base model
    in VRAM + hot-swappable task adapters), completely independent of any specific project.
    """
    iface = unsloth_local_agent_interface()
    plc_hybrid = placement_preset("hybrid-5060ti-sparks")
    plc_local = placement_preset("local-5060ti")

    def _recipe(
        *,
        code: str,
        name: str,
        group: str,
        template_id: str,
        description: str,
        base_model: str,
        hf_repo: str,
        size_gb: float,
        canon_role: str,
        method: str = "sft_qlora",
        quant: str = "4bit-nf4",
        lora_r: str = "32",
        max_seq_len: str = "2048",
        train_on_responses_only: str = "true",
        think_tags: str = "true",
        learning_rate: str = "2e-4",
        epochs: str = "2",
        export_format: str = "gguf_lora",
        gbnf_schema: str = "",
        plc: CheatComputePlacement = plc_hybrid,
    ) -> CheatCode:
        return CheatCode(
            code=code,
            name=name,
            group=group,
            template_id=template_id,
            description=description,
            models=(
                CheatModelDep(
                    base_model,
                    "llm/safetensors",
                    url=f"https://huggingface.co/{hf_repo}",
                    size_gb=size_gb,
                ),
            ),
            size_gb=size_gb,
            settings=(
                ("base_model", base_model),
                ("hf_repo", hf_repo),
                ("method", method),
                ("quant", quant),
                ("lora_r", lora_r),
                ("lora_alpha", lora_r),
                ("max_seq_len", max_seq_len),
                ("train_on_responses_only", train_on_responses_only),
                ("think_tags", think_tags),
                ("learning_rate", learning_rate),
                ("epochs", epochs),
                ("batch_size", "2"),
                ("grad_accum", "4"),
                ("export_format", export_format),
                ("canon_role", canon_role),
                ("gbnf_schema", gbnf_schema),
                ("teacher_model", "DeepSeek-V4.1-Flash-1017"),
                ("teacher_endpoint", "http://192.168.1.149:8888/v1"),
                ("synth_rows", "500"),
            ),
            placement=plc,
            agent_interface=iface,
        )

    return (
        _recipe(
            code="1991-A100",
            name="Multi-Persona Character Actor (SFT QLoRA)",
            group="Dialogue",
            template_id="unsloth_multi_persona_actor",
            description="Single base model obeying structured character sheets, voice quirks & negative knowledge boundaries.",
            base_model="Qwen3-4B-Instruct-2507",
            hf_repo="Qwen/Qwen3-4B-Instruct-2507",
            size_gb=7.6,
            canon_role="persona_actor",
            lora_r="32",
            max_seq_len="2048",
            think_tags="true",
            export_format="gguf_lora",
        ),
        _recipe(
            code="6502-C010",
            name="Specialist / Companion Hot-Swap LoRA",
            group="Dialogue",
            template_id="unsloth_companion_lora",
            description="Compact 15–30 MB hot-swappable LoRA adapter for a recurring persona over a shared frozen base.",
            base_model="Qwen3-4B-Instruct-2507",
            hf_repo="Qwen/Qwen3-4B-Instruct-2507",
            size_gb=7.6,
            canon_role="companion_lora",
            lora_r="16",
            max_seq_len="2048",
            think_tags="true",
            epochs="3",
            export_format="gguf_lora",
        ),
        _recipe(
            code="1985-3B00",
            name="General Dialogue & Universal Plugin Actor (Llama 3.2 3B)",
            group="Dialogue",
            template_id="unsloth_llama32_3b_dialogue",
            description="Broad plugin/engine compatibility (llama.cpp, Ollama, LM Studio) with fast, natural general dialogue.",
            base_model="unsloth/Llama-3.2-3B-Instruct",
            hf_repo="unsloth/Llama-3.2-3B-Instruct",
            size_gb=6.4,
            canon_role="persona_actor",
            lora_r="32",
            max_seq_len="2048",
            think_tags="false",
            export_format="gguf_lora",
        ),
        _recipe(
            code="1985-1B00",
            name="Fast Ambient NPC & Edge Dialogue (Llama 3.2 1B)",
            group="Dialogue",
            template_id="unsloth_llama32_1b_ambient",
            description="Ultra-fast 1B general dialogue & ambient NPC adapter (<1 GB Q4 GGUF) for maximum runtime plugin compatibility.",
            base_model="unsloth/Llama-3.2-1B-Instruct",
            hf_repo="unsloth/Llama-3.2-1B-Instruct",
            size_gb=2.5,
            canon_role="ambient_dialogue",
            lora_r="16",
            max_seq_len="2048",
            think_tags="false",
            export_format="merged_gguf_q4_k_m",
            plc=plc_local,
        ),
        _recipe(
            code="001E-5C01",
            name="World-Event Scribe (State Extractor)",
            group="Memory",
            template_id="unsloth_event_scribe",
            description="Background state extractor turning dialogue & logs into deterministic JSON world-state mutations.",
            base_model="unsloth/Qwen3-1.7B",
            hf_repo="unsloth/Qwen3-1.7B",
            size_gb=3.4,
            canon_role="event_scribe",
            lora_r="16",
            max_seq_len="2048",
            think_tags="false",
            gbnf_schema="world_state",
            export_format="gguf_lora",
        ),
        _recipe(
            code="1337-A0D1",
            name="Story Continuity & Canon Checker (Phi-4-mini 3.8B)",
            group="Memory",
            template_id="unsloth_continuity_auditor",
            description="128K-context Phi-4-mini (3.8B) checker auditing scripts, timelines & dialogue against a Canon Manifest.",
            base_model="unsloth/Phi-4-mini-instruct",
            hf_repo="unsloth/Phi-4-mini-instruct",
            size_gb=7.6,
            canon_role="continuity_auditor",
            lora_r="32",
            max_seq_len="8192",
            think_tags="true",
            gbnf_schema="continuity_report",
            export_format="gguf_lora",
        ),
        _recipe(
            code="C0DE-4380",
            name="Quest & Lore Consistency Auditor (Phi-4-mini 3.8B)",
            group="Memory",
            template_id="unsloth_phi4_mini_lore_auditor",
            description="Phi-4-mini (3.8B) long-context auditor validating quest logic, prerequisites, faction lore & character knowledge.",
            base_model="unsloth/Phi-4-mini-instruct",
            hf_repo="unsloth/Phi-4-mini-instruct",
            size_gb=7.6,
            canon_role="lore_auditor",
            lora_r="32",
            max_seq_len="8192",
            think_tags="false",
            gbnf_schema="continuity_report",
            export_format="gguf_lora",
        ),
        _recipe(
            code="7FFF-D100",
            name="Dynamic Pacing Director",
            group="Systems",
            template_id="unsloth_pacing_director",
            description="Maps live simulation telemetry to strict JSON pacing directives with low-latency inference.",
            base_model="unsloth/Qwen3-1.7B",
            hf_repo="unsloth/Qwen3-1.7B",
            size_gb=3.4,
            canon_role="pacing_director",
            lora_r="16",
            max_seq_len="1024",
            think_tags="false",
            gbnf_schema="director_action",
            export_format="gguf_lora",
            plc=plc_local,
        ),
        _recipe(
            code="CAFE-0900",
            name="Grounded Scenario & Quest Generator",
            group="Systems",
            template_id="unsloth_scenario_generator",
            description="Generates grounded, solvable structured scenarios strictly referencing valid Canon Manifest entity IDs.",
            base_model="Qwen3-4B-Instruct-2507",
            hf_repo="Qwen/Qwen3-4B-Instruct-2507",
            size_gb=7.6,
            canon_role="scenario_generator",
            lora_r="32",
            max_seq_len="4096",
            think_tags="true",
            gbnf_schema="scenario_spec",
            export_format="gguf_lora",
        ),
        _recipe(
            code="BEEF-0500",
            name="Intent & Command Parser (Tool Calling)",
            group="Systems",
            template_id="unsloth_intent_parser",
            description="Ultra-fast 0.6B parser translating free-form user commands into strict engine JSON calls (~15–30ms).",
            base_model="unsloth/Qwen3-0.6B",
            hf_repo="unsloth/Qwen3-0.6B",
            size_gb=1.2,
            canon_role="intent_parser",
            lora_r="16",
            max_seq_len="1024",
            think_tags="false",
            gbnf_schema="engine_command",
            export_format="merged_gguf_q4_k_m",
            plc=plc_local,
        ),
        _recipe(
            code="F00D-6800",
            name="GRPO Canon & Schema Reward Guard",
            group="RL / Align",
            template_id="unsloth_grpo_canon_guard",
            description="Unsloth GRPO reinforcement tuning with deterministic Canon Manifest & JSON schema reward functions.",
            base_model="Qwen3-4B-Instruct-2507",
            hf_repo="Qwen/Qwen3-4B-Instruct-2507",
            size_gb=7.6,
            canon_role="grpo_guard",
            method="grpo",
            lora_r="32",
            max_seq_len="2048",
            think_tags="true",
            learning_rate="2e-5",
            epochs="1",
            export_format="gguf_lora",
        ),
    )


def default_cheat_codes_for_application(application: str, *, cart_id: str = "") -> tuple[CheatCode, ...]:
    """Return built-in ROM Genie Cheat Codes matching an application or built-in cartridge."""
    app = (application or "").strip().lower()
    cid = (cart_id or "").strip().lower()
    if app == "comfyui" or cid == "easel-comfyui":
        return builtin_comfyui_cheat_codes()
    if app == "forma" or cid == "forma-forge":
        return builtin_forma_cheat_codes()
    if app == "unsloth" or cid in ("unsloth", "unsloth-forge"):
        return builtin_unsloth_cheat_codes()
    if cid == "samurai-katana":
        return builtin_samurai_cheat_codes()
    if cid == "dsf-v4-1-1017-x2-gb10":
        return builtin_dsf_v41_gb10_cheat_codes()
    return ()


def sort_cheat_codes(codes: Sequence[CheatCode]) -> list[CheatCode]:
    """Order Cheat Codes with favorites pinned at the top, alphabetically by group then name."""
    return sorted(
        codes,
        key=lambda c: (
            0 if c.favorite else 1,
            (c.group or "General").lower(),
            (c.name or "").lower(),
            (c.code or "").lower(),
        ),
    )


def group_cheat_codes(codes: Sequence[CheatCode]) -> list[tuple[str, list[CheatCode]]]:
    """Group Cheat Codes alphabetically by category, with favorites pinned first inside each group."""
    buckets: dict[str, list[CheatCode]] = {}
    for item in codes:
        grp = item.group or "General"
        buckets.setdefault(grp, []).append(item)

    ordered_keys = sorted(buckets.keys(), key=lambda g: g.lower())
    return [(k, sort_cheat_codes(buckets[k])) for k in ordered_keys]


def search_cheat_codes(
    codes: Sequence[CheatCode],
    query: str = "",
    *,
    group: str = "",
) -> list[CheatCode]:
    """Filter Cheat Codes by optional group (`ALL`, `FAVS`, or group name) and case-insensitive substring."""
    q = (query or "").strip().lower()
    g = (group or "").strip().lower()
    out: list[CheatCode] = []
    for item in codes:
        if g in ("favs", "favorites", "★ favs"):
            if not item.favorite:
                continue
        elif g and g != "all" and item.group.lower() != g:
            continue
        if q:
            haystack = " ".join(
                (
                    item.code,
                    item.name,
                    item.group,
                    item.template_id,
                    item.description,
                    item.placement.mode,
                    item.placement.label,
                    item.agent_interface.protocol,
                    item.agent_interface.api_base,
                    item.agent_interface.mcp_command,
                    " ".join(m.name for m in item.models),
                    " ".join(item.custom_nodes),
                )
            ).lower()
            if q not in haystack:
                continue
        out.append(item)
    return sort_cheat_codes(out)
