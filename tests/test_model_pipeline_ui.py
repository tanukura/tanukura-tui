"""Tests for System & Storage Bento (`DiskVolume`) and ROM Genie model-mapper/cipher-crest UI flow."""

from __future__ import annotations

import re

from tanukura_tui.cartridge import CartridgeLibrary, builtin_easel_comfyui
from tanukura_tui.compute import ComputeDevice, ComputePanel, ComputeSample, DiskVolume
from tanukura_tui.console_deck import ConsoleDeckState
from tanukura_tui.rom_genie import (
    CheatModelDep,
    ModelPipelinePlan,
    ModelResolutionItem,
)
from tanukura_tui.rom_genie_view import RomGeniePanel
from tanukura_tui.ui import (
    DEFAULT_TENSOR_BENTO_ORDER,
    TENSOR_BENTO_SPECS,
    reset_tensor_dashboard_layout,
    set_tensor_bento_enabled,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(lines: list[str]) -> str:
    return "\n".join(ANSI_RE.sub("", ln) for ln in lines)


def test_disk_volume_fits_and_system_storage_bento_renders() -> None:
    reset_tensor_dashboard_layout()
    assert "system_storage" in DEFAULT_TENSOR_BENTO_ORDER
    assert "system_storage" in TENSOR_BENTO_SPECS

    vol_vault = DiskVolume(
        mount="F:",
        label="vault",
        path=r"F:\MODELS",
        used_gb=620.0,
        free_gb=380.0,
        total_gb=1000.0,
        model_vault=True,
    )
    assert vol_vault.fits(20.0, headroom_gb=2.0)
    assert not vol_vault.fits(379.0, headroom_gb=2.0)

    panel = ComputePanel()
    panel.push(
        ComputeSample(
            devices=(ComputeDevice("RTX 5060 Ti", vram_used_gb=8.0, vram_total_gb=16.0, sm_pct=42.0),),
            disks=(vol_vault, DiskVolume(mount="C:", label="system", used_gb=400.0, free_gb=100.0, total_gb=500.0)),
            ram_used_gb=24.0,
            ram_total_gb=64.0,
            cpu_pct=18.0,
        )
    )
    text = _plain(panel.render(120, 90))
    assert "SYSTEM & STORAGE" in text
    assert "380G free" in text
    assert "vault ready" in text
    assert "24/64G" in text

    # Toggling system_storage off hides the Bento cleanly
    set_tensor_bento_enabled("system_storage", False)
    try:
        hidden_text = _plain(panel.render(120, 90))
        assert "SYSTEM & STORAGE" not in hidden_text
    finally:
        reset_tensor_dashboard_layout()


def test_rom_genie_resolve_prompt_confirm_and_cancel() -> None:
    lib = CartridgeLibrary()
    cart = builtin_easel_comfyui()
    lib.save(cart)
    deck = ConsoleDeckState(lib)
    deck.insert(cart)

    dep = CheatModelDep("demo_model.safetensors", "diffusion_models", url="https://huggingface.co/org/repo/resolve/main/demo_model.safetensors", size_gb=4.5)
    missing_plan = ModelPipelinePlan(
        cart_id=cart.cart_id,
        cheat_code=cart.active_cheat_code,
        comfyui_models_dir=r"F:\ComfyUI\models",
        vault_root=r"F:\MODELS",
        vault_free_gb=250.0,
        vault_total_gb=1000.0,
        required_download_gb=4.5,
        has_disk_space=True,
        items=(ModelResolutionItem(dep=dep, status="missing", size_gb=4.5),),
        summary="1 missing (~4.5G) · 250.0G free — confirm download?",
    )
    downloaded_calls: list[tuple[str, str]] = []

    def _resolve(_cart, _cheat) -> ModelPipelinePlan:
        return missing_plan

    def _download(_cart, _cheat, _plan) -> str:
        downloaded_calls.append((_cart.cart_id, _cheat.code))
        return "★ Downloaded, cipher-crest SHA-256 verified & hard-linked 1 model(s)"

    rg = RomGeniePanel(
        deck,
        disk_provider=lambda: (DiskVolume(mount="F:", label="vault", path=r"F:\MODELS", used_gb=750.0, free_gb=250.0, total_gb=1000.0, model_vault=True),),
        on_resolve_models=_resolve,
        on_download_models=_download,
    )
    rg.focused = True

    rendered = _plain(rg.render(120, 44))
    assert "VAULT STORAGE HEADROOM" in rendered
    assert "FITS" in rendered
    assert "RESOLVE & LINK MODELS" in rendered

    # Resolve triggers 2-step confirmation (never auto-downloads without user consent!)
    plan = rg.resolve_selected_models()
    assert plan is not None
    assert rg.pending_download_plan is not None
    assert downloaded_calls == []

    # Esc cancels cleanly
    assert rg.handle_key("escape") == "menu-back"
    assert rg.pending_download_plan is None
    assert downloaded_calls == []

    # Re-resolve and press Y to confirm download -> cipher-crest -> hard-link
    rg.resolve_selected_models()
    confirm_rendered = _plain(rg.render(120, 44))
    assert "DOWNLOAD 1" in confirm_rendered
    assert rg.handle_key("y") == "select"
    assert rg.pending_download_plan is None
    assert len(downloaded_calls) == 1
    assert "cipher-crest" in rg.status_message


def test_rom_genie_blocks_download_confirm_when_disk_space_insufficient() -> None:
    lib = CartridgeLibrary()
    cart = builtin_easel_comfyui()
    lib.save(cart)
    deck = ConsoleDeckState(lib)
    deck.insert(cart)

    dep = CheatModelDep("huge.safetensors", "diffusion_models", size_gb=40.0)
    tight_plan = ModelPipelinePlan(
        cart_id=cart.cart_id,
        cheat_code=cart.active_cheat_code,
        vault_root=r"F:\MODELS",
        vault_free_gb=10.0,
        vault_total_gb=500.0,
        required_download_gb=40.0,
        has_disk_space=False,
        items=(ModelResolutionItem(dep=dep, status="missing", size_gb=40.0),),
        summary="⚠ INSUFFICIENT DISK SPACE on F:\\MODELS: need ~40.0G (+2G buffer), only 10.0G free",
    )
    rg = RomGeniePanel(
        deck,
        on_resolve_models=lambda _c, _ch: tight_plan,
        on_download_models=lambda _c, _ch, _p: "should not run",
    )
    rg.resolve_selected_models()
    assert rg.pending_download_plan is None
    assert "INSUFFICIENT DISK SPACE" in rg.status_message


def test_system_storage_bento_shows_sandbox_and_repo_map_health() -> None:
    reset_tensor_dashboard_layout()
    sample = ComputeSample(
        disks=(DiskVolume(mount="F:", label="vault", path=r"F:\MODELS", used_gb=1300.0, free_gb=500.0, total_gb=1800.0, model_vault=True),),
        ram_used_gb=24.0,
        ram_total_gb=64.0,
        sandbox_active=1,
        sandbox_ready=True,
        repo_map_cached=21,
        repo_map_rust=True,
    )
    panel = ComputePanel()
    panel.push(sample)
    rendered = _plain(panel.render(120, 90))
    assert "sandbox/map" in rendered
    assert "/sandbox 1 active" in rendered
    assert "map:rust (21 cached)" in rendered
