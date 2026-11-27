"""Interactive showcase demo CLI (`uv run tanukura-tui`) for `tanukura-tui`."""

from __future__ import annotations

import json

from tanukura_tui.app import ScreenContext, TuiApp, TuiCard, TuiItem, TuiSection


def build_demo_app(**kwargs: object) -> TuiApp:
    """Create the interactive `tanukura-tui` showcase application."""
    app = TuiApp(
        "Tanukura TUI · Standalone Framework Showcase",
        brand_glyph="狸",
        initial_state={
            "edge_cache": True,
            "canary_guard": True,
            "telemetry": False,
            "targets": ["us-east", "ap-northeast"],
            "release_tag": "v1.4.0",
        },
        **kwargs,  # type: ignore[arg-type]
    )

    @app.screen("main", root=True)
    def main_screen(ctx: ScreenContext) -> list[TuiSection]:
        return [
            TuiSection(
                "機能",
                "FEATURE SWITCHES (Space toggles)",
                [
                    TuiItem(
                        "Edge Cache Acceleration",
                        description="Zero-copy local artifact cache",
                        toggle=bool(ctx.state["edge_cache"]),
                        brand_glyph="狸",
                        on_toggle=lambda c: c.state.__setitem__("edge_cache", not c.state["edge_cache"]),
                        preview=lambda: TuiCard(
                            heading="MODULE STATUS",
                            title="Edge Cache Acceleration",
                            badge="ACTIVE" if ctx.state["edge_cache"] else "STANDBY",
                            subtitle="Sub-millisecond local content-addressed ring buffer",
                            fields=[
                                ("State", "ENABLED" if ctx.state["edge_cache"] else "DISABLED"),
                                ("Targets", ", ".join(ctx.state["targets"]) or "none"),
                                ("Release Tag", str(ctx.state["release_tag"])),
                            ],
                            bullets=[
                                "Press Space to flip ON/OFF (watch the Wagara canvas pulse Red -> Blue!)",
                                "Press 't' anytime to switch Look Styles (Bento, Urushi, Wagara, Shōji)",
                                "Press Tab / Shift+Tab to step forward & backward across sections",
                            ],
                            footer_hint="Space toggles · Enter opens details",
                        ),
                    ),
                    TuiItem(
                        "Deterministic Policy Guard",
                        description="Block unverified mutations before execution",
                        toggle=bool(ctx.state["canary_guard"]),
                        brand_glyph="狸",
                        on_toggle=lambda c: c.state.__setitem__("canary_guard", not c.state["canary_guard"]),
                        preview=TuiCard(
                            heading="SECURITY POLICY",
                            title="Deterministic Policy Guard",
                            badge="ENFORCED",
                            fields=[("Engine", "Pure-Stdlib Evaluator"), ("Latency", "< 0.4 ms")],
                        ),
                    ),
                    TuiItem(
                        "Verbose Wire Telemetry",
                        description="Emit per-frame diagnostic metrics",
                        toggle=bool(ctx.state["telemetry"]),
                        brand_glyph="狸",
                        on_toggle=lambda c: c.state.__setitem__("telemetry", not c.state["telemetry"]),
                    ),
                ],
            ),
            TuiSection(
                "操作",
                "MULTI-STEP WORKFLOWS (Enter opens)",
                [
                    TuiItem(
                        "Configure Deployment Regions...",
                        description="Interactive checklist workflow",
                        icon="▸",
                        icon_role="action",
                        preview=lambda: TuiCard(
                            heading="WORKFLOW",
                            title="Region Checklist Builder",
                            badge=f"{len(ctx.state['targets'])} ACTIVE",
                            bullets=list(ctx.state["targets"]) or ["No regions selected"],
                            footer_hint="Press Enter to select target regions",
                        ),
                        on_select=lambda c: _pick_regions(c),
                    ),
                    TuiItem(
                        f"Set Release Tag ({ctx.state['release_tag']})...",
                        description="Inline text-input prompt workflow",
                        icon="✎",
                        icon_role="focus",
                        on_select=lambda c: _edit_tag(c),
                    ),
                    TuiItem(
                        "Inspect Live Manifest (Formatted ↔ JSON 'j')",
                        description="Scrollable spec pager with 'j' JSON toggle",
                        icon="≡",
                        icon_role="secondary",
                        on_select=lambda c: c.pager(
                            "Deployment Manifest",
                            json.dumps({"state": c.state}, indent=2),
                            allow_json_toggle=True,
                        ),
                    ),
                    app.appearance_studio_item(),
                ],
            ),
        ]

    def _pick_regions(c: ScreenContext) -> None:
        picked = c.checklist(
            "Select Deployment Regions",
            [
                ("us-east", "US-East (Virginia)", "Primary low-latency cluster"),
                ("eu-central", "EU-Central (Frankfurt)", "GDPR sovereign cluster"),
                ("ap-northeast", "AP-Northeast (Tokyo)", "Asia-Pacific edge cluster"),
            ],
            initial_selected=c.state["targets"],
        )
        if picked is not None:
            c.state["targets"] = picked

    def _edit_tag(c: ScreenContext) -> None:
        val = c.prompt("Set Release Tag", placeholder="v1.4.0", initial=str(c.state["release_tag"]))
        if val:
            c.state["release_tag"] = val

    return app


def main() -> None:
    build_demo_app().run()


if __name__ == "__main__":
    main()
