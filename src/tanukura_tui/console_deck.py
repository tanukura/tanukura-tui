"""Tanukura Tensor System (`TTS`) tab, permanent **ROM Genie** hardware art, `選 MENU`, and Cheat Code Browser (`tanukura-tui`).

Layout on the dedicated `TTS` drawer tab:
- **Top-Left (`機 TANUKURA TENSOR SYSTEM`)**:
  - Stacked hardware art: top-loading retro **Cartridge** (textured `▓▒░≡` grip ribs, front label
    name & workflow mode — no duplicate title on the top edge) sliding into the permanently seated
    **ROM Genie** (red sticker plate, lime-green `ROM GENIE` outline, white `Tanukura` logo in the
    bottom right), sitting atop the **`TANUKURA || TENSOR SYSTEM`** console chassis with 5-state LED.
  - Right-hand live stack readout: `ASSIGNED MODELS`, `ROUTER & COMPILER` (for `3T`), `ROM GENIE`
    (`Cheat Code` in blue `#4EA1FF` + local API/MCP contract), `GUARD`, and live status.
- **Top-Right (`選 MENU`)**: `CARTRIDGES`, `BOOT` / `SHUTDOWN`, `EJECT`, `ROM GENIE`, `EMULATOR`.
- **Bottom (`秘 ROM GENIE · CHEAT CODES`)**: Interactive search bar, category group filter, grouped
  Cheat Code list (with cart-unique `XXXX-XXXX` Game Genie hex codes), live hot-swap on `Enter`,
  and `+ NEW CHEAT CODE` minting directly into the seated cartridge's `.cart.toml`.

Also provides `render_active_cart_callout()` for the compact 3-row top banner on the `TENSOR` tab.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

from tanukura_tui.braille_art import BraillePreview
from tanukura_tui.canvas import default_role_sgr
from tanukura_tui.cartridge import (
    DEVICE_LED_HEX,
    CartridgeLibrary,
    CartridgeSpec,
)
from tanukura_tui.engine import truncate_ansi_cells
from tanukura_tui.rom_genie import (
    CheatCode,
    GeneratedOutput,
    ModelDownloadJob,
    ModelPipelinePlan,
    OutputViewerState,
    group_cheat_codes,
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

CONSOLE_DECK_OFFSET_ROWS = 28  # Expanded to include permanent ROM Genie hardware unit
CONSOLE_BOX_OUTER_HEIGHT = 26  # 1 top border + 24 inner rows + 1 bottom border
ACTIVE_CALLOUT_OFFSET_ROWS = 5  # 4-row 2-line callout Bento + 1 gap row on TENSOR tab
SLIDE_DURATION_S = 0.75

# ROM Genie signature palette (modeled after the classic Galoob Game Genie aesthetic)
_GENIE_RED_FG = "\x1b[38;2;214;24;38m"
_GENIE_RED_BG = "\x1b[48;2;196;30;42m"
_GENIE_LIME_FG = "\x1b[38;2;140;255;36m"
_GENIE_LIME_BG = "\x1b[48;2;140;255;36m"
_GENIE_WHITE_FG = "\x1b[38;2;255;255;255m"
_GENIE_SHELL_FG = "\x1b[38;2;92;98;112m"
_CHEAT_BLUE_HEX = "#4EA1FF"

_LED_LABELS: dict[str, str] = {
    "off": "OFF",
    "ready": "READY",
    "ok": "ONLINE",
    "warn": "WARN",
    "crit": "CRIT",
}

_WORKFLOW_TAG: dict[str, str] = {
    "3-tier-hybrid": "3T",
    "tp-cluster": "TP",
    "single-node": "1N",
}

__all__ = [
    "ACTIVE_CALLOUT_OFFSET_ROWS",
    "CONSOLE_BOX_OUTER_HEIGHT",
    "CONSOLE_DECK_OFFSET_ROWS",
    "SLIDE_DURATION_S",
    "ConsoleDeckState",
    "TtsPanel",
    "render_active_cart_callout",
    "render_cheat_browser",
    "render_console_deck",
    "render_console_menu",
    "render_model_download_bento",
    "render_output_viewer_bento",
    "render_template_preview_bento",
]


def _pad(text: str, width: int) -> str:
    clipped = truncate_ansi_cells(text, width)
    gap = width - visual_cell_width(clipped)
    return clipped + (" " * max(0, gap))


def _bento_box(kanji: str, title: str, body: list[str], outer_width: int, *, active: bool = False) -> list[str]:
    from tanukura_tui.compute_view import bento_box

    return bento_box(kanji, title, body, outer_width, active=active)


class ConsoleDeckState:
    """State machine for the **Tanukura Tensor System** console, permanent **ROM Genie**, `選 MENU`, and Cheat Browser."""

    def __init__(
        self,
        library: CartridgeLibrary | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        on_boot: Callable[[CartridgeSpec, ConsoleDeckState], None] | None = None,
        on_shutdown: Callable[[CartridgeSpec, ConsoleDeckState], None] | None = None,
        on_open_emulator: Callable[[], None] | None = None,
        on_cheat_swap: Callable[[CartridgeSpec, CheatCode, ConsoleDeckState], None] | None = None,
        on_resolve_models: Callable[[CartridgeSpec, CheatCode], ModelPipelinePlan] | None = None,
        on_start_download: Callable[[CartridgeSpec, CheatCode, ModelDownloadJob], None] | None = None,
        on_open_output_file: Callable[[str], None] | None = None,
        on_state_change: Callable[[ConsoleDeckState], None] | None = None,
    ) -> None:
        self.library = library if library is not None else CartridgeLibrary()
        self._clock = clock
        self._on_boot = on_boot
        self._on_shutdown = on_shutdown
        self._on_open_emulator = on_open_emulator
        self._on_cheat_swap = on_cheat_swap
        self._on_resolve_models = on_resolve_models
        self._on_start_download = on_start_download
        self._on_open_output_file = on_open_output_file
        self._on_state_change = on_state_change

        self.inserted: CartridgeSpec | None = None
        self.inserted_at: float = 0.0
        self.booted: bool = False
        self.booting: bool = False
        self.led_state: str = "off"  # off | ready | ok | warn | crit
        self.status_line: str = "Slot empty · open CARTRIDGES to load"
        self.last_route: str = ""
        self.last_compile: str = ""

        # Focus & navigation across `選 MENU` and the bottom `秘 ROM GENIE · CHEAT CODES` Bento
        self.focused: bool = False
        self.focus_zone: str = "menu"  # "menu" | "cheats"
        self.menu_view: str = "main"  # "main" | "cartridges"
        self.main_index: int = 0
        self.cart_index: int = 0
        self.cart_scroll: int = 0

        # ROM Genie Cheat Code browser state
        self.cheat_search: str = ""
        self.cheat_search_active: bool = False
        self.cheat_group: str = "ALL"
        self.cheat_index: int = 0
        self.cheat_scroll: int = 0
        self.cheat_creating: bool = False
        self.cheat_draft_name: str = ""
        self.cheat_status: str = ""
        self.host_warnings: tuple[str, ...] = ()

        # Live interactive manifest prompt & download workflow (shared across TTS and ROM GENIE tabs)
        self.download_job: ModelDownloadJob | None = None
        self._dismissed_manifest_key: tuple[str, str] | None = None

        # Live interactive Generated Output Viewer & Gallery (auto-opens on ComfyUI generation!)
        self.output_viewer: OutputViewerState = OutputViewerState()

    # -- backwards-compatible property alias (fixes prior status_note AttributeError!) --
    @property
    def status_note(self) -> str:
        return self.status_line

    @status_note.setter
    def status_note(self, value: str) -> None:
        self.status_line = str(value)

    @property
    def active_cheat(self) -> CheatCode | None:
        return self.inserted.active_cheat if self.inserted is not None else None

    def deck_state_dict(self) -> dict[str, Any]:
        """Machine-readable snapshot of the live TTS Console Deck for agents & MCP tools."""
        spec = self.inserted
        cheat = spec.active_cheat if spec is not None else None
        if spec is None:
            power = "empty"
        elif self.booted:
            power = "online"
        elif self.booting:
            power = "booting"
        else:
            power = "seated_off"
        return {
            "seated": spec is not None,
            "power_state": power,
            "booted": bool(self.booted),
            "booting": bool(self.booting),
            "led_state": self.led_state,
            "status_line": self.status_line,
            "cart_id": spec.cart_id if spec is not None else "",
            "cart_name": spec.name if spec is not None else "",
            "workflow": spec.workflow if spec is not None else "",
            "application": spec.application if spec is not None else "",
            "active_cheat_code": cheat.code if cheat is not None else "",
            "active_cheat_name": cheat.name if cheat is not None else "",
            "active_cheat_group": cheat.group if cheat is not None else "",
            "active_template_id": cheat.template_id if cheat is not None else "",
            "api_base": (cheat.agent_interface.api_base if (cheat is not None and cheat.agent_interface) else ""),
            "host_warnings": list(self.host_warnings),
        }

    def _notify_state_change(self) -> None:
        cb = self._on_state_change
        if cb is not None:
            try:
                cb(self)
            except Exception:  # noqa: BLE001
                pass

    # -- cartridge lifecycle --------------------------------------------------
    def slide_progress(self, now_ts: float | None = None) -> float:
        """0.0 (entering top) -> 1.0 (fully seated into the ROM Genie bay)."""
        if self.inserted is None:
            return 0.0
        now = self._clock() if now_ts is None else float(now_ts)
        elapsed = max(0.0, now - self.inserted_at)
        t = min(1.0, elapsed / SLIDE_DURATION_S)
        return 1.0 - ((1.0 - t) ** 3)

    def insert(self, spec: CartridgeSpec) -> None:
        """Insert a cartridge into the ROM Genie slot, starting the top-down slide-in animation."""
        self.inserted = spec
        self.inserted_at = float(self._clock())
        self.booted = False
        self.booting = False
        self.led_state = "ready"
        cheat = spec.active_cheat
        cheat_hint = f" · {cheat.code}" if cheat is not None else ""
        self.status_line = f"{spec.name} seated{cheat_hint} · select BOOT"
        self.menu_view = "main"
        self.focus_zone = "menu"
        self.main_index = 1  # cursor directly on BOOT
        self.cheat_search = ""
        self.cheat_search_active = False
        self.cheat_creating = False
        self.cheat_draft_name = ""
        self.cheat_group = "ALL"
        self.cheat_index = 0
        self.cheat_scroll = 0
        self.cheat_status = ""
        self._dismissed_manifest_key = None
        self.check_active_manifest(force=False)
        self._notify_state_change()

    # -- manifest audit & interactive download workflow ----------------------
    def check_active_manifest(
        self,
        *,
        spec: CartridgeSpec | None = None,
        cheat: CheatCode | None = None,
        force: bool = False,
    ) -> ModelDownloadJob | None:
        """Audit the active ROM/template manifest, auto-link vault hits, and prompt to download any missing tensors."""
        cart = spec if spec is not None else self.inserted
        active = cheat if cheat is not None else (cart.active_cheat if cart is not None else None)
        if cart is None or active is None or self._on_resolve_models is None:
            return None
        # Auto-prompt downloads for application carts that declare vault model deps (`comfyui` & `unsloth`).
        if not force and cart.application not in ("comfyui", "unsloth"):
            return None
        # Never clobber an actively running download job.
        if self.download_job is not None and self.download_job.is_active:
            return self.download_job
        key = (cart.cart_id, active.code)
        if not force and self._dismissed_manifest_key == key:
            return None
        try:
            plan = self._on_resolve_models(cart, active)
        except Exception:  # noqa: BLE001
            return None
        if plan is None:
            return None
        if plan.missing_items:
            job = ModelDownloadJob.from_plan(cart.cart_id, cart.name, active.code, active.name, plan)
            self.download_job = job
            return job
        # All manifest files are linked & ready — clear any stale prompt for this cart/cheat.
        if self.download_job is not None and not self.download_job.is_active:
            self.download_job = None
        return None

    def start_download_job(
        self,
        *,
        spec: CartridgeSpec | None = None,
        cheat: CheatCode | None = None,
    ) -> bool:
        """Begin (or retry) downloading the missing tensors in `self.download_job`."""
        job = self.download_job
        if job is None:
            return False
        cart = spec if spec is not None else (self.inserted if (self.inserted and self.inserted.cart_id == job.cart_id) else self.library.get(job.cart_id))
        if cart is None:
            return False
        active = cheat if cheat is not None else (cart.cheat_by_code(job.cheat_code) or cart.active_cheat)
        if active is None:
            return False
        if self._on_start_download is None:
            return False
        job.begin_download()
        self._on_start_download(cart, active, job)
        return True

    def dismiss_download_job(self) -> bool:
        """Dismiss a confirmation prompt or finished banner (cancels first if still active)."""
        job = self.download_job
        if job is None:
            return False
        if job.is_active:
            job.cancel()
            return True
        if job.is_prompting:
            self._dismissed_manifest_key = (job.cart_id, job.cheat_code)
        self.download_job = None
        return True

    @staticmethod
    def _norm_action_key(key: str, data: str = "") -> str:
        k = (key or "").lower()
        if k in ("char", "text", "key") and data:
            return data.lower()
        if k == "space":
            return " "
        return k

    def show_generated_output(self, item: GeneratedOutput, *, open_viewer: bool = True) -> None:
        """Record a newly generated image/artifact and pop up the interactive TUI Output Viewer."""
        self.output_viewer.show_output(item, open_viewer=open_viewer)
        if item.filename:
            self.cheat_status = f"★ GENERATED {item.filename} · [M] mode · [O] open · [Esc] close"

    def handle_output_viewer_key(self, key: str, data: str = "") -> str | None:
        """Handle gallery & viewer hotkeys (`←/→`, `,/.`, `M` mode, `O` open OS, `Esc/X` close, `V` reopen)."""
        k = self._norm_action_key(key, data)
        if not self.output_viewer.visible:
            if k == "v" and self.output_viewer.count() > 0:
                self.output_viewer.open()
                return "select"
            return None

        if k in ("escape", "esc", "x"):
            self.output_viewer.close()
            return "menu-back"
        if k in ("left", ",", "<"):
            if self.output_viewer.count() > 1:
                self.output_viewer.step(-1)
                return "nav"
            return "noop"
        if k in ("right", ".", ">"):
            if self.output_viewer.count() > 1:
                self.output_viewer.step(1)
                return "nav"
            return "noop"
        if k == "m":
            self.output_viewer.toggle_mode()
            return "edit"
        if k == "o":
            cur = self.output_viewer.current()
            if cur is not None and cur.file_path:
                if self._on_open_output_file is not None:
                    try:
                        self._on_open_output_file(cur.file_path)
                    except Exception:  # noqa: BLE001
                        pass
                self.output_viewer.notice = f"Opened {cur.filename} in system viewer"
                return "select"
            return "noop"
        return None

    def handle_download_key(self, key: str, data: str = "", *, allow_enter_confirm: bool = False) -> str | None:
        """Handle `[Y]` download, `[N/Esc]` skip/dismiss, `[P/Space]` pause/resume, `[R]` resume/retry, `[C]` cancel."""
        job = self.download_job
        if job is None:
            return None
        k = self._norm_action_key(key, data)

        if job.stage == "confirm":
            if k == "y" or (allow_enter_confirm and k in ("enter", "return")):
                return "download-start" if self.start_download_job() else "noop"
            if k in ("n", "escape", "esc"):
                self.dismiss_download_job()
                self.cheat_status = "Download skipped — press [D] anytime to download missing models"
                return "download-dismiss"
            return None

        if job.is_active:
            if k in ("p", " "):
                res = job.toggle_pause()
                return f"download-{res}" if res != "noop" else "noop"
            if k == "r" and job.is_paused:
                return "download-resumed" if job.resume() else "noop"
            if k in ("c", "escape", "esc"):
                return "download-cancel" if job.cancel() else "noop"
            return None

        if job.is_terminal:
            if k == "r" and job.stage in ("cancelled", "failed"):
                return "download-start" if self.start_download_job() else "noop"
            if k in ("x", "escape", "esc", "n") or (allow_enter_confirm and k in ("enter", "return")):
                self.dismiss_download_job()
                return "download-dismiss"
            return None

        return None

    def cycle_cartridge(self, delta: int) -> CartridgeSpec | None:
        """Cycle directly to the previous/next saved cartridge and slide it into the ROM Genie bay."""
        carts = list(self.library.reload())
        if not carts:
            return None
        if self.inserted is None:
            target = carts[0 if delta >= 0 else -1]
        else:
            ids = [c.cart_id for c in carts]
            cur_idx = ids.index(self.inserted.cart_id) if self.inserted.cart_id in ids else 0
            target = carts[(cur_idx + delta) % len(carts)]
        if self.booted and self._on_shutdown is not None and self.inserted is not None:
            try:
                self._on_shutdown(self.inserted, self)
            except Exception:
                pass
        keep_idx = self.main_index
        self.insert(target)
        # Preserve cursor on CARTRIDGES when flicking left/right through the shelf so user can keep cycling!
        if keep_idx == 0:
            self.main_index = 0
        return target

    def eject(self) -> bool:
        """Eject the seated cartridge (shutting down local services first if booted)."""
        if self.inserted is None:
            return False
        spec = self.inserted
        if self.booted and self._on_shutdown is not None:
            try:
                self._on_shutdown(spec, self)
            except Exception:
                pass
        self.inserted = None
        self.booted = False
        self.booting = False
        self.led_state = "off"
        self.status_line = f"Ejected {spec.name} · slot empty"
        self.menu_view = "main"
        self.focus_zone = "menu"
        self.main_index = 0
        self.cheat_status = ""
        if self.download_job is not None and not self.download_job.is_active:
            self.download_job = None
        self._dismissed_manifest_key = None
        self._notify_state_change()
        return True

    def boot(self) -> bool:
        """Power on the seated cartridge + active ROM Genie Cheat Code."""
        if self.inserted is None:
            self.status_line = "Insert a cartridge before booting"
            return False
        spec = self.inserted
        self.booting = True
        self.led_state = "ready"
        self.status_line = f"Booting {spec.name}..."
        self._notify_state_change()
        if self._on_boot is not None:
            self._on_boot(spec, self)
        else:
            self.set_boot_result(True, "ok", f"{spec.name} online")
        return True

    def shutdown(self) -> bool:
        """Power down local services for the booted cartridge (warm GB10 Sparks untouched)."""
        if self.inserted is None or not (self.booted or self.booting):
            return False
        spec = self.inserted
        self.booted = False
        self.booting = False
        self.led_state = "ready"
        self.status_line = f"Shutting down {spec.name} local services..."
        self._notify_state_change()
        if self._on_shutdown is not None:
            self._on_shutdown(spec, self)
        else:
            self.status_line = f"{spec.name} powered down · ready"
            self._notify_state_change()
        return True

    def set_boot_result(self, booted: bool, led_state: str, message: str) -> None:
        """Thread-safe friendly state update called by background boot/shutdown/hot-swap workers."""
        self.booting = False
        self.booted = bool(booted)
        self.led_state = led_state if led_state in DEVICE_LED_HEX else ("ok" if booted else "crit")
        self.status_line = str(message)
        self._notify_state_change()

    def select_cheat_code(self, code: str) -> CheatCode | None:
        """Activate one Cheat Code on the seated cart, persist it, and hot-swap if already booted."""
        if self.inserted is None:
            return None
        target = self.inserted.cheat_by_code(code)
        if target is None:
            return None
        updated = self.inserted.with_active_cheat(target.code)
        self.inserted = updated
        try:
            self.library.save(updated)
        except OSError:
            pass
        self.cheat_status = f"★ ACTIVE {target.code} · {target.name}"
        if self.booted:
            self.status_line = f"HOT-SWAPPING {target.code} ({target.name})..."
            if self._on_cheat_swap is not None:
                self._on_cheat_swap(updated, target, self)
            else:
                self.status_line = f"HOT-SWAP ✓ {target.code} · {target.name}"
        else:
            self.status_line = f"{updated.name} · Cheat {target.code} armed"
        self._dismissed_manifest_key = None
        self.check_active_manifest(spec=updated, cheat=target, force=False)
        self._notify_state_change()
        return target

    def create_cheat_code(self, name: str, *, group: str = "Custom") -> CheatCode | None:
        """Mint a brand-new cart-unique `XXXX-XXXX` Cheat Code on the seated cart and activate it."""
        clean = (name or "").strip()
        if self.inserted is None or not clean:
            return None
        eff_group = self.cheat_group if self.cheat_group not in ("", "ALL") else group
        updated, created = self.inserted.with_added_cheat(clean, group=eff_group, activate=True)
        self.inserted = updated
        try:
            self.library.save(updated)
        except OSError:
            pass
        self.cheat_status = f"★ MINTED {created.code} · {created.name}"
        if self.booted and self._on_cheat_swap is not None:
            self._on_cheat_swap(updated, created, self)
        else:
            self.status_line = f"Minted Cheat {created.code} · {created.name}"
        self._notify_state_change()
        return created

    def available_cheat_groups(self) -> list[str]:
        if self.inserted is None or not self.inserted.cheat_codes:
            return ["ALL"]
        base = ["ALL"]
        if any(c.favorite for c in self.inserted.cheat_codes):
            base.append("FAVS")
        grouped = group_cheat_codes(self.inserted.cheat_codes)
        return [*base, *[grp for grp, _ in grouped]]

    def toggle_favorite_cheat(self, code: str) -> CheatCode | None:
        """Toggle `favorite` on one Cheat Code of the inserted cartridge and persist to TOML."""
        if self.inserted is None:
            return None
        target = self.inserted.cheat_by_code(code)
        if target is None:
            return None
        updated_cheat = target.with_favorite(not target.favorite)
        updated = self.inserted.with_updated_cheat(updated_cheat, activate=False)
        self.inserted = updated
        try:
            self.library.save(updated)
        except OSError:
            pass
        if self.cheat_group == "FAVS" and not any(c.favorite for c in updated.cheat_codes):
            self.cheat_group = "ALL"
        refreshed = self.filtered_cheats()
        for idx, item in enumerate(refreshed):
            if item.code == updated_cheat.code:
                self.cheat_index = idx
                break
        if updated_cheat.favorite:
            self.cheat_status = f"★ FAVORITED {updated_cheat.code} · {updated_cheat.name}"
        else:
            self.cheat_status = f"Unfavorited {updated_cheat.code} · {updated_cheat.name}"
        return updated_cheat

    def filtered_cheats(self) -> list[CheatCode]:
        if self.inserted is None:
            return []
        grp = "" if self.cheat_group == "ALL" else self.cheat_group
        return search_cheat_codes(self.inserted.cheat_codes, self.cheat_search, group=grp)

    def sync_live_health(self, sample: Any | None) -> None:
        """Keep the console LED reflecting live hardware/engine health once booted."""
        if not self.booted or self.booting or self.inserted is None or sample is None:
            return
        devices = getattr(sample, "devices", ()) or ()
        if not devices:
            return
        has_crit = any(d.oom_kills > 0 for d in devices) or float(getattr(sample, "error_rate", 0.0) or 0.0) >= 5.0
        has_warn = any(
            d.throttled
            or (d.temp_c is not None and d.temp_c >= 82.0)
            or d.queue_depth >= 10
            or d.evictions > 0
            or d.preemptions > 0
            for d in devices
        )
        if has_crit:
            self.led_state = "crit"
        elif has_warn:
            self.led_state = "warn"
        else:
            self.led_state = "ok"

    # -- menu & cheat browser interaction -------------------------------------
    def main_items(self) -> list[tuple[str, str, bool]]:
        """Return `(action_id, label, enabled)` entries for the right-side `選 MENU`."""
        count = len(self.library.list())
        has_cart = self.inserted is not None
        cheat_n = len(self.inserted.cheat_codes) if self.inserted is not None else 0
        power_id = "shutdown" if (self.booted or self.booting) else "boot"
        power_lbl = "SHUTDOWN" if (self.booted or self.booting) else "BOOT"
        return [
            ("cartridges", f"CARTRIDGES ({count})", True),
            (power_id, power_lbl, has_cart),
            ("eject", "EJECT", has_cart),
            ("rom_genie", f"ROM GENIE ({cheat_n})", has_cart),
            ("emulator", "EMULATOR · BLAST NEW", True),
        ]

    def _handle_cheats_key(self, key: str, data: str = "") -> str | None:
        k = (key or "").lower()

        # Creating a brand-new Cheat Code name inline
        if self.cheat_creating:
            if k in ("escape", "esc"):
                self.cheat_creating = False
                self.cheat_draft_name = ""
                return "menu-back"
            if k in ("enter", "return"):
                created = self.create_cheat_code(self.cheat_draft_name)
                self.cheat_creating = False
                self.cheat_draft_name = ""
                return "cheat-created" if created is not None else "noop"
            if k in ("backspace", "ctrl-h"):
                self.cheat_draft_name = self.cheat_draft_name[:-1]
                return "edit"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and len(self.cheat_draft_name) < 36:
                self.cheat_draft_name += ch
                return "edit"
            return "noop"

        # Typing into the ROM Genie search field
        if self.cheat_search_active:
            if k in ("escape", "esc"):
                self.cheat_search_active = False
                if self.cheat_search:
                    self.cheat_search = ""
                    self.cheat_index = 0
                return "menu-back"
            if k in ("enter", "return", "down"):
                self.cheat_search_active = False
                self.cheat_index = 0
                return "nav"
            if k in ("backspace", "ctrl-h"):
                self.cheat_search = self.cheat_search[:-1]
                self.cheat_index = 0
                return "edit"
            ch = data if data else (key if len(key) == 1 else "")
            if ch and ch.isprintable() and len(self.cheat_search) < 32:
                self.cheat_search += ch
                self.cheat_index = 0
                return "edit"
            return "noop"

        if not self.cheat_search_active and not self.cheat_creating:
            ov_act = self.handle_output_viewer_key(key, data)
            if ov_act is not None:
                return ov_act
            dl_act = self.handle_download_key(key, data, allow_enter_confirm=False)
            if dl_act is not None:
                return dl_act
            nk = self._norm_action_key(key, data)
            if nk == "d" and self.inserted is not None and self.download_job is None and self.host_warnings:
                self._dismissed_manifest_key = None
                if self.check_active_manifest(force=True) is not None:
                    return "select"

        if k in ("alt-f", "alt+f", "m-f", "meta+f", "\x1bf"):
            items = self.filtered_cheats()
            if 0 <= self.cheat_index < len(items):
                toggled = self.toggle_favorite_cheat(items[self.cheat_index].code)
                return "select" if toggled is not None else "noop"
            return "noop"

        if k in ("shift-tab", "backtab", "s-tab", "\x1b[z"):
            self.focus_zone = "menu"
            self.menu_view = "main"
            return "nav"

        if k in ("escape", "esc"):
            self.focus_zone = "menu"
            return "menu-back"

        if k == "/":
            self.cheat_search_active = True
            return "edit"

        groups = self.available_cheat_groups()
        if k == "left" and len(groups) > 1:
            idx = groups.index(self.cheat_group) if self.cheat_group in groups else 0
            self.cheat_group = groups[(idx - 1) % len(groups)]
            self.cheat_index = 0
            self.cheat_scroll = 0
            return "nav"
        if k == "right" and len(groups) > 1:
            idx = groups.index(self.cheat_group) if self.cheat_group in groups else 0
            self.cheat_group = groups[(idx + 1) % len(groups)]
            self.cheat_index = 0
            self.cheat_scroll = 0
            return "nav"

        items = self.filtered_cheats()
        # Extra trailing slots: `+ NEW CHEAT CODE` and `◀ BACK TO MENU`
        total = len(items) + 2
        if k in ("up", "k"):
            if self.cheat_index > 0:
                self.cheat_index -= 1
            else:
                self.focus_zone = "menu"
                self.menu_view = "main"
                self.main_index = max(0, len(self.main_items()) - 1)
            return "nav"
        if k in ("down", "j"):
            if self.cheat_index < total - 1:
                self.cheat_index += 1
            else:
                self.focus_zone = "menu"
                self.menu_view = "main"
                self.main_index = 0
            return "nav"
        if k in ("enter", "return", " "):
            if self.cheat_index < len(items):
                chosen = self.select_cheat_code(items[self.cheat_index].code)
                return "cheat-swap" if chosen is not None else "noop"
            if self.cheat_index == len(items):
                self.cheat_creating = True
                self.cheat_draft_name = ""
                return "edit"
            self.focus_zone = "menu"
            return "menu-back"

        # Quick-type into search directly on printable characters (except j/k nav)
        ch = data if data else (key if len(key) == 1 else "")
        if ch and ch.isprintable() and ch.lower() not in ("j", "k", " "):
            self.cheat_search_active = True
            self.cheat_search += ch
            self.cheat_index = 0
            return "edit"
        return None

    def handle_key(self, key: str, data: str = "") -> str | None:
        """Process a key while drawer focus is active; returns an action tag or None."""
        if self.focus_zone == "cheats":
            return self._handle_cheats_key(key, data)

        k = (key or "").lower()
        ov_act = self.handle_output_viewer_key(key, data)
        if ov_act is not None:
            return ov_act
        dl_act = self.handle_download_key(key, data, allow_enter_confirm=False)
        if dl_act is not None:
            return dl_act
        nk = self._norm_action_key(key, data)
        if nk == "d" and self.inserted is not None and self.download_job is None and self.host_warnings:
            self._dismissed_manifest_key = None
            if self.check_active_manifest(force=True) is not None:
                return "select"

        if k in ("escape", "esc"):
            if self.menu_view == "cartridges":
                self.menu_view = "main"
                return "menu-back"
            self.focused = False
            return "unfocus"

        if k in ("shift-tab", "backtab", "s-tab", "\x1b[z") and self.inserted is not None:
            self.menu_view = "main"
            self.focus_zone = "cheats"
            return "nav"

        if k == "/" and self.inserted is not None:
            self.focus_zone = "cheats"
            self.cheat_search_active = True
            return "edit"

        if self.menu_view == "cartridges":
            carts = self.library.list()
            total = len(carts) + 1  # last slot is `◀ BACK`
            if k in ("up", "k"):
                self.cart_index = (self.cart_index - 1) % total
                return "nav"
            if k in ("down", "j"):
                self.cart_index = (self.cart_index + 1) % total
                return "nav"
            if k in ("left", "backspace"):
                self.menu_view = "main"
                return "menu-back"
            if k in ("enter", "return", " ", "right"):
                if self.cart_index < len(carts):
                    self.insert(carts[self.cart_index])
                    return "inserted"
                self.menu_view = "main"
                return "menu-back"
            return None

        # Main menu view
        items = self.main_items()
        if k in ("[", "]"):
            return "inserted" if self.cycle_cartridge(-1 if k == "[" else 1) is not None else "noop"
        if k in ("left", "right") and items[self.main_index][0] == "cartridges":
            return "inserted" if self.cycle_cartridge(-1 if k == "left" else 1) is not None else "noop"
        if k in ("up", "k"):
            if self.main_index > 0:
                self.main_index -= 1
            elif self.inserted is not None:
                self.focus_zone = "cheats"
                self.cheat_index = len(self.filtered_cheats()) + 1
            else:
                self.main_index = len(items) - 1
            return "nav"
        if k in ("down", "j"):
            if self.main_index < len(items) - 1:
                self.main_index += 1
            elif self.inserted is not None:
                self.focus_zone = "cheats"
                self.cheat_index = 0
                self.cheat_scroll = 0
            else:
                self.main_index = 0
            return "nav"
        if k in ("enter", "return", " ", "right"):
            action_id, _, enabled = items[self.main_index]
            if not enabled:
                return "noop"
            if action_id == "cartridges":
                self.library.reload()
                self.menu_view = "cartridges"
                self.cart_index = 0
                return "open-cartridges"
            if action_id == "boot":
                self.boot()
                return "boot"
            if action_id == "shutdown":
                self.shutdown()
                return "shutdown"
            if action_id == "eject":
                self.eject()
                return "eject"
            if action_id == "rom_genie":
                self.focus_zone = "cheats"
                self.cheat_index = 0
                return "open-cheats"
            if action_id == "emulator":
                if self._on_open_emulator is not None:
                    self._on_open_emulator()
                return "open-emulator"
        return None


def _build_rom_genie_art(genie_w: int) -> list[str]:
    """Draw the permanent 5-row **ROM Genie** adapter modeled after the classic Game Genie.

    Features a bright red sticker body, lime-green outline framing `ROM GENIE`, and a crisp
    white `Tanukura` logo in the bottom right corner.
    """
    inner = max(20, genie_w - 2)
    # Build the lime-green outlined `ROM GENIE` title inside the red faceplate!
    box_inner_w = 11  # ` ROM GENIE `
    left_pad = 1
    right_top = max(1, inner - left_pad - (box_inner_w + 2))
    brand = "Tanukura"
    right_bot_gap = max(1, inner - left_pad - (box_inner_w + 2) - len(brand) - 1)

    sh = _GENIE_SHELL_FG
    bg = _GENIE_RED_BG
    lime = _GENIE_LIME_FG
    lime_bg = _GENIE_LIME_BG
    red_txt = _GENIE_RED_FG
    white = _GENIE_WHITE_FG

    row_top_rim = f"{sh}┏{'━' * inner}┓{ANSI_RESET}"
    row_line1 = (
        f"{sh}┃{ANSI_RESET}"
        f"{bg}{' ' * left_pad}{lime}┏{'━' * box_inner_w}┓{' ' * right_top}{ANSI_RESET}"
        f"{sh}┃{ANSI_RESET}"
    )
    tag_txt = "ENHANCER"
    if right_top >= len(tag_txt) + 1:
        r2_right = f"{' ' * (right_top - len(tag_txt) - 1)}{lime}{tag_txt} "
    else:
        r2_right = " " * right_top
    row_line2 = (
        f"{sh}┃{ANSI_RESET}"
        f"{bg}{' ' * left_pad}{lime}┃{lime_bg}{ANSI_BOLD}{red_txt} ROM GENIE {ANSI_NORMAL_INTENSITY}{bg}{lime}┃"
        f"{r2_right}{ANSI_RESET}"
        f"{sh}┃{ANSI_RESET}"
    )
    row_line3 = (
        f"{sh}┃{ANSI_RESET}"
        f"{bg}{' ' * left_pad}{lime}┗{'━' * box_inner_w}┛"
        f"{' ' * right_bot_gap}{ANSI_BOLD}{white}{brand}{ANSI_NORMAL_INTENSITY} {ANSI_RESET}"
        f"{sh}┃{ANSI_RESET}"
    )
    row_bot_rim = f"{sh}┗{'━' * inner}┛{ANSI_RESET}"
    return [row_top_rim, row_line1, row_line2, row_line3, row_bot_rim]


def _build_device_canvas(state: ConsoleDeckState, col_w: int, now_ts: float | None = None) -> list[str]:
    """Draw the 24-row stacked hardware art: Cartridge -> Permanent ROM Genie -> Tanukura Tensor System."""
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    muted = default_role_sgr("muted")
    border = fg_hex(theme.border_zinc) if hasattr(theme, "border_zinc") else muted
    led_hex = DEVICE_LED_HEX.get(state.led_state, DEVICE_LED_HEX["off"])
    led_sgr = fg_hex(led_hex)
    led_text = _LED_LABELS.get(state.led_state, "OFF")

    w = max(32, int(col_w))
    chassis_w = min(w, 40)
    cart_w = min(chassis_w - 8, 28)
    genie_w = min(chassis_w - 2, 34)
    c_pad = " " * max(0, (w - chassis_w) // 2)
    k_pad = " " * max(0, (w - cart_w) // 2)
    g_pad = " " * max(0, (w - genie_w) // 2)

    # Top 8 rows (rows 0..7): Cartridge runway + protruding seated cartridge (NO top-lip title!)
    top_zone: list[str] = [_pad("", w) for _ in range(8)]

    if state.inserted is None:
        hint_c = "↓       ↓       ↓"
        slot_txt = "[ EMPTY CARTRIDGE BAY ]"
        top_zone[2] = _pad(f"{' ' * max(0, (w - len(slot_txt)) // 2)}{muted}{slot_txt}{ANSI_RESET}", w)
        top_zone[5] = _pad(f"{' ' * max(0, (w - len(hint_c)) // 2)}{border}{hint_c}{ANSI_RESET}", w)
    else:
        spec = state.inserted
        shell = fg_hex(spec.shell_hex)
        inner_cart = cart_w - 6  # `│▓ ` + content + ` ▓│`
        wf_badge = truncate_ansi_cells(spec.workflow_label, inner_cart).center(inner_cart)
        face_name = truncate_ansi_cells(spec.name, inner_cart).center(inner_cart)
        stripe = "━" * inner_cart

        # 7-row retro textured cartridge artwork:
        # - Clean top lip (NO duplicate title on the top edge!)
        # - Textured grip ribs along both sides (`▓▒░`, `≡`) in shell color
        # - Front sticker face displays the cartridge title + workflow mode
        cart_art = [
            f"{shell}╭{'═' * (cart_w - 2)}╮{ANSI_RESET}",
            f"{shell}│▓{ANSI_RESET} {muted}{'─' * inner_cart}{ANSI_RESET} {shell}▓│{ANSI_RESET}",
            f"{shell}│▒{ANSI_RESET} {ANSI_BOLD}{cream}{face_name}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {shell}▒│{ANSI_RESET}",
            f"{shell}│░{ANSI_RESET} {shell}{stripe}{ANSI_RESET} {shell}░│{ANSI_RESET}",
            f"{shell}│≡{ANSI_RESET} {muted}{wf_badge}{ANSI_RESET} {shell}≡│{ANSI_RESET}",
            f"{shell}│▓{ANSI_RESET} {border}{'▪' * inner_cart}{ANSI_RESET} {shell}▓│{ANSI_RESET}",
            f"{shell}└┬{'─' * (cart_w - 4)}┬┘{ANSI_RESET}",
        ]
        prog = state.slide_progress(now_ts)
        start_y = int(round(-4 + prog * 5))  # -4 -> +1 (sits flush into top of ROM Genie at row 8!)
        for idx, line in enumerate(cart_art):
            y = start_y + idx
            if 0 <= y < len(top_zone):
                top_zone[y] = _pad(f"{k_pad}{line}", w)

    # Middle 5 rows (rows 8..12): Permanent **ROM Genie** (always seated, never removed!)
    genie_zone = [_pad(f"{g_pad}{line}", w) for line in _build_rom_genie_art(genie_w)]

    # Bottom 11 rows (rows 13..23): Hardware Console Chassis (`TANUKURA || TENSOR SYSTEM`)
    inner_ch = chassis_w - 2
    bay_w = cart_w - 2
    side_w = max(1, (inner_ch - bay_w - 2) // 2)
    right_side_w = max(1, inner_ch - bay_w - 2 - side_w)

    bay_border = _GENIE_RED_FG if state.inserted is not None else _GENIE_SHELL_FG
    bay_line = f"{bay_border}│{ANSI_RESET}{' ' * bay_w}{bay_border}│{ANSI_RESET}"
    bay_lip = f"{bay_border}╧{'═' * bay_w}╧{ANSI_RESET}"
    bay_bot = f"{bay_border}└{'─' * bay_w}┘{ANSI_RESET}"

    led_glyph = "◉" if state.led_state != "off" else "○"
    pwr_tag = f"{ANSI_BOLD}{led_sgr}[PWR ON]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if state.booted else f"{muted}[PWR]{ANSI_RESET}"
    ejt_tag = f"{cream}[EJT]{ANSI_RESET}" if state.inserted is not None else f"{muted}[EJT]{ANSI_RESET}"
    deck_title = "TANUKURA || TENSOR SYSTEM"
    vents = "▒" * max(2, side_w - 1)
    r_vents = "▒" * max(2, right_side_w - 1)

    led_row_inner = (
        f"  {ANSI_BOLD}{led_sgr}{led_glyph} {led_text:<6}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        f"   {pwr_tag}  {ejt_tag}"
    )
    brand_pad = max(0, inner_ch - len(deck_title) - 4)
    feet_gap = max(2, chassis_w - 8)
    chassis = [
        f"{border}╔{'═' * side_w}{ANSI_RESET}{bay_lip}{border}{'═' * right_side_w}╗{ANSI_RESET}",
        f"{border}║{ANSI_RESET}{muted}{vents:^{side_w}}{ANSI_RESET}{bay_line}{muted}{r_vents:^{right_side_w}}{ANSI_RESET}{border}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET}{border}{'─' * side_w}{ANSI_RESET}{bay_bot}{border}{'─' * right_side_w}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET}{' ' * inner_ch}{border}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET}{_pad(led_row_inner, inner_ch)}{border}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET}{' ' * inner_ch}{border}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET} {red}狸{ANSI_RESET} {muted}{deck_title}{ANSI_RESET}{' ' * brand_pad}{border}║{ANSI_RESET}",
        f"{border}║{ANSI_RESET} {border}{'≡' * max(1, inner_ch - 2)}{ANSI_RESET} {border}║{ANSI_RESET}",
        f"{border}╚{'═' * inner_ch}╝{ANSI_RESET}",
        _pad(f"  {muted}┴┴{' ' * feet_gap}┴┴{ANSI_RESET}", chassis_w),
        "",
    ]
    bottom_zone = [_pad(f"{c_pad}{line}", w) for line in chassis]
    return (top_zone + genie_zone + bottom_zone)[:24]


def _build_recipe_panel(state: ConsoleDeckState, col_w: int) -> list[str]:
    """Draw the 24-row live stack + ROM Genie readout beside the console hardware."""
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")
    ok = default_role_sgr("ok")

    w = max(20, int(col_w))

    def _head(text: str) -> str:
        return _pad(f"{ANSI_BOLD}{red}{text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", w)

    def _kv(k: str, v: str, *, v_sgr: str = "") -> str:
        vs = v_sgr or cream
        return _pad(f"{muted}{k:<10}{ANSI_RESET} {vs}{v}{ANSI_RESET}", w)

    if state.inserted is None:
        rows = [
            _head("CARTRIDGE BAY"),
            _pad(f"{muted}No recipe cartridge seated.{ANSI_RESET}", w),
            "",
            _head("HOW TO LAUNCH"),
            _pad(f"{cream}1.{ANSI_RESET} {muted}Press {cream}alt+t{muted} to focus drawer{ANSI_RESET}", w),
            _pad(f"{cream}2.{ANSI_RESET} {muted}Open {cream}CARTRIDGES{muted} → select cart{ANSI_RESET}", w),
            _pad(f"{cream}3.{ANSI_RESET} {muted}Pick a {blue}Cheat Code{muted} in ROM Genie{ANSI_RESET}", w),
            _pad(f"{cream}4.{ANSI_RESET} {muted}Select {cream}BOOT{muted} to power on stack{ANSI_RESET}", w),
            "",
            _head("AVAILABLE CARTS"),
        ]
        for spec in state.library.list()[:6]:
            s_sgr = fg_hex(spec.shell_hex)
            tag = _WORKFLOW_TAG.get(spec.workflow, "??")
            app_str = f" · {spec.application_label}" if spec.application else ""
            rows.append(_pad(f"{s_sgr}■{ANSI_RESET} {cream}{spec.name}{ANSI_RESET} {muted}[{tag}]{app_str}{ANSI_RESET}", w))
        while len(rows) < 24:
            rows.append("")
        return rows[:24]

    spec = state.inserted
    rows: list[str] = [_head("ASSIGNED MODELS")]
    for role in spec.roles[:3]:
        rows.append(_kv(role.role.upper(), f"{role.model}", v_sgr=cream))
        if role.engine in ("comfyui", "forma"):
            rows.append(
                _pad(
                    f"{' ' * 11}{muted}{role.target or role.engine} · {role.engine} · {role.endpoint}{ANSI_RESET}",
                    w,
                )
            )
        else:
            think = "think:on" if role.thinking else "think:off"
            rows.append(
                _pad(
                    f"{' ' * 11}{muted}{role.target or role.engine} · {role.engine} · ctx {role.context_length // 1024}k · {think}{ANSI_RESET}",
                    w,
                )
            )

    if spec.workflow == "3-tier-hybrid":
        rows.append("")
        rows.append(_head("ROUTER & COMPILER"))
        rows.append(_kv("BRIDGE", f"{spec.router.bridge_model_id} ({spec.router.bridge_endpoint})"))
        rows.append(
            _kv(
                "ROUTE",
                f"thr {spec.router.threshold_tokens // 1000}k tok · min {spec.router.cross_file_min_files} files",
            )
        )
        rows.append(
            _kv(
                "BUDGETS",
                f"chunk {spec.compiler.chunk_token_budget // 1000}k · pack {spec.compiler.pack_token_budget / 1000:.1f}k · slice {spec.compiler.slice_token_budget // 1000}k",
            )
        )

    # ROM Genie section in red matching ASSIGNED MODELS & ROUTER & COMPILER
    rows.append("")
    rows.append(_head("ROM GENIE"))
    cheat = spec.active_cheat
    if cheat is not None:
        rows.append(_kv("Cheat Code", f"{cheat.code} · {cheat.name}", v_sgr=f"{ANSI_BOLD}{blue}"))
        meta_bits: list[str] = [cheat.placement.label]
        if cheat.group:
            meta_bits.append(cheat.group)
        if cheat.models:
            meta_bits.append(f"{len(cheat.models)} models")
        if cheat.agent_interface.is_configured:
            meta_bits.append(cheat.agent_interface.summary_tag())
        if meta_bits:
            rows.append(_pad(f"{' ' * 11}{muted}{' · '.join(meta_bits)}{ANSI_RESET}", w))
        if state.host_warnings:
            warn_sgr = default_role_sgr("warn")
            rows.append(_kv("WARNING", state.host_warnings[0], v_sgr=warn_sgr))
    else:
        rows.append(_kv("Cheat Code", "(none · default stack)", v_sgr=muted))

    rows.append("")
    guard_txt = "warm GB10 cluster protected" if spec.safety.preserve_warm_cluster else "cluster swap permitted"
    rows.append(_kv("GUARD", guard_txt, v_sgr=ok if spec.safety.preserve_warm_cluster else red))
    if state.status_line:
        rows.append(_kv("STATUS", state.status_line, v_sgr=ok if state.booted else cream))
    if state.last_route:
        is_spark = "cluster-pack" in state.last_route or "memo" in state.last_route or "sparks-" in state.last_route
        route_line = f"{state.last_route}" + (f" · {state.last_compile}" if (is_spark and state.last_compile) else "")
        rows.append(_kv("LAST TURN", route_line, v_sgr=ok if is_spark else cream))

    while len(rows) < 24:
        rows.append("")
    return rows[:24]


def render_console_deck(state: ConsoleDeckState, box_w: int, *, now_ts: float | None = None) -> list[str]:
    """Render the 26-row outer `機 TANUKURA TENSOR SYSTEM` Bento box (left of `選 MENU`)."""
    inner_w = max(12, int(box_w) - 4)
    if inner_w >= 76:
        dev_w = 42
        gap = 2
        info_w = inner_w - dev_w - gap
        dev_rows = _build_device_canvas(state, dev_w, now_ts=now_ts)
        info_rows = _build_recipe_panel(state, info_w)
        body = [f"{_pad(d, dev_w)}{' ' * gap}{_pad(i, info_w)}" for d, i in zip(dev_rows, info_rows, strict=True)]
    else:
        body = _build_device_canvas(state, inner_w, now_ts=now_ts)
    title = f"TANUKURA TENSOR SYSTEM · {state.inserted.name}" if state.inserted is not None else "TANUKURA TENSOR SYSTEM"
    return _bento_box("機", title, body, box_w, active=state.booted)


def render_console_menu(state: ConsoleDeckState, box_w: int) -> list[str]:
    """Render the 26-row outer `選 MENU` Bento box (top-right alongside `TANUKURA TENSOR SYSTEM`)."""
    inner_w = max(12, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")
    menu_active = state.focused and state.focus_zone == "menu"

    def _head(text: str) -> str:
        return _pad(f"{ANSI_BOLD}{red}{text}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w)

    body: list[str] = []
    if state.menu_view == "cartridges":
        body.append(_head("CARTRIDGES"))
        body.append(_pad(f"{muted}select to load into deck{ANSI_RESET}", inner_w))
        body.append("")
        carts = state.library.list()
        visible_slots = 19
        if state.cart_index < state.cart_scroll:
            state.cart_scroll = state.cart_index
        elif state.cart_index >= state.cart_scroll + visible_slots:
            state.cart_scroll = state.cart_index - visible_slots + 1

        entries: list[tuple[str, str, str]] = []
        for spec in carts:
            tag = _WORKFLOW_TAG.get(spec.workflow, "??")
            seated = " *" if (state.inserted and state.inserted.cart_id == spec.cart_id) else ""
            entries.append((spec.shell_hex, f"{spec.name}{seated}", f"[{tag}]"))
        entries.append(("", "◀ BACK", ""))

        window = entries[state.cart_scroll : state.cart_scroll + visible_slots]
        for offset, (s_hex, label, tag) in enumerate(window):
            idx = state.cart_scroll + offset
            selected = idx == state.cart_index
            ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
            dot = f"{fg_hex(s_hex)}■{ANSI_RESET} " if s_hex else ""
            txt_sgr = f"{ANSI_BOLD}{cream}" if selected else cream
            tag_str = f" {muted}{tag}{ANSI_RESET}" if tag else ""
            body.append(_pad(f"{ptr} {dot}{txt_sgr}{label}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{tag_str}", inner_w))
    else:
        body.append(_head("DECK MENU"))
        body.append(_pad(f"{muted}←/→ or [/] cycle · Enter open{ANSI_RESET}", inner_w))
        for idx, (_aid, label, enabled) in enumerate(state.main_items()):
            selected = idx == state.main_index and menu_active
            if not enabled:
                ptr = f"{muted}·{ANSI_RESET}" if idx == state.main_index else " "
                body.append(_pad(f"{ptr} {muted}{label}{ANSI_RESET}", inner_w))
            elif selected or (idx == state.main_index and not state.focused):
                body.append(
                    _pad(
                        f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {ANSI_BOLD}{cream}{label}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}",
                        inner_w,
                    )
                )
            else:
                body.append(_pad(f"  {cream}{label}{ANSI_RESET}", inner_w))
        body.append("")
        body.append(_head("SEATED CART"))
        if state.inserted is not None:
            s_sgr = fg_hex(state.inserted.shell_hex)
            tag = _WORKFLOW_TAG.get(state.inserted.workflow, "??")
            body.append(_pad(f"{s_sgr}■{ANSI_RESET} {cream}{state.inserted.name}{ANSI_RESET} {muted}[{tag}]{ANSI_RESET}", inner_w))
            app_lbl = f" · {state.inserted.application_label}" if state.inserted.application else ""
            body.append(_pad(f"  {muted}{state.inserted.workflow_label}{app_lbl}{ANSI_RESET}", inner_w))
            body.append("")
            body.append(_head("ROM GENIE"))
            cheat = state.inserted.active_cheat
            if cheat is not None:
                body.append(_pad(f"  {ANSI_BOLD}{blue}{cheat.code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
                body.append(_pad(f"  {cream}{cheat.name}{ANSI_RESET}", inner_w))
                if cheat.group:
                    body.append(_pad(f"  {muted}[{cheat.group}]{ANSI_RESET}", inner_w))
            else:
                body.append(_pad(f"  {muted}(no cheat codes){ANSI_RESET}", inner_w))
        else:
            body.append(_pad(f"  {muted}(empty bay){ANSI_RESET}", inner_w))

    while len(body) < 24:
        body.append("")
    body = body[:24]

    title = "MENU · FOCUS" if menu_active else "MENU"
    return _bento_box("選", title, body, box_w, active=menu_active)


def _wrap_group_pills(
    pills: Sequence[tuple[str, int]],
    inner_w: int,
    *,
    prefix_styled: str,
    prefix_w: int,
) -> list[str]:
    """Wrap category group pills onto continuation lines so every group is visible."""
    if not pills:
        return [_pad(prefix_styled, inner_w)]
    cont_indent = " " * prefix_w
    sep = "  "
    sep_w = 2
    lines: list[str] = []
    cur_parts: list[str] = []
    cur_w = prefix_w
    for styled, pw in pills:
        needed = pw if not cur_parts else (sep_w + pw)
        if cur_parts and cur_w + needed > inner_w:
            lead = prefix_styled if not lines else cont_indent
            lines.append(_pad(f"{lead}{sep.join(cur_parts)}", inner_w))
            cur_parts = [styled]
            cur_w = prefix_w + pw
        else:
            cur_parts.append(styled)
            cur_w += needed
    if cur_parts:
        lead = prefix_styled if not lines else cont_indent
        lines.append(_pad(f"{lead}{sep.join(cur_parts)}", inner_w))
    return lines


def render_cheat_browser(state: ConsoleDeckState, box_w: int, *, max_body_rows: int = 16) -> list[str]:
    """Render the searchable, grouped `秘 ROM GENIE · CHEAT CODES` Bento directly below the console."""
    inner_w = max(24, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")
    ok = default_role_sgr("ok")
    cheats_active = state.focused and state.focus_zone == "cheats"

    body: list[str] = []

    if state.inserted is None:
        body.extend(
            [
                _pad(f"{muted}Insert a cartridge above to browse, search, or hot-swap ROM Genie Cheat Codes.{ANSI_RESET}", inner_w),
                _pad(f"{muted}Applications like {cream}COMFYUI{muted} and {cream}FORMA{muted} load grouped templates & local API/MCP contracts.{ANSI_RESET}", inner_w),
            ]
        )
        return _bento_box("秘", "ROM GENIE · CHEAT CODES", body, box_w, active=False)

    spec = state.inserted
    all_codes = spec.cheat_codes
    groups = state.available_cheat_groups()
    if state.cheat_group not in groups:
        state.cheat_group = "ALL"

    # Row 1: Search bar
    caret = f"{red}█{ANSI_RESET}" if (cheats_active and state.cheat_search_active) else ""
    q_display = f"{ANSI_BOLD}{cream}{state.cheat_search}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{caret}" if (state.cheat_search or caret) else f"{muted}press / to search {len(all_codes)} cheat codes...{ANSI_RESET}"
    search_lbl = f"{ANSI_BOLD}{red}SEARCH{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if state.cheat_search_active else f"{muted}SEARCH{ANSI_RESET}"
    body.append(_pad(f"{search_lbl}  [ {q_display} ]", inner_w))

    # Row 2+: Category groups pill strip (wrapped cleanly so every group is visible)
    warn = default_role_sgr("warn")
    fav_total = sum(1 for c in all_codes if c.favorite)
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
        if grp == state.cheat_group:
            pill_sgr = warn if grp == "FAVS" else blue
            pills.append((f"{ANSI_BOLD}{pill_sgr}[{lbl}]{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", visual_cell_width(f"[{lbl}]")))
        else:
            pill_sgr = warn if grp == "FAVS" else muted
            pills.append((f"{pill_sgr}{lbl}{ANSI_RESET}", visual_cell_width(lbl)))
    group_lines = _wrap_group_pills(pills, inner_w, prefix_styled=f"{muted}GROUPS{ANSI_RESET}  ", prefix_w=8)
    body.extend(group_lines)
    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))

    # Rows 3+: Filtered Cheat Codes list (aligned columns: CODE, GROUP, NAME, deps)
    filtered = state.filtered_cheats()
    total_selectable = len(filtered) + 2  # + NEW CHEAT CODE, + BACK TO MENU
    state.cheat_index = max(0, min(state.cheat_index, max(0, total_selectable - 1)))

    list_rows_budget = max(4, max_body_rows - 4 - len(group_lines))
    if state.cheat_index < state.cheat_scroll:
        state.cheat_scroll = state.cheat_index
    elif state.cheat_index >= state.cheat_scroll + list_rows_budget:
        state.cheat_scroll = state.cheat_index - list_rows_budget + 1

    max_grp_w = max((visual_cell_width(f"[{c.group}]") for c in all_codes), default=9)
    grp_w = min(18 if inner_w >= 72 else 12, max(10, max_grp_w))
    dep_w = 14 if inner_w >= 80 else 0
    name_w = max(12, inner_w - (5 + 9 + 2 + grp_w + 2 + (2 + dep_w if dep_w else 0)))

    def _clip(txt: str, width: int) -> str:
        vw = visual_cell_width(txt)
        if vw > width:
            txt = truncate_ansi_cells(txt, max(1, width - 1)) + "…"
            vw = visual_cell_width(txt)
        return txt + " " * max(0, width - vw)

    active_code = spec.active_cheat_code
    entries: list[tuple[str, str]] = []
    for cheat in filtered:
        is_active = cheat.code == active_code
        if cheat.favorite and is_active:
            marks = f"{ANSI_BOLD}{warn}★{ANSI_NORMAL_INTENSITY}{ok}▶{ANSI_RESET}"
        elif cheat.favorite:
            marks = f"{ANSI_BOLD}{warn}★{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
        elif is_active:
            marks = f"{ok}▶{ANSI_RESET} "
        else:
            marks = f"{muted}·{ANSI_RESET} "
        grp_tag = f"{muted}{_clip(f'[{cheat.group}]', grp_w)}{ANSI_RESET}"
        name_txt = f"{cream}{_clip(cheat.name, name_w)}{ANSI_RESET}"
        dep_part = ""
        if dep_w:
            dep_bits: list[str] = []
            if cheat.models:
                dep_bits.append(f"{len(cheat.models)}m")
            if cheat.custom_nodes:
                dep_bits.append(f"{len(cheat.custom_nodes)}cn")
            if cheat.agent_interface.api_base:
                dep_bits.append("API")
            if cheat.agent_interface.mcp_command:
                dep_bits.append("MCP")
            dep_part = f"  {muted}{_clip(' '.join(dep_bits) or '—', dep_w)}{ANSI_RESET}"
        entries.append((cheat.code, f"{marks} {ANSI_BOLD}{blue}{cheat.code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  {grp_tag}  {name_txt}{dep_part}"))

    if state.cheat_creating:
        new_lbl = f"{ANSI_BOLD}{ok}+ NEW CHEAT NAME:{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {ANSI_BOLD}{cream}{state.cheat_draft_name}{red}█{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {muted}(Enter mints XXXX-XXXX){ANSI_RESET}"
    else:
        new_lbl = f"{cream}[ + NEW CHEAT CODE ]{ANSI_RESET} {muted}mint unique XXXX-XXXX code for {spec.name}{ANSI_RESET}"
    entries.append(("__new__", new_lbl))
    entries.append(("__back__", f"{muted}◀ BACK TO MENU{ANSI_RESET}"))

    if not filtered and state.cheat_search:
        body.append(_pad(f"  {muted}No cheat codes match '{state.cheat_search}'{ANSI_RESET}", inner_w))

    window = entries[state.cheat_scroll : state.cheat_scroll + list_rows_budget]
    for offset, (_cid, row_txt) in enumerate(window):
        idx = state.cheat_scroll + offset
        selected = cheats_active and idx == state.cheat_index
        ptr = f"{ANSI_BOLD}{red}▸{ANSI_NORMAL_INTENSITY}{ANSI_RESET}" if selected else " "
        body.append(_pad(f"{ptr} {row_txt}", inner_w))

    # Footer detail line showing active/selected cheat's local API/MCP + hot-swap hint
    sel_cheat = filtered[state.cheat_index] if (0 <= state.cheat_index < len(filtered)) else spec.active_cheat
    if state.cheat_status:
        body.append(_pad(f"{ok}{state.cheat_status}{ANSI_RESET}", inner_w))
    elif sel_cheat is not None:
        api_hint = sel_cheat.agent_interface.summary_tag() if sel_cheat.agent_interface.is_configured else ""
        swap_hint = "Enter hot-swaps live" if state.booted else "Enter arms for BOOT"
        detail = f"{muted}←/→ group · / search · {swap_hint}" + (f" · {api_hint}" if api_hint else "") + ANSI_RESET
        body.append(_pad(detail, inner_w))

    title = (
        f"ROM GENIE · CHEAT CODES ({len(filtered)}/{len(all_codes)}) · FOCUS"
        if cheats_active
        else f"ROM GENIE · CHEAT CODES ({len(filtered)}/{len(all_codes)})"
    )
    return _bento_box("秘", title, body, box_w, active=cheats_active)


def _callout_marquee(text: str, width: int, now_ts: float | None) -> tuple[str, bool]:
    """Return ``(fitted_plain_text, did_scroll)``; smoothly scrolls ``text`` when wider than ``width``."""
    w = max(1, int(width))
    if visual_cell_width(text) <= w:
        return text, False
    # Break into individual characters with cell widths so wide CJK/emoji cells never split.
    chars = list(text)
    widths = [max(1, visual_cell_width(ch)) for ch in chars]
    total_cells = sum(widths)
    overflow = max(1, total_cells - w)
    lead_pause = 1.4
    tail_pause = 1.2
    speed_cps = 10.0
    scroll_dur = overflow / speed_cps
    cycle = lead_pause + scroll_dur + tail_pause
    t = (float(now_ts) if now_ts is not None else time.monotonic()) % cycle
    if t <= lead_pause:
        offset_cells = 0
    elif t >= lead_pause + scroll_dur:
        offset_cells = overflow
    else:
        offset_cells = int(round((t - lead_pause) * speed_cps))
    # Advance past ``offset_cells`` cells, then take up to ``w`` cells.
    skipped = 0
    start_idx = 0
    while start_idx < len(chars) and skipped < offset_cells:
        skipped += widths[start_idx]
        start_idx += 1
    out: list[str] = []
    used = 0
    for idx in range(start_idx, len(chars)):
        cw = widths[idx]
        if used + cw > w:
            break
        out.append(chars[idx])
        used += cw
    return "".join(out), True


def render_active_cart_callout(
    state: ConsoleDeckState | None,
    box_w: int,
    *,
    now_ts: float | None = None,
) -> list[str]:
    """2-line callout Bento shown at the very top of the `TENSOR` tab; line 2 scrolls when overflowing."""
    inner_w = max(12, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")

    if state is None or state.inserted is None:
        row1 = _pad(
            f"{muted}○ NO CARTRIDGE SEATED  ·  press {cream}alt+t{muted} then {cream}Tab{muted} to open {cream}TTS{muted} and load a cartridge{ANSI_RESET}",
            inner_w,
        )
        row2 = _pad(f"{muted}ROM GENIE  ·  insert a cartridge to inspect cheat codes, placement & host audit{ANSI_RESET}", inner_w)
        return _bento_box("機", "ACTIVE CARTRIDGE · ROM GENIE", [row1, row2], box_w, active=False)

    spec = state.inserted
    s_sgr = fg_hex(spec.shell_hex)
    tag = _WORKFLOW_TAG.get(spec.workflow, "??")
    led_sgr = fg_hex(DEVICE_LED_HEX.get(state.led_state, DEVICE_LED_HEX["off"]))
    led_lbl = _LED_LABELS.get(state.led_state, "OFF")
    led_glyph = "◉" if state.led_state != "off" else "○"

    # Line 1: Cartridge title, topology tag, live LED, and primary API endpoint.
    api_ep = ""
    if spec.workflow == "3-tier-hybrid" and spec.router.bridge_endpoint:
        api_ep = spec.router.bridge_endpoint
    elif spec.roles and spec.roles[0].endpoint:
        api_ep = spec.roles[0].endpoint
    api_part = f"  {muted}· API {api_ep}{ANSI_RESET}" if api_ep else ""
    row1 = _pad(
        f"{s_sgr}■{ANSI_RESET} {ANSI_BOLD}{cream}{spec.name}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
        f"{muted}[{tag}]{ANSI_RESET}  "
        f"{ANSI_BOLD}{led_sgr}{led_glyph} {led_lbl}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        f"{api_part}",
        inner_w,
    )

    # Line 2: ROM Genie active cheat code, placement, and full warnings / agent interface (marquee-scrolls if wide!).
    cheat = spec.active_cheat
    if cheat is not None:
        tail_plain = ""
        tail_styled = ""
        has_warns = bool(state.host_warnings)
        if has_warns:
            warn_sgr = default_role_sgr("warn")
            joined_warns = " · ".join(state.host_warnings)
            tail_plain = f"  {joined_warns}"
            tail_styled = f"  {warn_sgr}{joined_warns}{ANSI_RESET}"
        elif cheat.agent_interface.is_configured:
            iface_tag = cheat.agent_interface.summary_tag()
            tail_plain = f" · {iface_tag}"
            tail_styled = f" {muted}· {iface_tag}{ANSI_RESET}"

        plain_line2 = f"ROM GENIE {cheat.code} {cheat.name} [{cheat.placement.label}]{tail_plain}"
        if visual_cell_width(plain_line2) <= inner_w:
            row2 = _pad(
                f"{ANSI_BOLD}{red}ROM GENIE{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                f"{ANSI_BOLD}{blue}{cheat.code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                f"{cream}{cheat.name}{ANSI_RESET} "
                f"{muted}[{cheat.placement.label}]{ANSI_RESET}"
                f"{tail_styled}",
                inner_w,
            )
        else:
            scrolled, _ = _callout_marquee(plain_line2, inner_w, now_ts)
            scroll_sgr = default_role_sgr("warn") if has_warns else cream
            row2 = _pad(f"{scroll_sgr}{scrolled}{ANSI_RESET}", inner_w)
    else:
        if state.host_warnings:
            warn_sgr = default_role_sgr("warn")
            plain_w = "ROM GENIE (no cheat code)  " + " · ".join(state.host_warnings)
            scrolled, _ = _callout_marquee(plain_w, inner_w, now_ts)
            row2 = _pad(f"{warn_sgr}{scrolled}{ANSI_RESET}", inner_w)
        else:
            row2 = _pad(f"{muted}ROM GENIE (no cheat code){ANSI_RESET}", inner_w)

    return _bento_box("機", "ACTIVE CARTRIDGE · ROM GENIE", [row1, row2], box_w, active=state.booted)


def _fmt_dl_bytes(n: int) -> str:
    val = float(max(0, int(n)))
    if val >= 1024**3:
        return f"{val / (1024**3):.2f} GB"
    if val >= 1024**2:
        return f"{val / (1024**2):.1f} MB"
    if val >= 1024:
        return f"{val / 1024:.0f} KB"
    return f"{int(val)} B"


def _fmt_dl_eta(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    sec = int(round(seconds))
    mins, rem = divmod(sec, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs:d}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


def _progress_bar(pct: float, bar_w: int, fill_sgr: str, track_sgr: str) -> str:
    w = max(8, int(bar_w))
    clamped = max(0.0, min(100.0, float(pct)))
    filled = int(round((clamped / 100.0) * w))
    return f"{fill_sgr}{'█' * filled}{track_sgr}{'░' * (w - filled)}{ANSI_RESET}"


def render_model_download_bento(
    job: ModelDownloadJob,
    box_w: int,
    *,
    active: bool = True,
) -> list[str]:
    """Render the interactive Model Manifest Prompt & Live Download Workflow (`%`, Pause/Resume, Cancel)."""
    inner_w = max(24, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")
    ok = default_role_sgr("ok")
    warn = default_role_sgr("warn")
    crit = default_role_sgr("crit")

    snap = job.snapshot()
    stage = str(snap["stage"])
    files = snap["files"]
    overall_pct = float(snap["overall_percent"])
    file_pct = float(snap["file_percent"])
    speed_mb = float(snap["speed_mb_s"])
    eta_s = snap["eta_seconds"]
    active_file = snap["active_file"]
    done_dl = int(snap["done_dl_files"])
    total_dl = int(snap["total_dl_files"])
    ready_n = int(snap["ready_total"])
    missing_n = int(snap["missing_total"])
    vault_label = job.plan.vault_root or r"F:\MODELS"

    body: list[str] = []

    if stage == "confirm":
        req_gb = job.plan.required_download_gb
        req_str = f"~{req_gb:.2f} GB" if req_gb > 0 else "size fetched from HF"
        body.append(
            _pad(
                f"{ANSI_BOLD}{warn}⚠ MISSING TENSORS DETECTED{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  "
                f"{ANSI_BOLD}{blue}{job.cheat_code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET} {cream}{job.cheat_name}{ANSI_RESET}  "
                f"{muted}({ready_n}/{len(files)} ready · {missing_n} missing · {req_str}){ANSI_RESET}",
                inner_w,
            )
        )
        vault_line = (
            f"{ok}✓ FITS{ANSI_RESET} {muted}in {cream}{vault_label}{muted} "
            f"({job.plan.vault_free_gb:.1f} GB free · +{job.plan.headroom_gb:.0f} GB safety buffer · cipher-crest SHA-256){ANSI_RESET}"
        )
        body.append(_pad(vault_line, inner_w))
    elif stage == "insufficient_space":
        body.append(
            _pad(
                f"{ANSI_BOLD}{crit}⚠ INSUFFICIENT DISK SPACE{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  "
                f"{cream}{job.plan.summary}{ANSI_RESET}",
                inner_w,
            )
        )
    elif stage in ("queued", "downloading", "paused", "verifying"):
        bar_w = max(14, min(36, inner_w // 3))
        if stage == "paused":
            bar_sgr = warn
            state_lbl = f"{ANSI_BOLD}{warn}⏸ PAUSED{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        elif stage == "verifying":
            bar_sgr = blue
            state_lbl = f"{ANSI_BOLD}{blue}⛨ VERIFYING SHA-256{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        else:
            bar_sgr = ok
            state_lbl = f"{ANSI_BOLD}{ok}⬇ DOWNLOADING{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"

        cur_name = active_file.dep.rel_path if active_file is not None else job.cheat_name
        file_bar = _progress_bar(file_pct, bar_w, bar_sgr, muted)
        if active_file is not None and active_file.bytes_total > 0:
            bytes_part = f"{_fmt_dl_bytes(active_file.bytes_done)} / {_fmt_dl_bytes(active_file.bytes_total)}"
        elif active_file is not None and active_file.bytes_done > 0:
            bytes_part = _fmt_dl_bytes(active_file.bytes_done)
        else:
            bytes_part = "connecting…"
        spd_part = f" · {speed_mb:.1f} MB/s · ETA {_fmt_dl_eta(eta_s)}" if (stage == "downloading" and speed_mb > 0.05) else ""
        body.append(_pad(f"{state_lbl}  {cream}{cur_name}{ANSI_RESET}", inner_w))
        body.append(
            _pad(
                f"{muted}FILE  {ANSI_RESET}[{file_bar}] {ANSI_BOLD}{cream}{file_pct:5.1f}%{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                f"{muted}· {bytes_part}{spd_part}{ANSI_RESET}",
                inner_w,
            )
        )
        tot_bar = _progress_bar(overall_pct, bar_w, blue if stage != "paused" else warn, muted)
        cur_num = min(total_dl, done_dl + (1 if stage in ("downloading", "paused", "verifying") else 0))
        body.append(
            _pad(
                f"{muted}TOTAL {ANSI_RESET}[{tot_bar}] {ANSI_BOLD}{cream}{overall_pct:5.1f}%{ANSI_NORMAL_INTENSITY}{ANSI_RESET} "
                f"{muted}· file {cur_num}/{max(1, total_dl)} · vault {vault_label}{ANSI_RESET}",
                inner_w,
            )
        )
    elif stage == "completed":
        body.append(_pad(f"{ANSI_BOLD}{ok}{snap['detail'] or '★ All manifest models verified & hard-linked'}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
    elif stage == "cancelled":
        body.append(_pad(f"{ANSI_BOLD}{warn}{snap['detail'] or '✕ Download cancelled'}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))
    else:
        body.append(_pad(f"{ANSI_BOLD}{crit}{snap['detail'] or '⚠ Download failed'}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}", inner_w))

    # Per-file manifest list (prioritize active / missing files when > 5)
    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))
    if len(files) <= 5:
        shown = list(files)
        omitted = 0
    else:
        prio = [f for f in files if not f.is_ready]
        rest = [f for f in files if f.is_ready]
        shown = (prio + rest)[:5]
        omitted = max(0, len(files) - len(shown))

    name_col_w = max(20, min(52, inner_w - 30))
    for fp in shown:
        if fp.is_ready:
            glyph, st_sgr = "✓", ok
            st_txt = fp.message or "linked"
        elif fp.status == "downloading":
            glyph, st_sgr = "⬇", blue
            st_txt = f"{fp.percent:5.1f}% ({_fmt_dl_bytes(fp.bytes_done)}/{_fmt_dl_bytes(fp.bytes_total)})" if fp.bytes_total > 0 else "downloading…"
        elif fp.status == "paused":
            glyph, st_sgr = "⏸", warn
            st_txt = f"paused at {fp.percent:5.1f}%"
        elif fp.status == "verifying":
            glyph, st_sgr = "⛨", blue
            st_txt = "verifying SHA-256…"
        elif fp.status in ("missing", "queued"):
            glyph, st_sgr = "○", warn
            sz_lbl = f"~{_fmt_dl_bytes(fp.bytes_total)} · " if fp.bytes_total > 0 else ""
            st_txt = f"{sz_lbl}{'queued' if fp.status == 'queued' else 'MISSING'}"
        else:
            glyph, st_sgr = "✕", crit
            st_txt = fp.message or fp.status

        rel = fp.dep.rel_path
        if visual_cell_width(rel) > name_col_w:
            rel = truncate_ansi_cells(rel, max(1, name_col_w - 1)) + "…"
        pad_gap = " " * max(1, name_col_w - visual_cell_width(rel) + 2)
        body.append(_pad(f"  {st_sgr}{glyph}{ANSI_RESET} {cream}{rel}{ANSI_RESET}{pad_gap}{st_sgr}{st_txt}{ANSI_RESET}", inner_w))
    if omitted > 0:
        body.append(_pad(f"  {muted}… +{omitted} more manifest model(s) ready{ANSI_RESET}", inner_w))

    # Interactive control bar
    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))
    if stage == "confirm":
        req_tag = f" (~{job.plan.required_download_gb:.2f} GB)" if job.plan.required_download_gb > 0 else ""
        ctrl = (
            f"{ANSI_BOLD}{red}▸{ANSI_RESET} {ANSI_BOLD}{ok}[Y] DOWNLOAD MISSING{req_tag}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}   "
            f"{muted}·   {cream}[N / Esc]{muted} SKIP FOR NOW{ANSI_RESET}"
        )
        title = f"MODEL MANIFEST · {job.cheat_code} · DOWNLOAD MISSING TENSORS?"
    elif stage == "paused":
        ctrl = (
            f"{ANSI_BOLD}{ok}[R / P / Space] RESUME{ANSI_NORMAL_INTENSITY}{ANSI_RESET}   "
            f"{muted}·   {ANSI_BOLD}{crit}[C / Esc] CANCEL & CLEAN{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        )
        title = f"MODEL DOWNLOAD · {job.cheat_code} · PAUSED ({overall_pct:.0f}%)"
    elif stage in ("queued", "downloading", "verifying"):
        ctrl = (
            f"{ANSI_BOLD}{warn}[P / Space] PAUSE{ANSI_NORMAL_INTENSITY}{ANSI_RESET}   "
            f"{muted}·   {ANSI_BOLD}{crit}[C / Esc] CANCEL{ANSI_NORMAL_INTENSITY}{ANSI_RESET}"
        )
        title = f"MODEL DOWNLOAD · {job.cheat_code} · {stage.upper()} ({overall_pct:.0f}%)"
    elif stage == "completed":
        ctrl = f"{ok}✓ Ready to run!{ANSI_RESET}   {muted}·   {cream}[Esc / X]{muted} DISMISS{ANSI_RESET}"
        title = f"MODEL DOWNLOAD · {job.cheat_code} · COMPLETE"
    elif stage in ("cancelled", "failed"):
        ctrl = (
            f"{ANSI_BOLD}{ok}[R] RETRY DOWNLOAD{ANSI_NORMAL_INTENSITY}{ANSI_RESET}   "
            f"{muted}·   {cream}[Esc / X]{muted} DISMISS{ANSI_RESET}"
        )
        title = f"MODEL DOWNLOAD · {job.cheat_code} · {stage.upper()}"
    else:
        ctrl = f"{warn}Free space on {vault_label} to download{ANSI_RESET}   {muted}·   {cream}[Esc / X]{muted} DISMISS{ANSI_RESET}"
        title = f"MODEL MANIFEST · {job.cheat_code} · LOW DISK SPACE"
    body.append(_pad(ctrl, inner_w))

    return _bento_box("下", title, body, box_w, active=active or stage in ("confirm", "downloading", "paused", "verifying"))


def render_output_viewer_bento(
    viewer: OutputViewerState,
    preview: BraillePreview | None,
    box_w: int,
    *,
    active: bool = True,
) -> list[str]:
    """Render the interactive `映 GENERATED OUTPUT VIEWER` Bento with Truecolor/Braille toggle & gallery."""
    inner_w = max(24, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    red = fg_hex(theme.primary)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")
    ok = default_role_sgr("ok")
    warn = default_role_sgr("warn")

    snap = viewer.snapshot()
    cur: GeneratedOutput | None = snap["current"]
    idx = int(snap["index"])
    cnt = int(snap["count"])
    mode = str(snap["render_mode"]).upper()
    notice = str(snap["notice"] or "")

    body: list[str] = []
    if cur is None:
        body.append(_pad(f"{muted}No generated outputs yet.{ANSI_RESET}", inner_w))
        return _bento_box("映", "GENERATED OUTPUT VIEWER", body, box_w, active=active)

    if preview is not None and preview.lines:
        art_w = preview.cols
        left_pad = " " * max(0, (inner_w - art_w) // 2)
        for a_ln in preview.lines:
            body.append(_pad(f"{left_pad}{a_ln}", inner_w))
    else:
        body.append(_pad(f"{warn}Preview image could not be decoded — press [O] to open {cur.filename}{ANSI_RESET}", inner_w))

    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))

    # Metadata header line: code, filename, resolution, seed, steps/cfg, elapsed
    meta_bits: list[str] = []
    if cur.width > 0 and cur.height > 0:
        meta_bits.append(f"{cur.width}×{cur.height}")
    if cur.seed >= 0:
        meta_bits.append(f"seed {cur.seed}")
    if cur.steps > 0:
        cfg_part = f" · cfg {cur.cfg:g}" if cur.cfg > 0 else ""
        meta_bits.append(f"{cur.steps} steps{cfg_part}")
    if cur.elapsed_s > 0:
        meta_bits.append(f"{cur.elapsed_s:.1f}s")
    if cur.model_name:
        meta_bits.append(cur.model_name)

    code_prefix = f"{ANSI_BOLD}{blue}{cur.cheat_code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  " if cur.cheat_code else ""
    meta_str = f"  {muted}{' · '.join(meta_bits)}{ANSI_RESET}" if meta_bits else ""
    body.append(_pad(f"{code_prefix}{ANSI_BOLD}{cream}{cur.filename}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}{meta_str}", inner_w))

    if cur.prompt:
        p_txt = cur.prompt.strip().replace("\n", " ")
        cap = max(20, inner_w - 8)
        if len(p_txt) > cap:
            p_txt = p_txt[: cap - 1] + "…"
        body.append(_pad(f"{muted}PROMPT {cream}{p_txt}{ANSI_RESET}", inner_w))

    if cur.file_path:
        body.append(_pad(f"{muted}PATH   {cur.file_path}{ANSI_RESET}", inner_w))

    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))
    gal_ctrl = f"{cream}[← / →]{muted} GALLERY ({idx + 1}/{cnt})   ·   " if cnt > 1 else ""
    mode_lbl = "TRUECOLOR ▀" if mode == "TRUECOLOR" else "BRAILLE 3-PT"
    note_tail = f"   {ok}{notice}{ANSI_RESET}" if notice else ""
    ctrl = (
        f"{ANSI_BOLD}{red}▸{ANSI_RESET} {gal_ctrl}"
        f"{ANSI_BOLD}{blue}[M]{ANSI_NORMAL_INTENSITY} {cream}{mode_lbl}{ANSI_RESET}   {muted}·   "
        f"{ANSI_BOLD}{ok}[O]{ANSI_NORMAL_INTENSITY} {cream}OPEN FULL-RES{ANSI_RESET}   {muted}·   "
        f"{cream}[Esc / X]{muted} CLOSE{ANSI_RESET}{note_tail}"
    )
    body.append(_pad(ctrl, inner_w))

    gal_tag = f" ({idx + 1}/{cnt})" if cnt > 1 else ""
    title = f"GENERATED OUTPUT VIEWER{gal_tag} · {mode_lbl}"
    return _bento_box("映", title, body, box_w, active=active)


def render_template_preview_bento(
    cheat: CheatCode,
    preview: BraillePreview,
    box_w: int,
) -> list[str]:
    """Render a large `画 TEMPLATE PREVIEW` Bento with centered 3-point triangulated Braille art and info below."""
    inner_w = max(20, int(box_w) - 4)
    theme = get_active_theme()
    cream = fg_hex(theme.cream)
    blue = fg_hex(_CHEAT_BLUE_HEX)
    muted = default_role_sgr("muted")

    art_w = preview.cols
    left_pad = " " * max(0, (inner_w - art_w) // 2)
    body: list[str] = [_pad(f"{left_pad}{a_ln}", inner_w) for a_ln in preview.lines]

    body.append(_pad(f"{muted}{'─' * inner_w}{ANSI_RESET}", inner_w))

    sz = f" · ~{cheat.size_gb:.1f} GB" if cheat.size_gb > 0 else ""
    body.append(
        _pad(
            f"{ANSI_BOLD}{blue}{cheat.code}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  "
            f"{ANSI_BOLD}{cream}{cheat.name}{ANSI_NORMAL_INTENSITY}{ANSI_RESET}  "
            f"{muted}[{cheat.group}]{sz} · {cheat.placement.label}{ANSI_RESET}",
            inner_w,
        )
    )
    if cheat.primary_model_alias:
        extra = f" (+{len(cheat.models) - 1})" if len(cheat.models) > 1 else ""
        body.append(_pad(f"{muted}MODEL  {cream}{cheat.primary_model_alias}{extra}{ANSI_RESET}", inner_w))
    if cheat.description:
        desc = cheat.description.strip()
        cap = max(20, inner_w)
        if len(desc) <= cap:
            body.append(_pad(f"{muted}{desc}{ANSI_RESET}", inner_w))
        else:
            split = desc.rfind(" ", 0, cap)
            if split < cap // 2:
                split = cap
            body.append(_pad(f"{muted}{desc[:split].strip()}{ANSI_RESET}", inner_w))
            rest = desc[split:].strip()
            if rest:
                body.append(_pad(f"{muted}{rest[:cap]}{ANSI_RESET}", inner_w))

    return _bento_box("画", f"TEMPLATE PREVIEW · {cheat.code}", body, box_w, active=False)


class TtsPanel:
    """Dedicated `TTS` (`TANUKURA TENSOR SYSTEM`) drawer tab floating over the continuous Wagara canvas.

    Hosts:
    - Top-left: `機 TANUKURA TENSOR SYSTEM` (Cartridge + permanent ROM Genie + Console + stack readout)
    - Top-right: `選 MENU`
    - Bottom: `秘 ROM GENIE · CHEAT CODES` (searchable, grouped, hot-swappable Cheat Code browser)
    - Under ROM Genie: `画 TEMPLATE PREVIEW` (3-point color-triangulated Braille image when available)
    """

    def __init__(
        self,
        deck: ConsoleDeckState | None = None,
        *,
        preview_provider: Callable[[CartridgeSpec, CheatCode, int, int], BraillePreview | None] | None = None,
        output_preview_provider: Callable[[GeneratedOutput, int, int, str], BraillePreview | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.deck = deck if deck is not None else ConsoleDeckState(clock=clock)
        self._preview_provider = preview_provider
        self._output_preview_provider = output_preview_provider
        self._clock = clock

    @property
    def focused(self) -> bool:
        return self.deck.focused

    @focused.setter
    def focused(self, value: bool) -> None:
        self.deck.focused = bool(value)

    def handle_key(self, key: str, data: str = "") -> str | None:
        return self.deck.handle_key(key, data)

    def render(self, width: int, height: int) -> list[str]:
        return self.render_at(width, height, origin=None)

    def render_at(self, width: int, height: int, origin: tuple[int, int] | None = None) -> list[str]:
        from tanukura_tui.compute_view import (
            BENTO_MAX_OUTER_WIDTH,
            LEGEND_GAP_COLS,
            LEGEND_MIN_SIDE_BY_SIDE_WIDTH,
            LEGEND_OUTER_WIDTH,
        )
        from tanukura_tui.ui import get_bento_gap_cols, get_bento_gap_rows, get_bento_spacing

        w = max(8, int(width))
        h = max(3, int(height))
        now = float(self._clock())

        side_menu = w >= LEGEND_MIN_SIDE_BY_SIDE_WIDTH and h >= 14
        gap_cols = min(get_bento_gap_cols(), max(1, w - LEGEND_OUTER_WIDTH - 26)) if side_menu else LEGEND_GAP_COLS
        if side_menu:
            menu_w = LEGEND_OUTER_WIDTH
            avail_main = max(24, w - menu_w - gap_cols - 2)
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pair_w = box_w + gap_cols + menu_w
            pad_left = max(1, (w - pair_w) // 2)
            menu_x = pad_left + box_w + gap_cols
            cheat_w = pair_w
        else:
            menu_w = 0
            avail_main = max(8, w - 2) if (origin is not None and w >= 24) else w
            box_w = min(avail_main, BENTO_MAX_OUTER_WIDTH)
            pad_left = max(0, (w - box_w) // 2)
            menu_x = 0
            cheat_w = box_w

        deck_box = render_console_deck(self.deck, box_w, now_ts=now)
        menu_box = render_console_menu(self.deck, menu_w if side_menu else box_w)

        top_push = 1 if h >= 6 else 0
        gap = 1 if get_bento_spacing() in ("compact", "normal") else max(1, get_bento_gap_rows(h))
        top_block_h = len(deck_box) if side_menu else (len(deck_box) + gap + len(menu_box))

        # Interactive Model Manifest Prompt / Live Download Workflow Bento (shown on ROM load or active download!)
        dl_box: list[str] = []
        if self.deck.download_job is not None:
            dl_box = render_model_download_bento(self.deck.download_job, cheat_w, active=self.deck.focused)
        dl_reserve = (len(dl_box) + gap) if dl_box else 0

        # Interactive Generated Output Viewer Bento (auto-opens when ComfyUI generates an image!)
        viewer_box: list[str] = []
        if self.deck.output_viewer.visible and self.deck.output_viewer.current() is not None:
            cur_out = self.deck.output_viewer.current()
            out_prev: BraillePreview | None = None
            if cur_out is not None and self._output_preview_provider is not None:
                v_cols = min(88, max(36, cheat_w - 6))
                v_rows = 28
                try:
                    out_prev = self._output_preview_provider(cur_out, v_cols, v_rows, self.deck.output_viewer.render_mode)
                except Exception:  # noqa: BLE001
                    out_prev = None
            viewer_box = render_output_viewer_bento(self.deck.output_viewer, out_prev, cheat_w, active=self.deck.focused)
        viewer_reserve = (len(viewer_box) + gap) if viewer_box else 0
        mid_reserve = dl_reserve + viewer_reserve

        # Resolve optional 3-point triangulated Braille preview for the highlighted/active Cheat Code
        preview_box: list[str] = []
        if not viewer_box and self._preview_provider is not None and self.deck.inserted is not None:
            spec = self.deck.inserted
            filtered = self.deck.filtered_cheats()
            if self.deck.focus_zone == "cheats" and 0 <= self.deck.cheat_index < len(filtered):
                preview_cheat = filtered[self.deck.cheat_index]
            else:
                preview_cheat = spec.active_cheat
            if preview_cheat is not None:
                art_cols = min(84, max(32, cheat_w - 6))
                art_rows = 26
                try:
                    prev = self._preview_provider(spec, preview_cheat, art_cols, art_rows)
                except Exception:  # noqa: BLE001
                    prev = None
                if prev is not None and prev.lines:
                    preview_box = render_template_preview_bento(preview_cheat, prev, cheat_w)

        preview_reserve = (len(preview_box) + gap) if preview_box else 0
        remaining_h = max(10, h - top_push - top_block_h - mid_reserve - gap - 2) if preview_box else max(8, h - top_push - top_block_h - mid_reserve - gap - 2)
        cheat_box = render_cheat_browser(self.deck, cheat_w, max_body_rows=min(12 if (preview_box or viewer_box) else 18, remaining_h))

        total_rows = max(h, top_push + top_block_h + mid_reserve + gap + len(cheat_box) + preview_reserve)
        spacer = " " * w
        left_margin = " " * pad_left
        mid_gap = " " * gap_cols
        protected: list[tuple[int, int, int, int]] = []

        lines: list[str] = [spacer] * total_rows

        # Paint top TTS console + MENU
        for i, d_line in enumerate(deck_box):
            r = top_push + i
            if side_menu:
                m_line = menu_box[i] if i < len(menu_box) else (" " * menu_w)
                lines[r] = _pad(f"{left_margin}{d_line}{mid_gap}{m_line}", w)
            else:
                lines[r] = _pad(f"{left_margin}{d_line}", w)
        protected.append((pad_left, top_push, box_w, len(deck_box)))
        if side_menu:
            protected.append((menu_x, top_push, menu_w, len(menu_box)))
        else:
            menu_y0 = top_push + len(deck_box) + gap
            for i, m_line in enumerate(menu_box):
                lines[menu_y0 + i] = _pad(f"{left_margin}{m_line}", w)
            protected.append((pad_left, menu_y0, box_w, len(menu_box)))

        # Paint interactive Model Manifest Prompt / Live Download Bento directly beneath the Console Deck
        if dl_box:
            dl_y0 = top_push + top_block_h + gap
            for i, dl_line in enumerate(dl_box):
                if dl_y0 + i < len(lines):
                    lines[dl_y0 + i] = _pad(f"{left_margin}{dl_line}", w)
            protected.append((pad_left, dl_y0, cheat_w, len(dl_box)))

        # Paint interactive Generated Output Viewer Bento directly beneath Console / Download Bento
        if viewer_box:
            v_y0 = top_push + top_block_h + dl_reserve + gap
            for i, v_line in enumerate(viewer_box):
                if v_y0 + i < len(lines):
                    lines[v_y0 + i] = _pad(f"{left_margin}{v_line}", w)
            protected.append((pad_left, v_y0, cheat_w, len(viewer_box)))

        # Paint ROM GENIE · CHEAT CODES Bento
        cheat_y0 = top_push + top_block_h + mid_reserve + gap
        for i, c_line in enumerate(cheat_box):
            if cheat_y0 + i < len(lines):
                lines[cheat_y0 + i] = _pad(f"{left_margin}{c_line}", w)
        protected.append((pad_left, cheat_y0, cheat_w, len(cheat_box)))

        # Paint Braille Template Preview directly under ROM Genie when available
        if preview_box:
            prev_y0 = cheat_y0 + len(cheat_box) + gap
            for i, p_line in enumerate(preview_box):
                if prev_y0 + i < len(lines):
                    lines[prev_y0 + i] = _pad(f"{left_margin}{p_line}", w)
            protected.append((pad_left, prev_y0, cheat_w, len(preview_box)))

        if origin is not None:
            lines = apply_canvas_circle_pattern(
                lines,
                w,
                protected_rects=protected,
                now_ts=now,
                origin=origin,
            )
        return lines
