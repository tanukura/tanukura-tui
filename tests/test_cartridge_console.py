"""Regression locks for `tanukura.cartridge/v1`, `rom_genie`, `TtsPanel` (`TTS`), `TENSOR` callout, and `EmulatorPanel`."""

from __future__ import annotations

import json
import re

from tanukura_tui.cartridge import (
    DEVICE_LED_HEX,
    SCHEMA_VERSION,
    WORKFLOWS,
    CartridgeLibrary,
    builtin_easel_comfyui,
    builtin_forma_forge,
    builtin_samurai_katana,
    cartridge_from_toml,
    cartridge_to_toml,
)
from tanukura_tui.compute import ComputeDevice, ComputePanel, ComputeSample
from tanukura_tui.console_deck import (
    ACTIVE_CALLOUT_OFFSET_ROWS,
    ConsoleDeckState,
    TtsPanel,
)
from tanukura_tui.emulator_view import EmulatorPanel
from tanukura_tui.rom_genie import (
    COMFYUI_GROUPS,
    COMPUTE_PLACEMENTS,
    HostModelAudit,
    generate_cheat_hex_code,
    group_cheat_codes,
    parse_comfyui_workflow_json,
    placement_preset,
    search_cheat_codes,
)
from tanukura_tui.rom_genie_view import RomGeniePanel
from tanukura_tui.ui import visual_cell_width

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _strip(text: str) -> str:
    return _ANSI.sub("", text)


def test_samurai_katana_round_trips_through_cartridge_toml(tmp_path) -> None:
    """`tanukura.cartridge/v1` TOML serializes & reloads `SAMURAI-KATANA` + ROM Genie codes losslessly."""
    spec = builtin_samurai_katana()
    assert spec.name == "SAMURAI-KATANA"
    assert spec.workflow == "3-tier-hybrid"
    assert spec.application == ""
    assert spec.schema == SCHEMA_VERSION
    assert spec.role_by_name("compiler").model == "DeepSeek-V4.1-Flash-1017"
    assert spec.role_by_name("executor").model == "prism-ml/bonsai-27b"
    assert spec.safety.preserve_warm_cluster is True
    assert spec.active_cheat is not None

    raw = cartridge_to_toml(spec)
    assert 'schema = "tanukura.cartridge/v1"' in raw
    parsed = cartridge_from_toml(raw)
    assert parsed.name == spec.name
    assert parsed.workflow == spec.workflow
    assert parsed.application == spec.application
    assert parsed.roles == spec.roles
    assert parsed.router == spec.router
    assert parsed.compiler == spec.compiler
    assert parsed.safety == spec.safety
    assert parsed.cheat_codes == spec.cheat_codes
    assert parsed.active_cheat_code == spec.active_cheat_code

    # Library seeds SAMURAI-KATANA and loads custom blasted cartridges from disk.
    lib = CartridgeLibrary(tmp_path)
    assert (tmp_path / "samurai-katana.cart.toml").is_file()
    assert [c.name for c in lib.list()] == ["SAMURAI-KATANA"]


def test_tensor_tab_shows_compact_active_cart_callout_and_moves_bentos_up() -> None:
    """On `TENSOR`, the Console Deck moved to `TTS`; Bentos & Legend sit up top right under the 3-row callout."""
    now = [10.0]
    deck = ConsoleDeckState(CartridgeLibrary(), clock=lambda: now[0])
    deck.insert(builtin_easel_comfyui())
    panel = ComputePanel(clock=lambda: now[0], console_deck=deck)
    panel.push(
        ComputeSample(
            devices=(ComputeDevice("NVIDIA GeForce RTX 5060 Ti", sm_pct=8, vram_used_gb=3.4, vram_total_gb=16),)
        )
    )
    rendered = panel.render_at(146, 40, origin=(40, 2))
    plain = [_strip(row) for row in rendered]
    assert all(visual_cell_width(row) == 146 for row in rendered)

    callout_top = next(i for i, row in enumerate(plain) if "╭─ 機 ACTIVE CARTRIDGE" in row)
    bento_top = next(i for i, row in enumerate(plain) if "╭─ 器 LOCAL GPU" in row)
    legend_top = next(i for i, row in enumerate(plain) if "╭─ 凡 LEGEND" in row)

    assert callout_top == 1
    assert bento_top == legend_top == 1 + ACTIVE_CALLOUT_OFFSET_ROWS == 6

    joined = "\n".join(plain)
    assert "EASEL-COMFYUI" in joined
    assert "1991-001E" in joined
    assert "CONTROLS" not in joined
    assert "off" in joined and "ready" in joined and "ok/on" in joined and "warn" in joined and "crit" in joined


def test_tts_panel_renders_tanukura_tensor_system_rom_genie_and_cheat_browser() -> None:
    """`TTS` renders TANUKURA TENSOR SYSTEM, permanent ROM Genie art, no top-lip cart title, and Cheat Browser."""
    now = [100.0]
    deck = ConsoleDeckState(CartridgeLibrary(), clock=lambda: now[0])
    tts = TtsPanel(deck, clock=lambda: now[0])
    assert deck.led_state == "off"
    assert deck.inserted is None

    # Open CARTRIDGES in MENU and select SAMURAI-KATANA.
    deck.focused = True
    assert tts.handle_key("enter") == "open-cartridges"
    assert deck.menu_view == "cartridges"
    assert tts.handle_key("enter") == "inserted"
    assert deck.inserted is not None and deck.inserted.name == "SAMURAI-KATANA"
    assert deck.led_state == "ready"
    assert deck.slide_progress(100.0) == 0.0
    assert 0.0 < deck.slide_progress(100.2) < 1.0
    assert deck.slide_progress(101.0) == 1.0

    # Seated frame displays TANUKURA TENSOR SYSTEM, ROM GENIE + Tanukura logo, TANUKURA || TENSOR SYSTEM,
    # clean top lip (no title on top border of cart), red ROM GENIE + blue Cheat Code on right, and Cheat Browser!
    now[0] = 101.0
    raw_lines = tts.render_at(146, 46, origin=(40, 2))
    assert all(visual_cell_width(row) == 146 for row in raw_lines)
    plain_rows = [_strip(ln) for ln in raw_lines]
    plain = "\n".join(plain_rows)
    assert "╭─ 機 TANUKURA TENSOR SYSTEM" in plain
    assert "TANUKURA || TENSOR SYSTEM" in plain
    assert "TANUKURA // TENSOR DECK" not in plain
    assert "ROM GENIE" in plain
    assert "Tanukura" in plain
    assert "Cheat Code" in plain
    assert "╭─ 秘 ROM GENIE · CHEAT CODES" in plain
    assert "▓" in plain and "▒" in plain and "░" in plain and "≡" in plain
    assert "◉ READY" in plain
    # Top lip of cartridge has NO duplicate title (`╭══════════════════════════╮`)
    top_lip = next(r for r in plain_rows if "╭══════" in r)
    assert "SAMURAI-KATANA" not in top_lip
    # Bottom cartridge slot inside the console chassis stays blank
    bay_row = next(r for r in plain_rows if "║▒▒▒▒" in r)
    assert "SAMURAI-KATANA" not in bay_row
    # Console legs sit near the outer left & right edges of the chassis
    chassis_bot = next(r for r in plain_rows if "╚══" in r)
    feet_row = next(r for r in plain_rows if "┴┴" in r)
    assert abs(feet_row.index("┴┴") - chassis_bot.index("╚")) <= 3
    assert abs(feet_row.rindex("┴┴") - (chassis_bot.rindex("╝") - 1)) <= 3
    assert set(DEVICE_LED_HEX) == {"off", "ready", "ok", "warn", "crit"}

    # Boot -> live health warn/crit -> eject
    assert tts.handle_key("enter") == "boot"
    assert deck.booted is True and deck.led_state == "ok"
    deck.sync_live_health(ComputeSample(devices=(ComputeDevice("gpu0", throttled=True),)))
    assert deck.led_state == "warn"
    deck.sync_live_health(ComputeSample(devices=(ComputeDevice("gpu0", oom_kills=1),)))
    assert deck.led_state == "crit"
    deck.eject()
    assert deck.inserted is None and deck.led_state == "off"


def test_selecting_every_builtin_cartridge_never_crashes_tts_or_tensor(tmp_path) -> None:
    """Selecting SAMURAI-KATANA, EASEL-COMFYUI, or FORMA-FORGE never raises (locks out prior status_note crash)."""
    lib = CartridgeLibrary(tmp_path)
    for spec in (builtin_samurai_katana(), builtin_easel_comfyui(), builtin_forma_forge()):
        lib.save(spec)
    deck = ConsoleDeckState(lib, clock=lambda: 500.0)
    tts = TtsPanel(deck, clock=lambda: 500.0)
    panel = ComputePanel(clock=lambda: 500.0, console_deck=deck)

    for spec in (builtin_samurai_katana(), builtin_easel_comfyui(), builtin_forma_forge()):
        deck.insert(spec)
        tts_rows = tts.render_at(146, 46, origin=(40, 2))
        ten_rows = panel.render_at(146, 32, origin=(40, 2))
        assert all(visual_cell_width(r) == 146 for r in tts_rows)
        assert all(visual_cell_width(r) == 146 for r in ten_rows)
        assert spec.name in "\n".join(_strip(r) for r in tts_rows)
        assert spec.name in "\n".join(_strip(r) for r in ten_rows)


def test_rom_genie_comfyui_groups_parser_search_and_unique_hex_codes(tmp_path) -> None:
    """ComfyUI cart spans all groups, parses real workflow JSON + local API/MCP, searches & mints unique codes."""
    easel = builtin_easel_comfyui()
    assert easel.workflow == "single-node"
    assert easel.application == "comfyui"
    assert WORKFLOWS == ("3-tier-hybrid", "tp-cluster", "single-node")

    # Covers Image, ControlNet, 3D Model, Video, Audio, LLM, Utility, and Characters & Brand
    groups_present = {g for g, _ in group_cheat_codes(easel.cheat_codes)}
    for required_group in COMFYUI_GROUPS:
        assert required_group in groups_present

    # Every Cheat Code carries a unique XXXX-XXXX hex code and local/LAN ComfyUI API + MCP contract
    codes = [c.code for c in easel.cheat_codes]
    assert len(codes) == len(set(codes))
    assert all(re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", c) for c in codes)
    anima = easel.cheat_by_code("1991-001E")
    assert anima is not None and "Anima" in anima.name
    assert anima.agent_interface.scope == "local-lan"
    assert anima.agent_interface.api_base == "http://127.0.0.1:8189"
    assert anima.agent_interface.mcp_command == "comfy mcp"
    assert anima.agent_interface.auth_mode == "none-local"

    # Search filters by name, model, group, or code
    assert any(c.code == "1991-001E" for c in search_cheat_codes(easel.cheat_codes, "anima"))
    assert all(c.group == "ControlNet" for c in search_cheat_codes(easel.cheat_codes, "", group="ControlNet"))

    # Mint a brand-new cart-unique Cheat Code interactively and verify persistence
    lib = CartridgeLibrary(tmp_path)
    lib.save(easel)
    deck = ConsoleDeckState(lib)
    deck.insert(easel)
    created = deck.create_cheat_code("My Custom Anime Upscale")
    assert created is not None
    assert re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", created.code)
    assert created.code not in codes
    assert deck.active_cheat is not None and deck.active_cheat.code == created.code

    # Parse a real ComfyUI workflow JSON with subgraphs, properties.models & custom cnr_id
    sample_wf = json.dumps(
        {
            "id": "test-wf",
            "nodes": [{"id": 1, "type": "SaveImage", "properties": {"cnr_id": "comfy-core"}}],
            "links": [[1, 1, 0, 2, 0, "IMAGE"]],
            "definitions": {
                "subgraphs": [
                    {
                        "nodes": [
                            {
                                "id": 2,
                                "type": "UNETLoader",
                                "properties": {
                                    "cnr_id": "comfyui-anima-nodes",
                                    "models": [
                                        {
                                            "name": "anima-base-v1.0.safetensors",
                                            "directory": "diffusion_models",
                                            "url": "https://huggingface.co/circlestone-labs/Anima/resolve/main/anima.safetensors",
                                        }
                                    ],
                                },
                            }
                        ],
                        "links": [[2, 2, 0, 3, 0, "MODEL"]],
                    }
                ]
            },
        }
    )
    parsed = parse_comfyui_workflow_json(sample_wf, name="Parsed Anima", group="Image", template_id="parsed_anima")
    assert parsed.node_count == 2 and parsed.link_count == 2
    assert parsed.custom_nodes == ("comfyui-anima-nodes",)
    assert parsed.required_model_paths == ("diffusion_models/anima-base-v1.0.safetensors",)
    assert parsed.agent_interface.api_base == "http://127.0.0.1:8189"
    assert generate_cheat_hex_code("easel-comfyui", "x", existing_codes=codes) not in codes


def test_emulator_blasts_custom_cartridges_across_all_three_workflows(tmp_path) -> None:
    """`EMULATOR` cycles through saved cartridges, edits/blasts/deletes them, and renders all 3 workflows."""
    lib = CartridgeLibrary(tmp_path)
    emu = EmulatorPanel(lib)
    emu.focused = True

    emu.name = "RONIN-BONSAI"
    emu.workflow = "single-node"
    emu.application = ""
    emu.shell_color = "jade"
    spec = emu.blast()
    assert spec.name == "RONIN-BONSAI"
    assert spec.workflow == "single-node"
    assert emu.selected_cart_id == "ronin-bonsai"
    assert (tmp_path / "ronin-bonsai.cart.toml").is_file()
    assert [c.name for c in lib.list()] == ["SAMURAI-KATANA", "RONIN-BONSAI"]

    # Cursor 0 (`saved cartridge`) cycles cleanly through saved carts & `+ NEW CARTRIDGE` with left/right!
    emu.cursor = 0
    assert emu.handle_key("right") == "edit"  # wraps from RONIN-BONSAI -> + NEW CARTRIDGE
    assert emu.selected_cart_id == ""
    assert emu.handle_key("right") == "edit"  # -> SAMURAI-KATANA
    assert emu.selected_cart_id == "samurai-katana"
    assert emu.name == "SAMURAI-KATANA"
    assert emu.handle_key("right") == "edit"  # -> RONIN-BONSAI
    assert emu.selected_cart_id == "ronin-bonsai"
    assert emu.name == "RONIN-BONSAI"
    assert emu.workflow == "single-node"

    # Quick-cycle `[` / `]` works from non-text fields too, and deleting a custom cart removes it cleanly.
    emu.cursor = 2  # workflow field
    assert emu.handle_key("[") == "loaded"
    assert emu.selected_cart_id == "samurai-katana"
    assert emu.delete_selected_cartridge() is False  # SAMURAI-KATANA protected!
    assert emu.handle_key("]") == "loaded"
    assert emu.selected_cart_id == "ronin-bonsai"
    assert emu.delete_selected_cartridge() is True
    assert [c.name for c in lib.list()] == ["SAMURAI-KATANA"]

    # TTS `←/→` on CARTRIDGES and `[` / `]` cycle directly through created carts without opening the submenu.
    lib.save(builtin_forma_forge())
    deck = ConsoleDeckState(lib)
    deck.focused = True
    deck.main_index = 0
    assert deck.handle_key("right") == "inserted"
    assert deck.inserted is not None and deck.inserted.name == "SAMURAI-KATANA"
    assert deck.main_index == 0  # keeps cursor on CARTRIDGES so repeated ←/→ keeps cycling!
    assert deck.handle_key("right") == "inserted"
    assert deck.inserted.name == "FORMA-FORGE"
    assert deck.handle_key("[") == "inserted"
    assert deck.inserted.name == "SAMURAI-KATANA"

    for wf in WORKFLOWS:
        emu.workflow = wf
        rows = emu.render_at(146, 28, origin=(40, 2))
        assert rows
        assert all(visual_cell_width(r) == 146 for r in rows)


def test_forma_forge_cartridge_round_trips_and_renders_in_tts(tmp_path) -> None:
    """`FORMA-FORGE` is `3-tier-hybrid` (`3T`) + `application="forma"`, keeping Spark TP2 & 5060 Ti separate."""
    spec = builtin_forma_forge()
    assert spec.name == "FORMA-FORGE"
    assert spec.cart_id == "forma-forge"
    assert spec.workflow == "3-tier-hybrid"
    assert spec.application == "forma"
    assert spec.shell_color == "indigo"
    assert spec.safety.preserve_warm_cluster is True
    assert spec.active_cheat is not None
    assert spec.active_cheat.agent_interface.mcp_command.endswith("forma-mcp.exe")

    compiler = spec.role_by_name("compiler")
    executor = spec.role_by_name("executor")
    forma = spec.role_by_name("forma")
    assert compiler is not None and compiler.model == "DeepSeek-V4.1-Flash-1017" and compiler.target == "spark-tp2"
    assert executor is not None and executor.model == "qwen3.5-9b" and executor.target == "spire-gpu"
    assert executor.target != compiler.target
    assert forma is not None and forma.engine == "forma" and forma.target == "spire-cpu"

    raw = cartridge_to_toml(spec)
    parsed = cartridge_from_toml(raw)
    assert parsed.name == spec.name
    assert parsed.workflow == "3-tier-hybrid"
    assert parsed.application == "forma"
    assert parsed.roles == spec.roles
    assert parsed.router == spec.router
    assert parsed.safety == spec.safety
    assert parsed.cheat_codes == spec.cheat_codes

    lib = CartridgeLibrary(tmp_path)
    saved = lib.save(spec)
    assert saved == tmp_path / "forma-forge.cart.toml"
    assert saved.is_file()
    assert [c.name for c in lib.list()] == ["SAMURAI-KATANA", "FORMA-FORGE"]

    now = [200.0]
    deck = ConsoleDeckState(lib, clock=lambda: now[0])
    tts = TtsPanel(deck, clock=lambda: now[0])
    deck.insert(spec)
    now[0] = 201.0
    rows = tts.render_at(146, 46, origin=(40, 2))
    assert all(visual_cell_width(r) == 146 for r in rows)
    plain = "\n".join(_strip(r) for r in rows)
    assert "FORMA-FORGE" in plain
    assert "DeepSeek-V4.1-Flash-1017" in plain
    assert "qwen3.5-9b" in plain
    assert "spire-cpu · forma · http://127.0.0.1:8080" in plain
    assert "C0DE-1991" in plain


def test_rom_genie_tab_loads_full_277_comfyui_catalog_placements_and_host_warnings(tmp_path) -> None:
    """`RomGeniePanel` serves all 277 official ComfyUI templates, 6 Spark/5060 Ti placements, compact TOML, & host warnings."""
    easel = builtin_easel_comfyui()
    assert len(easel.cheat_codes) >= 270
    assert COMPUTE_PLACEMENTS == (
        "local-5060ti",
        "spark-a",
        "spark-b",
        "sparks-tp",
        "sparks-split",
        "hybrid-5060ti-sparks",
    )

    # Compact catalog+override TOML keeps disk file tiny while round-tripping placement customizations losslessly!
    lib = CartridgeLibrary(tmp_path)
    lib.save(easel)
    toml_text = (tmp_path / "easel-comfyui.cart.toml").read_text(encoding="utf-8")
    assert 'catalog = "comfyui-official"' in toml_text
    assert len(toml_text) < 4000

    # Customize placement on Anima to `hybrid-5060ti-sparks` via RomGeniePanel and verify round-trip + GB10 flags
    deck = ConsoleDeckState(lib)
    deck.insert(easel)

    def _fake_audit(_spec, cheat):
        return (
            HostModelAudit(
                host="spark-a",
                present=1,
                total=4,
                missing=("anima-base-v1.0.safetensors",),
                reachable=True,
            ),
            HostModelAudit(host="spire-gpu", present=4, total=4, missing=(), reachable=True),
        )

    rg = RomGeniePanel(deck, audit_provider=_fake_audit)
    rg.focused = True
    rg.selected_cart_id = "easel-comfyui"
    rg.selected_cheat_code = "1991-001E"

    # Move to `placement mode` (cursor 2) and cycle from `local-5060ti` -> `spark-a` -> `spark-b` -> `sparks-tp` -> `sparks-split` -> `hybrid-5060ti-sparks`
    rg.cursor = 2
    for expected_mode in ("spark-a", "spark-b", "sparks-tp", "sparks-split", "hybrid-5060ti-sparks"):
        assert rg.handle_key("right") == "edit"
        cur_cheat = lib.get("easel-comfyui").cheat_by_code("1991-001E")
        assert cur_cheat is not None and cur_cheat.placement.mode == expected_mode

    # Reload from disk and verify override survived compact TOML round-trip
    lib2 = CartridgeLibrary(tmp_path)
    reloaded = lib2.get("easel-comfyui")
    assert reloaded is not None and len(reloaded.cheat_codes) == len(easel.cheat_codes)
    anima_reloaded = reloaded.cheat_by_code("1991-001E")
    assert anima_reloaded is not None
    assert anima_reloaded.placement.mode == "hybrid-5060ti-sparks"
    assert anima_reloaded.placement.target_hosts == ("spark-a", "spire-gpu")
    assert "--reserve-vram" in anima_reloaded.placement.spark_cli_flags()
    assert anima_reloaded.placement.spark_env_vars()["SPARK_ATTENTION"] == "sage"
    assert placement_preset("sparks-tp").spark_env_vars()["NCCL_SOCKET_IFNAME"] == "enp1s0f1np1"

    # Renders cleanly at fixed width over Wagara with VRAM host missing-model warning visible!
    rows = rg.render_at(146, 46, origin=(40, 2))
    assert all(visual_cell_width(r) == 146 for r in rows)
    plain = "\n".join(_strip(r) for r in rows)
    assert "ROM GENIE · CHEAT WORKSHOP" in plain
    assert "HOST AUDIT & API" in plain
    assert "MISSING on spark-a" in plain
    assert "anima-base-v1.0.safetensors" in plain
    assert "CHEAT CODE CATALOG" in plain


def test_tui_config_panel_cycles_look_theme_background_and_motion() -> None:
    """`TuiConfigPanel` shows background-specific child option (`╰─▶`) only for the chosen Wagara background."""
    from tanukura_tui.tui_config_view import TuiConfigPanel

    changes: list[dict[str, object]] = []
    panel = TuiConfigPanel(on_change=changes.append)
    panel.focused = True
    try:
        initial = panel.current_state()
        assert initial["background_style"] == "seigaiha"

        # Default background is `seigaiha`: only `seigaiha waves` sub-option appears under wagara background
        rows_sei = panel.render_at(146, 40, origin=(40, 2))
        assert all(visual_cell_width(r) == 146 for r in rows_sei)
        plain_sei = "\n".join(_strip(r) for r in rows_sei)
        assert "╰─▶ seigaiha waves" in plain_sei
        assert "shippō rain" not in plain_sei

        # While on `seigaiha`, `w` updates wave_count, while `r` is a no-op and does NOT mutate rain_intensity
        assert panel.handle_key("w") == "edit"
        assert panel.current_state()["wave_count"] != initial["wave_count"]
        assert panel.handle_key("r") == "noop"
        assert panel.current_state()["rain_intensity"] == initial["rain_intensity"]

        # Cycle look_style (row 0) & color theme (row 1)
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["look_style"] != initial["look_style"]
        assert panel.handle_key("down") == "nav"
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["theme"] != initial["theme"]

        # Move to wagara background (row 2): cycle seigaiha -> asanoha (no sub-option!)
        assert panel.handle_key("down") == "nav"
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["background_style"] == "asanoha"
        plain_asa = "\n".join(_strip(r) for r in panel.render_at(146, 40, origin=(40, 2)))
        assert "╰─▶" not in plain_asa
        assert "seigaiha waves" not in plain_asa
        assert "shippō rain" not in plain_asa
        waves_before = panel.current_state()["wave_count"]
        assert panel.handle_key("w") == "noop"
        assert panel.handle_key("r") == "noop"
        assert panel.current_state()["wave_count"] == waves_before

        # Cycle asanoha -> shippo: now ONLY `╰─▶ shippō rain` appears under wagara background!
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["background_style"] == "shippo"
        rows_ship = panel.render_at(146, 40, origin=(40, 2))
        assert all(visual_cell_width(r) == 146 for r in rows_ship)
        plain_ship = "\n".join(_strip(r) for r in rows_ship)
        assert "╰─▶ shippō rain" in plain_ship
        assert "seigaiha waves" not in plain_ship

        # Navigate down onto the contextual child row (`shippō rain`) and cycle it via right arrow
        assert panel.handle_key("down") == "nav"
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["rain_intensity"] != initial["rain_intensity"]
        # `w` must not touch wave_count while on shippo
        assert panel.handle_key("w") == "noop"
        assert panel.current_state()["wave_count"] == waves_before

        # Toggle canvas animation via quick key `a`
        assert panel.handle_key("a") == "edit"
        assert panel.current_state()["wave_animation"] is (not initial["wave_animation"])
        assert len(changes) == 7

        # Reset to defaults restores initial settings
        panel.reset_defaults()
        assert panel.current_state() == initial
    finally:
        panel.reset_defaults()


def test_reflective_surface_extended_fade_and_acrylic_material_canvas_effects() -> None:
    """Reflective floor mirrors bottom rows vertically, extended fade widens edges, acrylic tints Bento interiors."""
    from tanukura_tui.ui import (
        apply_canvas_circle_pattern,
        flip_braille_vertical,
        get_active_capabilities,
        set_active_appearance,
    )

    if get_active_capabilities().glyph_mode != "braille":
        return

    # 1. Braille vertical flip is an exact dot-row involution
    assert flip_braille_vertical(chr(0x2800 + 0x01)) == chr(0x2800 + 0x40)
    assert flip_braille_vertical(chr(0x2800 + 0x08)) == chr(0x2800 + 0x80)
    assert flip_braille_vertical(chr(0x2800 + 0x02)) == chr(0x2800 + 0x04)
    assert flip_braille_vertical(chr(0x2800 + 0x10)) == chr(0x2800 + 0x20)
    for mask in range(256):
        ch = chr(0x2800 + mask)
        assert flip_braille_vertical(flip_braille_vertical(ch)) == ch

    try:
        set_active_appearance(background_id="seigaiha")

        # 2. Reflective surface mirrors the 3 rows directly above the seam (vertically flipped Braille glyphs)
        normal = [_strip(ln) for ln in apply_canvas_circle_pattern([""] * 14, 48, animate_wave=False, reflective_surface=False)]
        reflected = [_strip(ln) for ln in apply_canvas_circle_pattern([""] * 14, 48, animate_wave=False, reflective_surface=True)]
        # Reflect band is rows 11, 12, 13 mirroring rows 10, 9, 8
        assert reflected[11] == "".join(flip_braille_vertical(c) for c in reflected[10])
        assert reflected[12] == "".join(flip_braille_vertical(c) for c in reflected[9])
        assert reflected[13] == "".join(flip_braille_vertical(c) for c in reflected[8])
        assert reflected[11:] != normal[11:]

        # 3. Extended edge fade softens columns 3..5 vs normal 2-column edge fade
        norm_ansi = apply_canvas_circle_pattern([""] * 14, 48, animate_wave=False, extended_edge_fade=False)
        ext_ansi = apply_canvas_circle_pattern([""] * 14, 48, animate_wave=False, extended_edge_fade=True)
        assert ext_ansi[6] != norm_ansi[6]

        # 4. Acrylic material lets frosted Wagara glyphs appear inside empty Bento interior cells, leaving text intact
        box_lines = [
            " " * 40,
            " " * 4 + "╭" + "─" * 30 + "╮" + " " * 4,
            " " * 4 + "│" + " HELLO" + " " * 24 + "│" + " " * 4,
            " " * 4 + "│" + " " * 30 + "│" + " " * 4,
            " " * 4 + "╰" + "─" * 30 + "╯" + " " * 4,
            " " * 40,
        ]
        opaque_plain = [
            _strip(ln)
            for ln in apply_canvas_circle_pattern(
                box_lines,
                40,
                protected_rects=[(4, 1, 32, 4)],
                animate_wave=False,
                acrylic_material=False,
            )
        ]
        acrylic_plain = [
            _strip(ln)
            for ln in apply_canvas_circle_pattern(
                box_lines,
                40,
                protected_rects=[(4, 1, 32, 4)],
                animate_wave=False,
                acrylic_material=True,
                acrylic_opacity=65,
            )
        ]
        # Opaque Bento interior row 3 stays blank spaces; acrylic interior row 3 has frosted Braille dots!
        assert opaque_plain[3][5:35].strip() == ""
        assert any(0x2800 <= ord(c) <= 0x28FF for c in acrylic_plain[3][5:35])
        assert "HELLO" in acrylic_plain[2]
    finally:
        set_active_appearance(background_id="seigaiha")


def test_tui_config_panel_finishes_bento_spacing_and_tensor_dashboard_controls() -> None:
    """`TuiConfigPanel` toggles reflective/fade/acrylic/spacing & configures TENSOR Bento visibility, order, and Legend."""
    from tanukura_tui.compute import ComputeDevice, ComputePanel, ComputeSample
    from tanukura_tui.tui_config_view import TuiConfigPanel
    from tanukura_tui.ui import is_tensor_bento_enabled, is_tensor_legend_enabled

    panel = TuiConfigPanel()
    panel.focused = True
    try:
        # 1. Contextual `acrylic opacity` sub-row appears ONLY when `acrylic material` is ON
        plain_off = "\n".join(_strip(r) for r in panel.render_at(146, 42, origin=(40, 2)))
        assert "acrylic opacity" not in plain_off
        assert "TENSOR DASHBOARD" in plain_off

        # Toggle reflective surface, extended edge fade, acrylic material, acrylic opacity, bento spacing
        fields = panel._fields()
        by_key = {f.key: idx for idx, f in enumerate(fields)}
        panel.cursor = by_key["reflective_surface"]
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["reflective_surface"] is True

        panel.cursor = by_key["extended_edge_fade"]
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["extended_edge_fade"] is True

        panel.cursor = by_key["acrylic_material"]
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["acrylic_material"] is True

        plain_on = "\n".join(_strip(r) for r in panel.render_at(146, 42, origin=(40, 2)))
        assert "╰─▶ acrylic opacity" in plain_on
        fields_on = panel._fields()
        op_idx = next(i for i, f in enumerate(fields_on) if f.key == "acrylic_opacity")
        panel.cursor = op_idx
        before_op = panel.current_state()["acrylic_opacity"]
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["acrylic_opacity"] != before_op

        sp_idx = next(i for i, f in enumerate(panel._fields()) if f.key == "bento_spacing")
        panel.cursor = sp_idx
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["bento_spacing"] == "relaxed"

        # 2. Shift+Tab jumps cleanly to the `TENSOR DASHBOARD` section: toggle Legend + disable & reorder Bentos!
        assert panel.handle_key("shift-tab") == "nav"
        cur_fields = panel._fields()
        assert cur_fields[panel.cursor].key == "tensor_legend"
        assert is_tensor_legend_enabled() is True
        assert panel.handle_key("enter") == "edit"
        assert is_tensor_legend_enabled() is False

        # Move down onto #1 (`devices`) and move it DOWN to #2 via `right`, then disable it via `enter`
        assert panel.handle_key("down") == "nav"
        assert panel._fields()[panel.cursor].bento_id == "devices"
        assert panel.handle_key("right") == "edit"
        assert panel.current_state()["tensor_bento_order"][:2] == ["cart_throughput", "devices"]
        # Cursor follows `devices` to its new position!
        assert panel._fields()[panel.cursor].bento_id == "devices"
        assert panel.handle_key("enter") == "edit"
        assert is_tensor_bento_enabled("devices") is False

        # Verify `render_panel` omits Legend and disabled `devices`, and respects reordered Bentos!
        cp = ComputePanel()
        cp.push(
            ComputeSample(
                devices=(
                    ComputeDevice(
                        name="RTX 5060 Ti",
                        vram_used_gb=8.0,
                        vram_total_gb=16.0,
                        sm_pct=44.0,
                        power_w=120.0,
                        power_cap_w=200.0,
                        temp_c=55.0,
                    ),
                ),
            )
        )
        # Re-order `power_health` above `utilization` to assert order on rendered output
        panel.cursor = next(i for i, f in enumerate(panel._fields()) if f.bento_id == "power_health")
        panel.handle_key("left")  # above latency
        panel.handle_key("left")  # above utilization
        rendered_tensor = "\n".join(_strip(r) for r in cp.render(140, 48))
        assert "LEGEND" not in rendered_tensor
        assert "LOCAL GPU" not in rendered_tensor
        assert "CART THROUGHPUT" in rendered_tensor
        assert rendered_tensor.index("POWER & HEALTH") < rendered_tensor.index("UTILIZATION")
    finally:
        panel.reset_defaults()


def test_cheat_code_groups_wrap_across_lines_so_all_groups_stay_visible(tmp_path) -> None:
    """Both `TTS` (`render_cheat_browser`) and `ROM GENIE` (`_catalog_bento`) wrap group pills across lines."""
    from tanukura_tui.console_deck import render_cheat_browser
    from tanukura_tui.rom_genie_view import RomGeniePanel

    lib = CartridgeLibrary(tmp_path)
    easel = builtin_easel_comfyui()
    lib.save(easel)
    deck = ConsoleDeckState(lib)
    deck.insert(easel)
    all_groups = deck.available_cheat_groups()
    assert len(all_groups) >= 5

    # Render at a compact width (72 cols) where a single line would clip trailing groups!
    browser_plain = "\n".join(_strip(r) for r in render_cheat_browser(deck, 72, max_body_rows=20))
    for grp in all_groups:
        assert grp in browser_plain, f"Missing group {grp!r} in TTS cheat browser"

    rg = RomGeniePanel(deck)
    rg_plain = "\n".join(_strip(r) for r in rg._catalog_bento(72, deck.inserted, max_body_rows=20))
    for grp in all_groups:
        assert grp in rg_plain, f"Missing group {grp!r} in ROM GENIE catalog"


def test_emulator_delete_custom_cart_requires_confirmation_and_supports_cancel(tmp_path) -> None:
    """Deleting a custom cartridge from `EMULATOR` requires Y/Enter confirmation and can be cancelled with N/Esc."""
    lib = CartridgeLibrary(tmp_path)
    emu = EmulatorPanel(lib)
    emu.focused = True

    # Blast a custom cart
    emu.name = "RONIN-TEST"
    emu.blast()
    cart_file = tmp_path / "ronin-test.cart.toml"
    assert cart_file.is_file()
    assert emu.selected_cart_id == "ronin-test"

    # 1. Move to `delete_cart` and press Enter -> arms confirmation, does NOT delete yet!
    del_idx = next(i for i, f in enumerate(emu._fields()) if f.key == "delete_cart")
    emu.cursor = del_idx
    assert emu.handle_key("enter") == "nav"
    assert emu.confirm_delete_id == "ronin-test"
    assert cart_file.is_file()
    rendered_confirm = "\n".join(_strip(r) for r in emu.render(120, 32))
    assert "CONFIRM DELETE RONIN-TEST?" in rendered_confirm

    # 2. Press Esc -> cancels deletion cleanly WITHOUT unfocusing EMULATOR!
    assert emu.handle_key("escape") == "nav"
    assert emu.focused is True
    assert emu.confirm_delete_id == ""
    assert cart_file.is_file()

    # 3. Press `delete` hotkey -> arms confirmation again, then `y` confirms & deletes!
    emu.cursor = 0
    assert emu.handle_key("delete") == "nav"
    assert emu.confirm_delete_id == "ronin-test"
    assert emu.handle_key("y") == "eject"
    assert emu.confirm_delete_id == ""
    assert not cart_file.exists()
    assert lib.get("ronin-test") is None

    # 4. Built-in SAMURAI-KATANA is still protected against `delete` hotkey
    emu.cycle_saved_cartridge(1)
    assert emu.selected_cart_id == "samurai-katana"
    assert emu.handle_key("delete") == "noop"
    assert emu.confirm_delete_id == ""
    assert lib.get("samurai-katana") is not None


def test_comfyui_cartridge_cannot_be_deleted(tmp_path) -> None:
    """Built-in EASEL-COMFYUI (ComfyUI) cartridge is protected against library and Emulator UI deletion."""
    from tanukura_tui.cartridge import builtin_easel_comfyui, is_protected_cartridge

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    comfy_file = lib.save(comfy)
    assert comfy_file is not None and comfy_file.is_file()
    assert is_protected_cartridge("easel-comfyui", comfy) is True
    assert is_protected_cartridge("comfyui") is True

    # Direct library deletion is blocked and file remains intact on disk
    assert lib.delete("easel-comfyui") is False
    assert lib.delete("EASEL-COMFYUI") is False
    assert lib.get("easel-comfyui") is not None
    assert comfy_file.is_file()

    # Emulator UI hides the delete action and rejects delete hotkey / direct calls
    emu = EmulatorPanel(lib)
    emu.load_spec(comfy)
    assert emu.selected_cart_id == "easel-comfyui"
    assert "delete_cart" not in [f.key for f in emu._fields()]
    assert emu.request_delete_selected_cartridge() is False
    assert emu.delete_selected_cartridge() is False
    assert emu.handle_key("delete") == "noop"
    assert "Cannot delete built-in" in emu.status_message
    assert lib.get("easel-comfyui") is not None
    assert comfy_file.is_file()


def test_catalog_columns_alphabetical_sort_and_alt_f_favorites(tmp_path) -> None:
    """Catalog sorts alphabetically by Group->Name, aligns columns, and Alt+F pins & persists favorites."""
    from tanukura_tui.cartridge import builtin_easel_comfyui
    from tanukura_tui.rom_genie import group_cheat_codes, search_cheat_codes

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    # 1. Groups and filtered catalog are strictly alphabetical by Group then Name
    groups = [g for g, _ in group_cheat_codes(comfy.cheat_codes)]
    assert groups == sorted(groups, key=str.lower)

    ordered = search_cheat_codes(comfy.cheat_codes)
    keys = [(c.group.lower(), c.name.lower(), c.code.lower()) for c in ordered]
    assert keys == sorted(keys)

    # 2. Alt+F toggles favorites, pins them at the top (still alphabetical by Group -> Name), and persists to TOML
    panel = RomGeniePanel(library=lib)
    panel.selected_cart_id = comfy.cart_id
    panel.focused = True
    panel.focus_zone = "catalog"

    video_cheat = next(c for c in ordered if c.group == "Video")
    audio_cheat = next(c for c in ordered if c.group == "Audio")

    # Favorite a Video template first via "alt-f", then an Audio template via "\x1bf"
    panel.catalog_index = ordered.index(video_cheat)
    assert panel.handle_key("alt-f") == "select"
    assert "FAVORITED" in panel.status_message

    after_one = panel.filtered_cheats(lib.get(comfy.cart_id))
    assert after_one[0].code == video_cheat.code
    assert after_one[0].favorite is True

    panel.catalog_index = next(i for i, c in enumerate(after_one) if c.code == audio_cheat.code)
    assert panel.handle_key("\x1bf") == "select"

    # Both favorites sit at the top, ordered alphabetically by Group (Audio before Video)!
    after_two = panel.filtered_cheats(lib.get(comfy.cart_id))
    assert [c.code for c in after_two[:2]] == [audio_cheat.code, video_cheat.code]
    assert all(c.favorite for c in after_two[:2])
    assert not any(c.favorite for c in after_two[2:])

    # Non-favorites below remain strictly alphabetical by Group -> Name
    rest_keys = [(c.group.lower(), c.name.lower(), c.code.lower()) for c in after_two[2:]]
    assert rest_keys == sorted(rest_keys)

    # FAVS filter pill appears and returns only the 2 favorites in alphabetical group order
    assert "FAVS" in panel.available_groups(lib.get(comfy.cart_id))
    panel.group_filter = "FAVS"
    fav_only = panel.filtered_cheats(lib.get(comfy.cart_id))
    assert [c.code for c in fav_only] == [audio_cheat.code, video_cheat.code]
    panel.group_filter = "ALL"

    # Favorites persist to easel-comfyui.cart.toml and survive CartridgeLibrary.reload()
    reloaded_lib = CartridgeLibrary(tmp_path)
    reloaded = reloaded_lib.get(comfy.cart_id)
    assert reloaded is not None
    assert reloaded.cheat_by_code(audio_cheat.code).favorite is True
    assert reloaded.cheat_by_code(video_cheat.code).favorite is True

    # 3. Rendered catalog shows aligned CODE / GROUP / NAME / MODEL / VRAM / PLACEMENT columns
    lines = [_strip(ln) for ln in panel.render(150, 48)]
    hdr_idx = next((i for i, ln in enumerate(lines) if "CODE" in ln and "GROUP" in ln and "NAME" in ln and "PLACEMENT" in ln), -1)
    assert hdr_idx >= 0
    header_line = lines[hdr_idx]
    assert "MODEL" in header_line and "VRAM" in header_line

    # Data rows below the catalog header align `[Group]` and placement to the exact same column across varying names
    catalog_rows = lines[hdr_idx + 2 :]
    data_rows = [ln for ln in catalog_rows if "[" in ln and "]" in ln and ("5060 Ti" in ln or "Spark" in ln)]
    assert len(data_rows) >= 4
    grp_cols = {ln.index("[") for ln in data_rows}
    plc_cols = {ln.index("5060 Ti") for ln in data_rows if "5060 Ti" in ln}
    assert len(grp_cols) == 1, f"GROUP column drifted across rows: {grp_cols}"
    assert len(plc_cols) == 1, f"PLACEMENT column drifted across rows: {plc_cols}"


def test_cross_bento_arrows_and_shift_tab_across_panels(tmp_path) -> None:
    """Up/Down flows seamlessly across bento boxes and Shift+Tab jumps between bentos on every tab."""
    from tanukura_tui.cartridge import builtin_easel_comfyui

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    # 1. ROM GENIE: Down from bottom of Workshop crosses into Catalog row 0; Up from Catalog row 0 returns; Shift+Tab jumps!
    rg = RomGeniePanel(library=lib)
    rg.selected_cart_id = comfy.cart_id
    rg.focused = True
    rg.focus_zone = "workshop"
    fields = rg._fields()
    rg.cursor = len(fields) - 1
    assert rg.handle_key("down") == "nav"
    assert rg.focus_zone == "catalog"
    assert rg.catalog_index == 0
    assert rg.handle_key("up") == "nav"
    assert rg.focus_zone == "workshop"
    assert rg.cursor == len(fields) - 1
    assert rg.handle_key("shift-tab") == "nav"
    assert rg.focus_zone == "catalog"
    assert rg.handle_key("shift-tab") == "nav"
    assert rg.focus_zone == "workshop"

    # 2. TTS ConsoleDeck: Down past MENU crosses into inline ROM GENIE cheats; Up returns; Shift+Tab jumps!
    deck = ConsoleDeckState(library=lib)
    deck.insert(comfy)
    deck.focused = True
    deck.focus_zone = "menu"
    deck.main_index = len(deck.main_items()) - 1
    assert deck.handle_key("down") == "nav"
    assert deck.focus_zone == "cheats"
    assert deck.cheat_index == 0
    assert deck.handle_key("up") == "nav"
    assert deck.focus_zone == "menu"
    assert deck.handle_key("shift-tab") == "nav"
    assert deck.focus_zone == "cheats"
    assert deck.handle_key("shift-tab") == "nav"
    assert deck.focus_zone == "menu"

    # 3. EMULATOR: Shift+Tab jumps directly between top form fields and bottom action bar!
    emu = EmulatorPanel(lib)
    emu.focused = True
    emu.cursor = 0
    assert emu.handle_key("shift-tab") == "nav"
    assert emu._fields()[emu.cursor].kind == "action"
    assert emu.handle_key("shift-tab") == "nav"
    assert emu.cursor == 0


def test_audit_bento_fixed_26_tall_double_catalog_height_and_name_marquee(tmp_path) -> None:
    """HOST AUDIT & API stays exactly 26 lines tall, catalog honors bento spacing & 2x height, cut-off names scroll."""
    from tanukura_tui.cartridge import builtin_easel_comfyui
    from tanukura_tui.rom_genie_view import _marquee_pad
    from tanukura_tui.ui import get_bento_spacing, set_bento_spacing, visual_cell_width

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    now = [0.0]
    panel = RomGeniePanel(library=lib, clock=lambda: now[0])
    panel.selected_cart_id = comfy.cart_id

    # 1. HOST AUDIT & API is always strictly 26 lines tall (both populated and empty)
    audit_populated = panel._audit_bento(46, comfy, comfy.cheat_codes[0])
    audit_empty = panel._audit_bento(46, comfy, None)
    assert len(audit_populated) == 26
    assert len(audit_empty) == 26

    # 2. Catalog honors configured bento spacing and doubles its visible height on a tall viewport
    prev_spacing = get_bento_spacing()
    try:
        set_bento_spacing("relaxed")
        lines_tall = [_strip(ln) for ln in panel.render(180, 72)]
        cat_top = next(i for i, ln in enumerate(lines_tall) if "CHEAT CODE CATALOG" in ln)
        # top_push (1) + top_h (26) + relaxed v_gap (3) == 30
        assert cat_top == 30
        # Catalog expands wider than Workshop + Host Audit (near full drawer width)
        ws_top = next(ln for ln in lines_tall if "CHEAT WORKSHOP" in ln)
        cat_top_ln = lines_tall[cat_top]
        assert (len(cat_top_ln) - len(cat_top_ln.lstrip())) < (len(ws_top) - len(ws_top.lstrip()))
        hdr_idx = next(i for i, ln in enumerate(lines_tall) if "CODE" in ln and "MODEL" in ln and "PLACEMENT" in ln)
        # NAME column is >=40 chars wide (pushing MODEL right), MODEL collapses snugly, and PLACEMENT fits full labels (>=20 chars)
        assert lines_tall[hdr_idx].index("MODEL") - lines_tall[hdr_idx].index("NAME") >= 42
        assert lines_tall[hdr_idx].index("VRAM") - lines_tall[hdr_idx].index("MODEL") <= 28
        assert (len(lines_tall[hdr_idx].rstrip()) - lines_tall[hdr_idx].index("PLACEMENT")) >= 20
        # Tall catalog shows >=24 cheat rows (double the old ~12-row cap!)
        data_rows = [ln for ln in lines_tall[hdr_idx + 2 :] if "[" in ln and "]" in ln and "-" in ln]
        assert len(data_rows) >= 24
        # Raw verbose filenames like `.safetensors` are replaced with concise AKAs in the MODEL column
        assert not any(".safetensors" in ln for ln in data_rows)
    finally:
        set_bento_spacing(prev_spacing)

    # 3. Cut-off names marquee-scroll over time while preserving exact column cell width
    long_name = "MiniMax-H3: Character & Product Swap Deluxe Edition"
    short_name = "Anima T2I"
    frame_start = _marquee_pad(long_name, 20, 0.0)
    frame_mid = _marquee_pad(long_name, 20, 3.0)
    frame_end = _marquee_pad(long_name, 20, 9.5)
    assert visual_cell_width(frame_start) == 20
    assert visual_cell_width(frame_mid) == 20
    assert visual_cell_width(frame_end) == 20
    assert frame_start == long_name[:20]
    assert frame_mid != frame_start
    assert frame_end.strip().endswith("Edition")
    # Short names never scroll
    assert _marquee_pad(short_name, 20, 0.0) == _marquee_pad(short_name, 20, 4.0)

    # Live panel render advances scrolled name across clock ticks without shifting MODEL/PLACEMENT rails
    now[0] = 0.0
    r0 = [_strip(ln) for ln in panel.render(150, 68)]
    now[0] = 4.0
    r1 = [_strip(ln) for ln in panel.render(150, 68)]
    h0 = next(i for i, ln in enumerate(r0) if "CODE" in ln and "MODEL" in ln)
    rows0 = [ln for ln in r0[h0 + 2 :] if "[" in ln and "]" in ln and "5060 Ti" in ln]
    rows1 = [ln for ln in r1[h0 + 2 :] if "[" in ln and "]" in ln and "5060 Ti" in ln]
    assert rows0 != rows1  # cut-off names visibly scrolled
    assert {ln.index("5060 Ti") for ln in rows0} == {ln.index("5060 Ti") for ln in rows1}


def test_shippo_rain_occasionally_prints_expanding_tanuki_water_droplet() -> None:
    """Occasional Shippō raindrops stamp a shimmering `狸` seed and expand a `狸` water-pattern print across the lattice."""
    from tanukura_tui.ui import (
        apply_canvas_circle_pattern,
        get_wave_animator,
        set_wave_animation_enabled,
        visual_cell_width,
    )

    anim = get_wave_animator()
    prev_enabled = anim.enabled
    try:
        set_wave_animation_enabled(True)
        anim.reset(seed=7)
        anim._style_id = "shippo"
        anim._last_ts = 100.0
        # Inject one `狸` droplet centered at (40, 14) and verify its print expands cleanly over time!
        anim._shippo_drops = [[40.0, 14.0, 0.20, 3.0, 10.0, 1.0, 0.5, 1.0]]
        anim._rebuild_shippo_wave_field(80, 28)

        early_lit = [(i % 80, i // 80) for i, v in enumerate(anim._shippo_tanuki) if v > 0.05]
        assert early_lit
        assert anim.shippo_tanuki_seed("shippo", 40, 14) > 0.5

        # Canvas renders the shimmering `狸` impact seed while preserving exact visual cell width on EVERY row
        rendered = apply_canvas_circle_pattern(
            [" " * 80 for _ in range(28)],
            80,
            background_id="shippo",
            now_ts=100.0,
        )
        assert all(visual_cell_width(ln) == 80 for ln in rendered)
        assert any("狸" in _strip(ln) for ln in rendered)

        # Advance 0.9s -> the `狸` water-pattern print expands significantly outward across the Shippō lattice
        anim._shippo_drops = [[40.0, 14.0, 1.10, 3.0, 10.0, 1.0, 0.5, 1.0]]
        anim._rebuild_shippo_wave_field(80, 28)
        later_lit = [(i % 80, i // 80) for i, v in enumerate(anim._shippo_tanuki) if v > 0.05]
        early_span = max(x for x, _ in early_lit) - min(x for x, _ in early_lit)
        later_span = max(x for x, _ in later_lit) - min(x for x, _ in later_lit)
        assert later_span > early_span + 6
        assert len(later_lit) > len(early_lit)
        # Seed fades away cleanly after 0.55s while the expanding pattern print keeps glowing
        assert anim.shippo_tanuki_seed("shippo", 40, 14) == 0.0
    finally:
        anim.reset()
        set_wave_animation_enabled(prev_enabled)


def test_builtin_dsf_v41_gb10_cartridge_roundtrip_and_tp2_config(tmp_path) -> None:
    """`DSF-V4.1-1017 x2 (GB10)` preserves exact title, targets spark-tp2 TensorFold :8888, and round-trips TOML."""
    from tanukura_tui.cartridge import builtin_dsf_v41_gb10, cartridge_from_toml, cartridge_to_toml

    spec = builtin_dsf_v41_gb10()
    assert spec.name == "DSF-V4.1-1017 x2 (GB10)"
    assert spec.cart_id == "dsf-v4-1-1017-x2-gb10"
    assert spec.workflow == "tp-cluster"
    assert len(spec.roles) == 1
    role = spec.roles[0]
    assert role.model == "DeepSeek-V4.1-Flash-1017"
    assert role.target == "spark-tp2"
    assert role.engine == "tensorfold"
    assert role.endpoint == "http://192.168.1.149:8888/v1"
    assert role.context_length == 131072
    assert spec.safety.preserve_warm_cluster is True
    assert len(spec.cheat_codes) >= 2

    parsed = cartridge_from_toml(cartridge_to_toml(spec))
    assert parsed.name == "DSF-V4.1-1017 x2 (GB10)"
    assert parsed.workflow == "tp-cluster"
    assert parsed.roles[0].endpoint == "http://192.168.1.149:8888/v1"

    lib = CartridgeLibrary(tmp_path)
    lib.save(spec)
    reloaded = CartridgeLibrary(tmp_path).get(spec.cart_id)
    assert reloaded is not None and reloaded.name == "DSF-V4.1-1017 x2 (GB10)"

    # 2-line Active Cartridge callout Bento renders cartridge + API on line 1 and scrolls long line 2 cleanly
    from tanukura_tui.console_deck import render_active_cart_callout
    from tanukura_tui.ui import visual_cell_width

    deck = ConsoleDeckState(library=lib)
    deck.insert(spec)
    deck.host_warnings = ("⚠ MISSING on spark-a (hot-stuff) (0/1) · DeepSeek-V4.1-Flash-1017",)
    box0 = render_active_cart_callout(deck, 68, now_ts=0.0)
    box1 = render_active_cart_callout(deck, 68, now_ts=4.5)
    assert len(box0) == 4  # top border + 2 body lines + bottom border
    assert all(visual_cell_width(ln) == 68 for ln in box0)
    assert all(visual_cell_width(ln) == 68 for ln in box1)
    assert "DSF-V4.1-1017 x2 (GB10)" in _strip(box0[1])
    assert _strip(box0[2]) != _strip(box1[2])  # long 2nd line marquee-scrolled over time!


def test_tui_config_reset_cart_avg_button_and_all_time_cart_avg_display() -> None:
    """`TUI CONFIGURATIONS` exposes an explicit `↻ RESET CART AVG` action and `★ cart avg` shows all-time totals."""
    from tanukura_tui.tui_config_view import TuiConfigPanel

    resets: list[int] = []
    cfg = TuiConfigPanel(on_reset_cart_avg=lambda: resets.append(1))
    cfg.focused = True
    fields = cfg._fields()
    idx = next(i for i, f in enumerate(fields) if f.key == "reset_cart_avg")
    assert fields[idx].section == "tensor"

    # Resetting appearance defaults must NOT wipe all-time cart throughput averages!
    cfg.reset_defaults()
    assert resets == []

    # Pressing Enter on `↻ RESET CART AVG` explicitly triggers the reset callback!
    cfg.cursor = idx
    assert cfg.handle_key("enter") == "loaded"
    assert resets == [1]
    assert "Reset all-time Cart Throughput" in cfg.status_message

    rendered = "\n".join(_strip(ln) for ln in cfg.render(120, 40))
    assert "RESET CART AVG" in rendered

    # `★ cart avg` renders cumulative all-time turns & tokens on the TENSOR dashboard!
    panel = ComputePanel()
    panel.push(
        ComputeSample(
            devices=(ComputeDevice("NVIDIA GeForce RTX 5060 Ti", sm_pct=12, vram_used_gb=8.0, vram_total_gb=16.0),),
            cart_overall_prefill_tps=1100.0,
            cart_overall_decode_tps=74.5,
            cart_overall_e2e_tps=260.0,
            cart_overall_tpot_ms=13.4,
            cart_overall_turns=42,
            cart_overall_in_tok=120_000,
            cart_overall_out_tok=18_500,
        )
    )
    tensor_txt = "\n".join(_strip(ln) for ln in panel.render(140, 48))
    assert "cart avg" in tensor_txt
    assert "all-time 42t" in tensor_txt
    assert "260.0 t/s" in tensor_txt


def test_rom_genie_llm_templater_params_multi_model_clone_and_bounded_scroll(tmp_path) -> None:
    """ROM Genie exposes full LLM model params, multi-model host placement, cheat cloning, and bounded 26-row scroll."""
    from tanukura_tui.cartridge import builtin_dsf_v41_gb10
    from tanukura_tui.ui import get_bento_spacing, set_bento_spacing

    lib = CartridgeLibrary(tmp_path)
    dsf = builtin_dsf_v41_gb10()
    lib.save(dsf)

    catalog_models = ["DeepSeek-V4.1-Flash-1017", "prism-ml/bonsai-27b", "qwen3.5-9b"]
    rg = RomGeniePanel(library=lib, models=catalog_models)
    rg.selected_cart_id = dsf.cart_id
    rg.focused = True
    rg.focus_zone = "workshop"

    # 1. All LLM inference & placement fields are available on DSF-V4.1-1017 x2 (GB10)
    field_keys = [f.key for f in rg._fields()]
    for required in (
        "placement",
        "primary_model",
        "primary_host",
        "secondary_model",
        "enable_thinking",
        "reasoning_effort",
        "context_length",
        "max_tokens",
        "temperature",
        "top_p",
        "eval_batch_size",
        "concurrency",
        "structured_output",
        "apply",
        "clone_cheat",
        "new_cheat",
    ):
        assert required in field_keys, f"missing workshop field {required!r}"

    # 2. Clone `1017-F457` into a custom Cheat Code and edit params without touching `1017-F457`
    clone_idx = field_keys.index("clone_cheat")
    rg.cursor = clone_idx
    assert rg.handle_key("enter") == "edit"
    assert rg.creating is True and rg.creating_mode == "clone"
    rg.draft_name = "DSF Custom Hybrid 64k"
    assert rg.handle_key("enter") == "cheat-created"

    reloaded = CartridgeLibrary(tmp_path).get(dsf.cart_id)
    assert reloaded is not None
    orig = reloaded.cheat_by_code("1017-F457")
    custom = reloaded.cheat_by_code(rg.selected_cheat_code)
    assert orig is not None and custom is not None and custom.code != orig.code
    assert custom.name == "DSF Custom Hybrid 64k"
    assert custom.setting("enable_thinking") == "false"
    assert custom.setting("eval_batch_size") == "2048"

    # Edit thinking, eval_batch_size, context_length, and assign a secondary model on local 5060 Ti
    def _edit_key(key: str, direction: str = "right") -> None:
        flds = rg._fields()
        rg.cursor = next(i for i, f in enumerate(flds) if f.key == key)
        assert rg.handle_key(direction) == "edit"

    _edit_key("enable_thinking")  # false -> true
    _edit_key("eval_batch_size")  # 2048 -> 4096
    _edit_key("context_length", "left")  # 131072 -> 65536
    _edit_key("secondary_model")  # (none) -> DeepSeek... -> next
    _edit_key("secondary_model")  # -> prism-ml/bonsai-27b (or next catalog model)

    saved = CartridgeLibrary(tmp_path).get(dsf.cart_id)
    assert saved is not None
    saved_custom = saved.cheat_by_code(custom.code)
    saved_orig = saved.cheat_by_code("1017-F457")
    assert saved_custom is not None and saved_orig is not None
    assert saved_custom.setting("enable_thinking") == "true"
    assert saved_custom.setting("eval_batch_size") == "4096"
    assert saved_custom.setting("context_length") == "65536"
    assert saved_custom.setting("secondary_model") != ""
    assert saved_custom.setting("secondary_host") == "spire-gpu"
    assert saved_custom.placement.mode == "hybrid-5060ti-sparks"
    # Original `1017-F457` remains untouched!
    assert saved_orig.setting("enable_thinking") == "false"
    assert saved_orig.setting("eval_batch_size") == "2048"
    assert saved_orig.setting("context_length") == "131072"

    # 3. Workshop stays strictly bounded at 26 outer rows (preserving cat_top == 30) and scrolls cleanly!
    prev_spacing = get_bento_spacing()
    try:
        set_bento_spacing("relaxed")
        rg.cursor = 0
        lines_top = [_strip(ln) for ln in rg.render(180, 72)]
        cat_top = next(i for i, ln in enumerate(lines_top) if "CHEAT CODE CATALOG" in ln)
        assert cat_top == 30
        assert rg.workshop_scroll == 0
        # Move cursor to the very last action button -> viewport scrolls smoothly without growing top_h!
        rg.cursor = len(rg._fields()) - 1
        lines_bot = [_strip(ln) for ln in rg.render(180, 72)]
        cat_top_bot = next(i for i, ln in enumerate(lines_bot) if "CHEAT CODE CATALOG" in ln)
        assert cat_top_bot == 30
        assert rg.workshop_scroll > 0
        assert any("AUDIT VRAM HOSTS" in ln for ln in lines_bot[:30])
        assert any("PARAMS" in ln for ln in lines_bot[:30])
    finally:
        set_bento_spacing(prev_spacing)


def test_braille_triangulated_preview_renders_under_rom_genie_in_tts_and_rom_genie_tabs(tmp_path) -> None:
    """3-point color-triangulated Braille image preview renders cleanly under ROM Genie in both TTS and ROM GENIE."""
    from tanukura_tui.braille_art import render_triangulated_braille
    from tanukura_tui.cartridge import builtin_easel_comfyui
    from tanukura_tui.ui import visual_cell_width

    # Synthesize a bright teal-blue gradient RGB buffer (32x16) and verify 3-point triad + Braille output
    w_px, h_px = 32, 16
    buf = bytearray()
    for y in range(h_px):
        for x in range(w_px):
            scale = (x + y) / (w_px + h_px)
            buf.extend((int(20 + 60 * scale), int(120 + 110 * scale), int(160 + 80 * scale)))

    sample = render_triangulated_braille(bytes(buf), w_px, h_px, cols=28, rows=6)
    assert len(sample.lines) == 6
    assert len(sample.triad_rgb) == 3
    assert len(sample.triad_hex) == 3
    assert all(visual_cell_width(ln) == 28 for ln in sample.lines)
    # Contains real Unicode Braille characters (`U+2800`..`U+28FF`)
    joined_plain = "".join(_strip(ln) for ln in sample.lines)
    assert any(0x2800 <= ord(ch) <= 0x28FF for ch in joined_plain)

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    captured_dims: list[tuple[int, int]] = []

    def _provider(spec, cheat, cols, rows):
        captured_dims.append((cols, rows))
        return render_triangulated_braille(bytes(buf), w_px, h_px, cols=cols, rows=rows)

    # 1. TTS tab renders large `TEMPLATE PREVIEW` directly beneath `ROM GENIE · CHEAT CODES` with info below art
    deck = ConsoleDeckState(library=lib)
    deck.insert(comfy)
    tts = TtsPanel(deck, preview_provider=_provider)
    tts_lines = [_strip(ln) for ln in tts.render(140, 80)]
    rg_row = next(i for i, ln in enumerate(tts_lines) if "ROM GENIE · CHEAT CODES" in ln)
    prev_row = next(i for i, ln in enumerate(tts_lines) if "TEMPLATE PREVIEW" in ln)
    assert prev_row > rg_row
    tts_cols, tts_rows = captured_dims[-1]
    assert tts_cols >= 70 and tts_rows >= 24
    tts_prev_slice = tts_lines[prev_row:]
    assert not any("3-PT TRIAD" in ln or "PROMINENT" in ln for ln in tts_prev_slice)
    assert any("MODEL" in ln for ln in tts_prev_slice)
    assert any(0x2800 <= ord(ch) <= 0x28FF for ln in tts_prev_slice for ch in ln)

    # 2. ROM GENIE tab renders large `TEMPLATE PREVIEW` directly beneath `CHEAT WORKSHOP` (and above `CHEAT CODE CATALOG`)
    rg = RomGeniePanel(library=lib, preview_provider=_provider)
    rg.selected_cart_id = comfy.cart_id
    rg_lines = [_strip(ln) for ln in rg.render(150, 92)]
    ws_row = next(i for i, ln in enumerate(rg_lines) if "CHEAT WORKSHOP" in ln)
    rg_prev_row = next(i for i, ln in enumerate(rg_lines) if "TEMPLATE PREVIEW" in ln)
    cat_row = next(i for i, ln in enumerate(rg_lines) if "CHEAT CODE CATALOG" in ln)
    assert ws_row < rg_prev_row < cat_row
    rg_cols, rg_rows = captured_dims[-1]
    assert rg_cols >= 76 and rg_rows >= 26
    rg_prev_slice = rg_lines[rg_prev_row:cat_row]
    assert not any("3-PT TRIAD" in ln or "PROMINENT" in ln for ln in rg_prev_slice)
    assert any("MODEL" in ln for ln in rg_prev_slice)
    assert any(0x2800 <= ord(ch) <= 0x28FF for ln in rg_prev_slice for ch in ln)


def test_rom_load_prompts_missing_manifest_and_interactive_download_controls(tmp_path) -> None:
    """Loading a ComfyUI ROM with missing tensors auto-prompts in TTS & ROM GENIE with %, pause/resume & cancel."""
    from tanukura_tui.cartridge import builtin_easel_comfyui
    from tanukura_tui.rom_genie import CheatModelDep, ModelPipelinePlan, ModelResolutionItem

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)
    cheat = comfy.active_cheat
    assert cheat is not None

    dep_ready = CheatModelDep("qwen_3_06b_base.safetensors", "text_encoders", size_gb=1.11)
    dep_miss = CheatModelDep(
        "anima-turbo-lora-v0.2.safetensors",
        "loras",
        url="https://huggingface.co/circlestone-labs/Anima-Official-LoRAs/resolve/main/anima-turbo-lora-v0.2.safetensors",
        size_gb=0.14,
    )

    def _fake_resolve(spec, ch):
        return ModelPipelinePlan(
            cart_id=spec.cart_id,
            cheat_code=ch.code,
            vault_root=r"F:\MODELS",
            vault_free_gb=494.0,
            vault_total_gb=1863.0,
            required_download_gb=0.14,
            has_disk_space=True,
            items=(
                ModelResolutionItem(dep=dep_ready, status="linked", size_gb=1.11, message="present in ComfyUI models"),
                ModelResolutionItem(dep=dep_miss, status="missing", size_gb=0.14, message="not in vault"),
            ),
            summary="1 missing (~0.1G) · 494.0G free — confirm download?",
        )

    started_jobs: list[object] = []

    def _fake_start(_cart, _ch, job):
        started_jobs.append(job)
        job.update_file(
            1,
            stage="downloading",
            status="downloading",
            bytes_done=70 * 1024 * 1024,
            bytes_total=140 * 1024 * 1024,
            speed_bps=25.0 * 1024 * 1024,
            message="downloading…",
        )

    deck = ConsoleDeckState(
        library=lib,
        on_resolve_models=_fake_resolve,
        on_start_download=_fake_start,
    )
    deck.focused = True
    deck.insert(comfy)

    # 1. Inserting the ROM automatically prompts the user with the missing manifest
    assert deck.download_job is not None
    assert deck.download_job.stage == "confirm"

    tts = TtsPanel(deck)
    tts_plain = "\n".join(_strip(ln) for ln in tts.render(130, 56))
    assert "DOWNLOAD MISSING TENSORS?" in tts_plain
    assert "anima-turbo-lora-v0.2.safetensors" in tts_plain
    assert "[Y] DOWNLOAD MISSING" in tts_plain

    rg = RomGeniePanel(deck, library=lib)
    rg.selected_cart_id = comfy.cart_id
    rg_plain = "\n".join(_strip(ln) for ln in rg.render(140, 62))
    assert "DOWNLOAD MISSING TENSORS?" in rg_plain

    # 2. Pressing Y (including pax `("char", "y")` encoding) launches download with live % bar
    assert deck.handle_key("char", "y") == "download-start"
    assert len(started_jobs) == 1
    assert deck.download_job.stage == "downloading"
    dl_plain = "\n".join(_strip(ln) for ln in tts.render(130, 56))
    assert "50.0%" in dl_plain
    assert "25.0 MB/s" in dl_plain
    assert "[P / Space] PAUSE" in dl_plain
    assert "[C / Esc] CANCEL" in dl_plain

    # 3. Pause via Space/P, verify PAUSED banner, Resume via R, Cancel via C, Dismiss via X
    assert deck.handle_key("space") == "download-paused"
    assert deck.download_job.is_paused
    paused_plain = "\n".join(_strip(ln) for ln in tts.render(130, 56))
    assert "PAUSED" in paused_plain
    assert "[R / P / Space] RESUME" in paused_plain

    assert deck.handle_key("char", "r") == "download-resumed"
    assert deck.download_job.stage == "downloading"

    assert deck.handle_key("char", "c") == "download-cancel"
    assert deck.download_job.stage == "cancelled"
    assert deck.handle_key("char", "x") == "download-dismiss"
    assert deck.download_job is None


def test_generated_output_viewer_truecolor_braille_gallery_and_controls(tmp_path) -> None:
    """Generated ComfyUI outputs auto-open in the TUI Viewer across TTS & ROM GENIE with Truecolor/Braille & gallery."""
    from tanukura_tui.braille_art import render_halfblock_image, render_triangulated_braille
    from tanukura_tui.cartridge import builtin_easel_comfyui
    from tanukura_tui.rom_genie import GeneratedOutput
    from tanukura_tui.ui import visual_cell_width

    # Synthesize a crisp 32x16 RGB image buffer
    w_px, h_px = 32, 16
    buf = bytearray()
    for y in range(h_px):
        for x in range(w_px):
            buf.extend((int(30 + 6 * x), int(80 + 8 * y), 210))

    hb = render_halfblock_image(bytes(buf), w_px, h_px, cols=32, rows=8)
    assert hb.cols == 32 and hb.rows == 8
    assert all(visual_cell_width(ln) == 32 for ln in hb.lines)
    assert any("▀" in ln for ln in hb.lines)
    assert any("\x1b[38;2;" in ln and ";48;2;" in ln for ln in hb.lines)

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    opened_files: list[str] = []
    deck = ConsoleDeckState(library=lib, on_open_output_file=opened_files.append)
    deck.focused = True
    deck.insert(comfy)

    def _out_provider(item: GeneratedOutput, cols: int, rows: int, mode: str):
        if mode == "braille":
            return render_triangulated_braille(bytes(buf), w_px, h_px, cols=min(cols, 32), rows=min(rows, 8), source_path=item.file_path)
        return render_halfblock_image(bytes(buf), w_px, h_px, cols=min(cols, 32), rows=min(rows, 8), source_path=item.file_path)

    out1 = GeneratedOutput(
        file_path=str(tmp_path / "Anima_00001.png"),
        cheat_code="1991-001E",
        cheat_name="Anima: Anime Text to Image",
        prompt="cyberpunk tanuki samurai under neon rain",
        seed=424242,
        width=1024,
        height=1024,
        steps=30,
        cfg=4.0,
        elapsed_s=9.4,
        model_name="Anima Preview 3",
    )
    out2 = GeneratedOutput(
        file_path=str(tmp_path / "Anima_00002.png"),
        cheat_code="1991-001E",
        cheat_name="Anima: Anime Text to Image",
        prompt="shrine lantern moonlit sakura garden",
        seed=999999,
        width=1024,
        height=1024,
        steps=30,
        cfg=4.0,
        elapsed_s=8.8,
        model_name="Anima Preview 3",
    )

    deck.show_generated_output(out1)
    deck.show_generated_output(out2)
    assert deck.output_viewer.visible is True
    assert deck.output_viewer.current() == out2

    tts = TtsPanel(deck, output_preview_provider=_out_provider)
    tts_plain = "\n".join(_strip(ln) for ln in tts.render(130, 56))
    assert "GENERATED OUTPUT VIEWER (1/2) · TRUECOLOR ▀" in tts_plain
    assert "Anima_00002.png" in tts_plain
    assert "seed 999999" in tts_plain
    assert "▀" in tts_plain

    # Toggle to BRAILLE mode with [M]
    assert deck.handle_key("char", "m") == "edit"
    rg = RomGeniePanel(deck, library=lib, output_preview_provider=_out_provider)
    rg.selected_cart_id = comfy.cart_id
    rg_plain = "\n".join(_strip(ln) for ln in rg.render(140, 62))
    assert "GENERATED OUTPUT VIEWER (1/2) · BRAILLE 3-PT" in rg_plain
    assert any(0x2800 <= ord(ch) <= 0x28FF for ch in rg_plain)

    # Cycle gallery with Right arrow -> out1, open full-res with [O], close with [Esc], reopen with [V]
    assert deck.handle_key("right") == "nav"
    assert deck.output_viewer.current() == out1
    assert deck.handle_key("char", "o") == "select"
    assert opened_files == [out1.file_path]
    assert deck.handle_key("escape") == "menu-back"
    assert deck.output_viewer.visible is False
    assert deck.handle_key("char", "v") == "select"
    assert deck.output_viewer.visible is True


def test_console_deck_state_change_callback_and_snapshot_lifecycle(tmp_path) -> None:
    """`on_state_change` fires on insert/boot/cheat/shutdown/eject and exposes accurate `deck_state_dict()`."""
    from tanukura_tui.cartridge import builtin_easel_comfyui

    lib = CartridgeLibrary(tmp_path)
    comfy = builtin_easel_comfyui()
    lib.save(comfy)

    snapshots: list[dict] = []
    deck = ConsoleDeckState(library=lib, on_state_change=lambda d: snapshots.append(d.deck_state_dict()))

    assert deck.deck_state_dict()["power_state"] == "empty"
    deck.insert(comfy)
    assert snapshots[-1]["seated"] is True
    assert snapshots[-1]["cart_id"] == comfy.cart_id
    assert snapshots[-1]["power_state"] == "seated_off"

    deck.boot()
    assert snapshots[-1]["power_state"] == "online"
    assert snapshots[-1]["booted"] is True

    if len(comfy.cheat_codes) >= 2:
        deck.select_cheat_code(comfy.cheat_codes[1].code)
        assert snapshots[-1]["active_cheat_code"] == comfy.cheat_codes[1].code

    deck.shutdown()
    assert snapshots[-1]["power_state"] == "seated_off"
    assert snapshots[-1]["booted"] is False

    deck.eject()
    assert snapshots[-1]["seated"] is False
    assert snapshots[-1]["power_state"] == "empty"


def test_unsloth_forge_cart_rom_genie_workshop_and_manifest_prompt(tmp_path) -> None:
    """`UNSLOTH-FORGE` persists cleanly, exposes Unsloth Workshop knobs & auto-prompts downloads when base weights are missing."""
    from tanukura_tui.cartridge import builtin_unsloth_forge
    from tanukura_tui.rom_genie import (
        CheatModelDep,
        ModelPipelinePlan,
        ModelResolutionItem,
        default_cheat_codes_for_application,
    )

    lib = CartridgeLibrary(tmp_path)
    cart = builtin_unsloth_forge()
    assert cart.application == "unsloth"
    assert cart.safety.preserve_warm_cluster is True
    assert len(cart.cheat_codes) == 11
    assert len(default_cheat_codes_for_application("unsloth")) == 11

    # Verify Phi-4-mini (3.8B) continuity/lore auditors & Llama 3.2 (1B/3B) dialogue recipes
    cont = cart.cheat_by_code("1337-A0D1")
    lore = cart.cheat_by_code("C0DE-4380")
    llama3b = cart.cheat_by_code("1985-3B00")
    llama1b = cart.cheat_by_code("1985-1B00")
    assert cont is not None and cont.setting("base_model") == "unsloth/Phi-4-mini-instruct"
    assert lore is not None and lore.setting("base_model") == "unsloth/Phi-4-mini-instruct"
    assert llama3b is not None and llama3b.setting("base_model") == "unsloth/Llama-3.2-3B-Instruct"
    assert llama1b is not None and llama1b.setting("base_model") == "unsloth/Llama-3.2-1B-Instruct"

    # Persist to TOML & reload losslessly
    lib.save(cart)
    reloaded = CartridgeLibrary(tmp_path).get(cart.cart_id)
    assert reloaded is not None
    assert reloaded.application == "unsloth"
    assert len(reloaded.cheat_codes) == 11

    # ROM Genie Workshop renders dedicated Unsloth knobs & persists edits
    deck = ConsoleDeckState(library=lib)
    rg = RomGeniePanel(deck=deck, library=lib)
    rg.selected_cart_id = cart.cart_id
    rg.focused = True
    rg.focus_zone = "workshop"

    field_keys = [f.key for f in rg._fields()]
    assert "unsloth_base_model" in field_keys
    assert "unsloth_method" in field_keys
    assert "unsloth_quant" in field_keys
    assert "unsloth_lora_r" in field_keys
    assert "unsloth_export" in field_keys
    assert "unsloth_role" in field_keys

    # Cycle base_model, method, and lora_r and verify persistence in `.cart.toml`
    rg.cursor = field_keys.index("unsloth_base_model")
    assert rg.handle_key("right") == "edit"
    rg.cursor = field_keys.index("unsloth_method")
    assert rg.handle_key("right") == "edit"
    rg.cursor = field_keys.index("unsloth_lora_r")
    assert rg.handle_key("right") == "edit"

    updated_cart = lib.get(cart.cart_id)
    assert updated_cart is not None
    active_c = updated_cart.cheat_by_code(cart.active_cheat_code)
    assert active_c is not None
    assert active_c.setting("base_model") != "Qwen3-4B-Instruct-2507"
    assert active_c.setting("method") == "sft_lora_bf16"
    assert active_c.setting("lora_r") == "64"
    assert active_c.setting("lora_alpha") == "64"
    assert active_c.models[0].name == active_c.setting("base_model")

    # ConsoleDeckState automatically opens the download prompt for `application == "unsloth"` when base model is missing!
    missing_dep = CheatModelDep("unsloth/Qwen3-1.7B", "llm/safetensors", url="https://huggingface.co/unsloth/Qwen3-1.7B", size_gb=3.4)
    fake_plan = ModelPipelinePlan(
        cart_id=cart.cart_id,
        cheat_code=cart.active_cheat_code,
        vault_root=str(tmp_path),
        vault_free_gb=500.0,
        vault_total_gb=1000.0,
        required_download_gb=3.4,
        has_disk_space=True,
        items=(
            ModelResolutionItem(
                dep=missing_dep,
                status="missing",
                vault_path=str(tmp_path / "llm" / "safetensors" / "Qwen3" / "Qwen3-1.7B"),
                size_gb=3.4,
                message="not in vault",
            ),
        ),
        summary="1 missing (~3.4G) — confirm download?",
    )
    deck_prompt = ConsoleDeckState(library=lib, on_resolve_models=lambda _s, _c: fake_plan)
    deck_prompt.insert(cart)
    assert deck_prompt.download_job is not None
    assert deck_prompt.download_job.stage == "confirm"
    assert deck_prompt.download_job.cart_id == cart.cart_id




