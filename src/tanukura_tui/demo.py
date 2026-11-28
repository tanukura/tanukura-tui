"""Interactive showcase demo CLI (`uv run tanukura-tui [--dashboard] [--snapshot]`) for `tanukura-tui`.

Showcases the domain-agnostic `tanukura-tui` framework with a fun, realistic **2-node NVIDIA DGX Spark
Tensor-Parallel (`TP=2`) Dojo** (`128 GB` Unified LPDDR5x RAM + `4.0 TB` NVMe each = `256 GB` RAM / `8.0 TB`
Vault) serving **`Samuri-Ronin-v1.0`** (`Prefill` max `250,000 tok/s` · `Decode` max `1,200 tok/s`).
"""

from __future__ import annotations

import argparse
import json
import random
import time
from typing import Any

from tanukura_tui.actions import ActionContext, DashboardAction
from tanukura_tui.app import ScreenContext, TuiApp, TuiCard, TuiItem, TuiSection
from tanukura_tui.dashboard import DashboardSpec, DashboardView, TileSpec
from tanukura_tui.datasource import MetricBuffer, PollingSource, RingBuffer
from tanukura_tui.rules import SeverityRule
from tanukura_tui.widgets import (
    DataTableTile,
    GaugeItem,
    GaugeTile,
    LogEntry,
    LogStreamTile,
    TableColumn,
    TimeSeriesTile,
    TopologyNode,
    TopologyTile,
)

MODEL_NAME = "Samuri-Ronin-v1.0"
SPARK_RAM_GB = 128.0
SPARK_DISK_TB = 4.0
DECODE_MAX_TPS = 1200.0
PREFILL_MAX_TPS = 250000.0


def simulate_ronin_inference_step(
    step: int,
    rng: random.Random,
    *,
    tp_degree: int = 2,
    mem_pressure: bool = False,
    forced_burst: bool = False,
) -> tuple[float, float]:
    """Generate realistic `(decode_tps, prefill_tps)` for `Samuri-Ronin-v1.0` on `TP=2` DGX Sparks.

    Real LLM telemetry signature:
    - **Prefill (`0 .. 250,000 tok/s`)**: Sharp prompt-ingestion spikes (`155k..246k tok/s`) when a large
      context/diff hits the tensor cores, separated by low `4k..22k tok/s` inter-turn / tool-output valleys.
    - **Decode (`0 .. 1,200 tok/s`)**: Brief dip during compute-bound prefill saturation, followed by a high
      speculative-decode plateau (`860..1,165 tok/s`) that gently tapers with KV-cache growth before an idle valley.
    """
    tp_scale = 1.0 if tp_degree >= 2 else 0.52
    pressure_pen = 0.86 if mem_pressure else 1.0
    cycle = step % 14

    if forced_burst or cycle == 2:
        # Massive multi-file prompt slash hitting GB10 tensor cores!
        prefill = rng.uniform(195_000.0, 246_500.0) * tp_scale * pressure_pen
        decode = rng.uniform(340.0, 490.0) * tp_scale * pressure_pen
    elif cycle == 3:
        # Tail of prompt chunk ingestion transitioning into first-token decode surge
        prefill = rng.uniform(118_000.0, 168_000.0) * tp_scale * pressure_pen
        decode = rng.uniform(820.0, 990.0) * tp_scale * pressure_pen
    elif 4 <= cycle <= 9:
        # High-speed speculative decode plateau with realistic KV-cache length taper
        kv_taper = 1.0 - (cycle - 4) * 0.038
        prefill = (rng.uniform(28_000.0, 52_000.0) if cycle == 7 else rng.uniform(4_500.0, 14_500.0)) * tp_scale
        decode = rng.uniform(1010.0, 1175.0) * kv_taper * tp_scale * pressure_pen
    elif 10 <= cycle <= 11:
        # Finishing generation stream
        prefill = rng.uniform(3_000.0, 9_500.0) * tp_scale
        decode = rng.uniform(620.0, 810.0) * tp_scale * pressure_pen
    else:
        # Brief inter-turn pause / awaiting next agent tool call
        prefill = rng.uniform(1_800.0, 7_200.0) * tp_scale
        decode = rng.uniform(140.0, 265.0) * tp_scale

    return (
        round(min(DECODE_MAX_TPS, max(0.0, decode)), 1),
        round(min(PREFILL_MAX_TPS, max(0.0, prefill)), 0),
    )


def build_demo_app(*, start_in_dashboard: bool = False, **kwargs: object) -> TuiApp:
    """Create the interactive `tanukura-tui` 2-Spark `Samuri-Ronin-v1.0` Dojo showcase."""
    rng = random.Random(1600)
    init_decode: list[float] = []
    init_prefill: list[float] = []
    for s_i in range(44):
        d_val, p_val = simulate_ronin_inference_step(s_i, rng, tp_degree=2, mem_pressure=(s_i > 34))
        init_decode.append(d_val)
        init_prefill.append(p_val)

    decode_tps_buf = MetricBuffer(56, init_decode, label="Decode", unit=" tok/s")
    prefill_tps_buf = MetricBuffer(56, init_prefill, label="Prefill", unit=" tok/s")

    event_ring: RingBuffer[LogEntry] = RingBuffer(
        120,
        [
            LogEntry(
                "21:00:01",
                "OK",
                "tp2-dojo",
                f"2x DGX Spark QSFP56 link locked (256GB Unified RAM · 8.0TB NVMe) -> {MODEL_NAME}",
                {"model": MODEL_NAME, "tp_degree": 2, "ram_gb_each": 128, "disk_tb_each": 4.0},
            ),
            LogEntry(
                "21:00:04",
                "INFO",
                "ronin-kv",
                f"{MODEL_NAME} prefill burst hit 241,800 tok/s; speculative decode cruising ~1,090 tok/s",
                {"prefill_max": 250000, "decode_max": 1200},
            ),
            LogEntry(
                "21:00:09",
                "WARN",
                "dgx-spark-02",
                "polkitd + wireplumber RSS leak at 121.6/128 GB ('x' reclaim RAM · 'b' katana burst)",
                {"node": "dgx-spark-02", "ram_used_gb": 121.6, "ram_total_gb": 128.0},
            ),
        ],
    )

    spark_nodes: list[dict[str, Any]] = [
        {
            "id": "spark-01",
            "name": "dgx-spark-01",
            "tp_role": "TP0-Katana",
            "status": "online",
            "ram_gb": 108.4,
            "ram_total_gb": SPARK_RAM_GB,
            "disk_tb": 2.9,
            "disk_total_tb": SPARK_DISK_TB,
            "rdma_gbps": 191,
            "model": MODEL_NAME,
        },
        {
            "id": "spark-02",
            "name": "dgx-spark-02",
            "tp_role": "TP1-Wakizashi",
            "status": "warning",
            "ram_gb": 121.6,
            "ram_total_gb": SPARK_RAM_GB,
            "disk_tb": 2.9,
            "disk_total_tb": SPARK_DISK_TB,
            "rdma_gbps": 164,
            "model": MODEL_NAME,
        },
    ]
    sim_state = {"step": 44, "burst_queued": False}

    def _poll_spark_telemetry() -> dict[str, Any]:
        sim_state["step"] += 1
        active_sparks = [n for n in spark_nodes if n["status"] != "standby"]
        tp_deg = len(active_sparks)
        mem_press = any(float(n["ram_gb"]) > 118.0 for n in active_sparks)
        burst = bool(sim_state["burst_queued"])
        sim_state["burst_queued"] = False

        if tp_deg == 0:
            dec_tps, pre_tps = 0.0, 0.0
        else:
            dec_tps, pre_tps = simulate_ronin_inference_step(
                sim_state["step"],
                rng,
                tp_degree=tp_deg,
                mem_pressure=mem_press,
                forced_burst=burst,
            )
        decode_tps_buf.record(dec_tps)
        prefill_tps_buf.record(pre_tps)
        return {"decode_tps": dec_tps, "prefill_tps": int(pre_tps), "tp_degree": tp_deg}

    telemetry_src = PollingSource("ronin_tp2_telemetry", _poll_spark_telemetry, interval_s=1.0)

    app = TuiApp(
        f"Tanukura TUI · {MODEL_NAME} on 2x DGX Spark TP",
        brand_glyph="侍",
        initial_state={
            "edge_cache": True,
            "canary_guard": True,
            "telemetry": False,
            "targets": ["dgx-spark-01", "dgx-spark-02"],
            "release_tag": MODEL_NAME,
            "restarts": 0,
        },
        **kwargs,  # type: ignore[arg-type]
    )

    @app.screen("main", root=not start_in_dashboard)
    def main_screen(ctx: ScreenContext) -> list[TuiSection]:
        return [
            TuiSection(
                "機能",
                "SAMURI-RONIN DOJO SWITCHES (Space toggles)",
                [
                    TuiItem(
                        "Zero-Copy 4TB NVMe Safetensors Cache",
                        description="Direct mmap across both 4TB DGX Spark vaults",
                        toggle=bool(ctx.state["edge_cache"]),
                        brand_glyph="侍",
                        on_toggle=lambda c: c.state.__setitem__("edge_cache", not c.state["edge_cache"]),
                        preview=lambda: TuiCard(
                            heading="RONIN VAULT",
                            title=f"{ctx.state['release_tag']} · Dual-Spark TP=2",
                            badge="ACTIVE" if ctx.state["edge_cache"] else "BYPASSED",
                            subtitle="2x DGX Spark (128 GB Unified RAM + 4.0 TB NVMe each = 256 GB / 8.0 TB)",
                            fields=[
                                ("Model", str(ctx.state["release_tag"])),
                                ("Prefill Ceiling", "250,000 tok/s (TP=2 Tensor Burst)"),
                                ("Decode Ceiling", "1,200 tok/s (Speculative Katana Stream)"),
                                ("Active Sparks", f"{len(ctx.state['targets'])}/2 ({len(ctx.state['targets']) * 128} GB RAM · {len(ctx.state['targets']) * 4} TB Disk)"),
                            ],
                            bullets=[
                                "Press Space to flip ON/OFF (watch the Wagara canvas pulse Red -> Blue!)",
                                "Open the Dojo Command Center below to watch live Decode & Prefill scopes",
                                "Press 't' anytime to switch Look Styles (Bento, Urushi, Wagara, Shōji)",
                            ],
                            footer_hint="Space toggles · Enter opens details",
                        ),
                    ),
                    TuiItem(
                        "Ronin Auto-Yield Priority Gate",
                        description="Yield batch jobs when interactive prompts strike",
                        toggle=bool(ctx.state["canary_guard"]),
                        brand_glyph="侍",
                        on_toggle=lambda c: c.state.__setitem__("canary_guard", not c.state["canary_guard"]),
                        preview=TuiCard(
                            heading="SPARK AUTO-YIELD",
                            title="Interactive Katana Priority Gate",
                            badge="ARMED" if ctx.state["canary_guard"] else "OFF",
                            fields=[("Interconnect", "Direct QSFP56 200GbE TP=2"), ("Switch Latency", "< 8 ms")],
                        ),
                    ),
                    TuiItem(
                        "Speculative Multi-Token Draft Telemetry",
                        description="Log eagle/medusa draft acceptance per turn",
                        toggle=bool(ctx.state["telemetry"]),
                        brand_glyph="侍",
                        on_toggle=lambda c: c.state.__setitem__("telemetry", not c.state["telemetry"]),
                    ),
                ],
            ),
            TuiSection(
                "操作",
                "DOJO COMMAND CENTER & WORKFLOWS (Enter opens)",
                [
                    TuiItem(
                        f"Open {ctx.state['release_tag']} TP=2 Command Center...",
                        description="2x 128GB/4TB Sparks · 1,200 Decode · 250k Prefill",
                        icon="⚔",
                        icon_role="primary",
                        preview=TuiCard(
                            heading="DOJO COMMAND CENTER",
                            title=f"{ctx.state['release_tag']} on 2x DGX Spark",
                            badge="TP=2 · 256GB · 8TB",
                            bullets=[
                                "Real-time Decode scope (0–1,200 tok/s) & Prefill burst scope (0–250,000 tok/s)",
                                "Floating Bento layout so Wagara shaders & Craft Themes shine around tiles",
                                "Press 'b' for a 128k Katana Prompt Burst, or 'x' to reclaim Unified RAM",
                            ],
                            footer_hint="Press Enter to enter the Dojo Command Center",
                        ),
                        on_select=lambda c: c.push("command_center"),
                    ),
                    TuiItem(
                        "Configure Dual-Spark TP=2 Ring...",
                        description="Select active DGX Spark nodes",
                        icon="▸",
                        icon_role="action",
                        preview=lambda: TuiCard(
                            heading="TENSOR PARALLEL PAIR",
                            title="Dual DGX Spark Selection",
                            badge=f"TP={len(ctx.state['targets'])}",
                            bullets=[f"{n} (128 GB RAM · 4.0 TB NVMe)" for n in ctx.state["targets"]] or ["No Sparks selected"],
                            footer_hint="Press Enter to configure TP pair",
                        ),
                        on_select=lambda c: _pick_sparks(c),
                    ),
                    TuiItem(
                        f"Rename Loaded Model ({ctx.state['release_tag']})...",
                        description="Inline model-name prompt workflow",
                        icon="✎",
                        icon_role="focus",
                        on_select=lambda c: _edit_model(c),
                    ),
                    TuiItem(
                        "Inspect Dojo Manifest (Formatted ↔ JSON 'j')",
                        description="Scrollable spec pager with 'j' JSON toggle",
                        icon="≡",
                        icon_role="secondary",
                        on_select=lambda c: c.pager(
                            f"{ctx.state['release_tag']} Manifest",
                            json.dumps({"model": ctx.state["release_tag"], "state": ctx.state, "sparks": spark_nodes}, indent=2),
                            allow_json_toggle=True,
                        ),
                    ),
                    app.appearance_studio_item(),
                ],
            ),
        ]

    @app.dashboard(
        "command_center",
        title=f"{MODEL_NAME} · 2x DGX Spark TP=2 Dojo",
        sources=[telemetry_src],
        root=start_in_dashboard,
    )
    def command_center_dashboard(ctx: ScreenContext) -> DashboardSpec:
        def _fire_katana_burst(_act_ctx: ActionContext) -> str:
            sim_state["burst_queued"] = True
            telemetry_src.poll_now()
            p_now = int(prefill_tps_buf.stats().latest)
            ts = time.strftime("%H:%M:%S")
            event_ring.append(
                LogEntry(
                    ts,
                    "OK",
                    "katana-burst",
                    f"{ctx.state['release_tag']} sliced 128k context @ {p_now:,} tok/s prefill!",
                )
            )
            return f"Katana burst: {p_now:,} tok/s prefill!"

        def _toggle_spark_tp(act_ctx: ActionContext) -> str:
            row = act_ctx.target
            if not isinstance(row, dict):
                return "Select a Spark node"
            node = next((n for n in spark_nodes if n["id"] == row["id"]), None)
            if node is None:
                return "Spark node not found"
            nxt = "standby" if node["status"] != "standby" else "online"
            node["status"] = nxt
            node["rdma_gbps"] = 0 if nxt == "standby" else 190
            tp_cnt = sum(1 for n in spark_nodes if n["status"] != "standby")
            telemetry_src.poll_now()
            ts = time.strftime("%H:%M:%S")
            mode_lbl = f"TP={tp_cnt} ({tp_cnt * 128}GB)" if tp_cnt > 0 else "OFFLINE"
            event_ring.append(LogEntry(ts, "INFO", node["name"], f"Switched -> {nxt} · {ctx.state['release_tag']} now {mode_lbl}"))
            return f"{node['name']} -> {nxt} ({mode_lbl})"

        def _reclaim_and_resync_spark(act_ctx: ActionContext) -> str:
            row = act_ctx.target
            if not isinstance(row, dict):
                return "Select a Spark node"
            node = next((n for n in spark_nodes if n["id"] == row["id"]), None)
            reclaimed = 0.0
            if node is not None:
                before_ram = float(node["ram_gb"])
                node["ram_gb"] = min(before_ram, 96.2)
                reclaimed = max(2.4, round(before_ram - float(node["ram_gb"]), 1))
                node["status"] = "online"
                node["rdma_gbps"] = 194
            ctx.state["restarts"] = int(ctx.state.get("restarts", 0)) + 1
            telemetry_src.poll_now()
            ts = time.strftime("%H:%M:%S")
            event_ring.append(
                LogEntry(
                    ts,
                    "OK",
                    str(row.get("name")),
                    f"Reclaimed {reclaimed:.1f} GB Unified RAM -> {ctx.state['release_tag']} full speed!",
                )
            )
            return f"Reclaimed {reclaimed:.1f}GB on {row.get('name')}"

        burst_act = DashboardAction("katana_burst", "b", "katana burst", _fire_katana_burst)
        toggle_act = DashboardAction("toggle_tp", " ", "join/drain TP", _toggle_spark_tp)
        reclaim_act = DashboardAction(
            "reclaim_spark",
            "x",
            "reclaim RAM",
            _reclaim_and_resync_spark,
            confirm="Banish leaked daemons & reclaim Unified RAM on '{name}' ({tp_role})?",
            dry_run_fn=lambda r: (
                f"1. Drain & cap leaked host daemons on {r['name']} ({r['ram_gb']:.1f}/128 GB)\n"
                f"2. Keep {MODEL_NAME} 4.0 TB NVMe weights pinned in mmap\n"
                f"3. Re-lock QSFP56 200GbE TP=2 katana link"
            ),
            guard="status != 'standby'",
        )

        def _gauges() -> list[GaugeItem]:
            active = [n for n in spark_nodes if n["status"] != "standby"]
            ram_used = sum(float(n["ram_gb"]) for n in active)
            ram_cap = max(SPARK_RAM_GB, len(active) * SPARK_RAM_GB)
            disk_used = sum(float(n["disk_tb"]) for n in spark_nodes)
            disk_cap = len(spark_nodes) * SPARK_DISK_TB
            avg_rdma = sum(float(n["rdma_gbps"]) for n in active) / max(1, len(active)) if active else 0.0
            return [
                GaugeItem("Unified RAM (2x128G)", round(ram_used, 1), ram_cap, " GB", warn_ratio=0.84, crit_ratio=0.94),
                GaugeItem("NVMe Vault (2x4TB)", round(disk_used, 1), disk_cap, " TB", warn_ratio=0.80, crit_ratio=0.92),
                GaugeItem("QSFP56 TP=2 Link", round(avg_rdma, 0), 200.0, " Gbps", warn_ratio=0.88, crit_ratio=0.97),
            ]

        def _fleet_table_rows() -> list[dict[str, Any]]:
            return [
                {
                    **n,
                    "model": str(ctx.state["release_tag"]),
                    "ram_cell": f"{n['ram_gb']:.1f}/128G",
                    "disk_cell": f"{n['disk_tb']:.1f}/4.0T",
                }
                for n in spark_nodes
            ]

        def _topology() -> list[TopologyNode]:
            return [
                TopologyNode(
                    id=n["id"],
                    name=f"{n['name']} · {n['tp_role']}",
                    status="ok" if n["status"] == "online" else ("warning" if n["status"] == "warning" else "off"),
                    metric=f"{n['ram_gb']:.1f}/128GB · {n['disk_tb']:.1f}/4.0TB",
                    subtitle=f"{ctx.state['release_tag']} · QSFP56 {n['rdma_gbps']}Gbps",
                    meta=n,
                )
                for n in spark_nodes
            ]

        # View 1: Spacious 2x2 Floating Bento Grid so Wagara background shaders & Craft Themes breathe around the cards!
        overview = DashboardView(
            "Ronin TP=2",
            kanji="剣術",
            tiles=[
                TileSpec(
                    "decode_chart",
                    TimeSeriesTile(
                        f"DECODE · {ctx.state['release_tag']}",
                        decode_tps_buf,
                        kanji="斬撃",
                        unit=" tok/s",
                        min_val=0.0,
                        max_val=DECODE_MAX_TPS,
                        warn_above=1080.0,
                        fill=False,
                        role="focus",
                        actions=[burst_act],
                    ),
                    col_span=6,
                    min_height=8,
                    max_height=10,
                    flex_height=1,
                ),
                TileSpec(
                    "prefill_chart",
                    TimeSeriesTile(
                        f"PREFILL · {ctx.state['release_tag']}",
                        prefill_tps_buf,
                        kanji="閃光",
                        unit=" tok/s",
                        min_val=0.0,
                        max_val=PREFILL_MAX_TPS,
                        warn_above=215000.0,
                        fill=False,
                        role="secondary",
                        actions=[burst_act],
                    ),
                    col_span=6,
                    min_height=8,
                    max_height=10,
                    flex_height=1,
                ),
                TileSpec(
                    "fleet",
                    DataTableTile(
                        "2x DGX SPARK DOJO (128GB · 4TB)",
                        [
                            TableColumn("name", "SPARK", width=13, flex=1),
                            TableColumn("tp_role", "BLADE", width=13),
                            TableColumn("status", "STATE", width=9, is_status=True),
                            TableColumn("ram_cell", "RAM", width=10, align="right"),
                            TableColumn("disk_cell", "DISK", width=9, align="right"),
                        ],
                        _fleet_table_rows,
                        kanji="双璧",
                        row_rule=SeverityRule(warn_if="ram_gb > 116", error_if="ram_gb > 124"),
                        on_select=lambda row, c: c.pager(
                            f"DGX Spark · {row['name']} ({MODEL_NAME})",
                            json.dumps(row, indent=2),
                            allow_json_toggle=True,
                        ),
                        actions=[toggle_act, reclaim_act, burst_act],
                    ),
                    col_span=7,
                    min_height=7,
                    max_height=8,
                    flex_height=1,
                ),
                TileSpec(
                    "events",
                    LogStreamTile("DOJO TELEMETRY SCROLL", event_ring, kanji="巻物", actions=[burst_act]),
                    col_span=5,
                    min_height=7,
                    max_height=8,
                    flex_height=1,
                ),
            ],
        )

        # View 2: Dual-Spark 256GB RAM / 8TB Vault Meters + Topology Matrix
        topology_view = DashboardView(
            "Vault & Fabric",
            kanji="構成",
            tiles=[
                TileSpec(
                    "gauges",
                    GaugeTile("256GB UNIFIED RAM & 8TB NVME POOL", _gauges, kanji="容量"),
                    col_span=6,
                    min_height=8,
                    max_height=9,
                    flex_height=1,
                ),
                TileSpec(
                    "mesh",
                    TopologyTile(
                        "CLUSTER TOPOLOGY MATRIX (2x DGX SPARK)",
                        _topology,
                        kanji="陣形",
                        on_select=lambda nd, c: c.pager(f"Spark · {nd.name}", json.dumps(dict(nd.meta), indent=2), allow_json_toggle=True),
                        actions=[reclaim_act, burst_act],
                    ),
                    col_span=6,
                    min_height=8,
                    max_height=9,
                    flex_height=1,
                ),
            ],
        )
        return DashboardSpec(views=[overview, topology_view], global_actions=[burst_act])

    def _pick_sparks(c: ScreenContext) -> None:
        picked = c.checklist(
            "Select Active DGX Spark TP Pair",
            [
                ("dgx-spark-01", "dgx-spark-01 (TP0-Katana)", f"128 GB Unified RAM · 4.0 TB NVMe · {MODEL_NAME}"),
                ("dgx-spark-02", "dgx-spark-02 (TP1-Wakizashi)", f"128 GB Unified RAM · 4.0 TB NVMe · {MODEL_NAME}"),
            ],
            initial_selected=c.state["targets"],
        )
        if picked is not None:
            c.state["targets"] = picked

    def _edit_model(c: ScreenContext) -> None:
        val = c.prompt("Set Active Model Name", placeholder=MODEL_NAME, initial=str(c.state["release_tag"]))
        if val:
            c.state["release_tag"] = val

    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=f"Tanukura TUI · {MODEL_NAME} on 2x DGX Spark TP Showcase")
    parser.add_argument("--dashboard", "-d", action="store_true", help="Boot directly into the Samuri-Ronin TP=2 Dojo")
    parser.add_argument("--snapshot", action="store_true", help="Print a single dashboard frame to stdout and exit")
    args = parser.parse_args(argv)

    app = build_demo_app(start_in_dashboard=bool(args.dashboard))
    if args.snapshot:
        for line in app.render_snapshot("command_center"):
            print(line)
        return
    app.run()


if __name__ == "__main__":
    main()
