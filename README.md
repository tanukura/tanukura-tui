<div align="center">

<a href="https://github.com/tanukura">
  <img src="docs/assets/tanukura-bento-shield.svg" alt="Tanukura Bento Suite" width="328" />
</a>

<br />

# Tanukura TUI

**Zero-Dependency Pure-ANSI / VT100 Python TUI Framework with Architectural Look Modes, Declarative Workflows &amp; Procedural Wagara Braille Shaders**

<p>
  <a href="https://github.com/tanukura"><img src="https://img.shields.io/badge/Tanukura-TUI_v0.1.0-BA2F1D?style=flat" alt="Tanukura TUI v0.1.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0EA5E9?style=flat" alt="License MIT" /></a>
  <img src="https://img.shields.io/badge/Dependencies-Zero_(Stdlib)-10B981?style=flat" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/Look_Modes-Bento_%C2%B7_Urushi_%C2%B7_Wagara_%C2%B7_Sh%C5%8Dji-7C3AED?style=flat" alt="Look Modes" />
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/Engine-Pure_ANSI_%2F_VT100-009688?style=flat" alt="Pure ANSI / VT100" />
  <img src="https://img.shields.io/badge/Platform-Windows_%C2%B7_macOS_%C2%B7_Linux-F59E0B?style=flat" alt="Cross-Platform" />
  <img src="https://img.shields.io/badge/Canvas-Wagara_Braille_Shaders-D94832?style=flat" alt="Wagara Braille Shaders" />
  <img src="https://img.shields.io/badge/Visibility-Open_Source-52525B?style=flat" alt="Open Source" />
</p>

<p>
  <em>
    The standalone terminal UI framework powering <a href="https://github.com/tanukura"><strong>Tanukura Bento</strong></a>
    and any Python CLI or agentic control plane that wants crisp, zero-dependency split-pane workflows.
  </em>
</p>

</div>

---

## Overview

- **0 Runtime Dependencies** — 100% Python standard library (`>= 3.11`), works identically on Windows (`VT Input` + `msvcrt`), macOS, and Linux (`termios` + `select`), standalone or embedded inside existing `asyncio` agent harnesses.
- **4 Orthogonal Customization Axes:**
  1. **Look / Frame Styles (`styles.py`):**
     - `bento` *(Default)* — Rounded Bento compartments (`╭─ ... ─╮`), connected `───┬───` / `│` / `───┴───` T-rules, `[● ON ]` pills
     - `urushi` — Heavy beveled lacquerware borders (`┏━ ... ━┓`), thick `━━━┳━━━` / `┃` beams, `▐● ON ▌` seal blocks
     - `wagara` — Ornate double-rail kumiko woodwork joinery (`╔═ ... ═╗`), `═══╦═══` / `║` rails, `{● ON }` brackets
     - `shoji` — Airy mitered paper-screen hairlines (`┌─ ... ─┐`) & dashed `┄┄┄┬┄┄┄` / `┆` dividers
  2. **5 Protected Craft Color Themes + Custom User Palettes:** `urushi-vermilion` *(Default)*, `kinpaku-gold`, `aizome-indigo`, `matcha-moss`, `yozakura-plum`, plus `#RRGGBB` custom themes.
  3. **6 Japanese Wagara Braille Canvas Patterns:** `seigaiha` *(Default)*, `asanoha`, `shippo`, `kikko`, `kagome`, and `muji` solid sumi ink — with 4-edge + 1-cell near-black proximity halo around boxes & text.
  4. **Procedural Canvas Shaders:** Single-horizon `Seigaiha` ocean waves, `Asanoha` prismatic diamond cascades, continuous colliding `Shippō` raindrops (`mist` → `sprinkles` → `downpour` red intensity), `1–4` concurrent `Kikkō` kintsugi trails & `Kagome` firefly beams, and a 1-second Vermilion Red selection pulse.
- **Sticky Right-Side Version Footer** (`Tanukura TUI v0.1.0`), fixed-X-coordinate shortcut slots, `Tab` / `Shift+Tab` container cycling, and independent right-pane scrolling (`PgDn`/`PgUp`, `←`/`→`).

---

## Quick Start (Windows PowerShell / macOS / Linux)

```powershell
cd tanukura-tui
uv sync --extra dev
uv run pytest -v
uv run tanukura-tui
```

---

## Build Your Own TUI & Multi-Step Workflows in 25 Lines

```python
from tanukura_tui import ScreenContext, TuiApp, TuiCard, TuiItem, TuiSection

app = TuiApp(
    "Deploy Studio",
    brand_glyph="⚡",
    look_style="bento",              # "bento" | "urushi" | "wagara" | "shoji"
    enable_appearance_studio=True,   # Gives users 't' Look/Theme/Wagara Studio automatically!
    initial_state={"canary": True, "tag": "v1.0.0"},
)

@app.screen("main", root=True)
def main_screen(ctx: ScreenContext) -> list[TuiSection]:
    return [
        TuiSection("環境", "TARGETS", [
            TuiItem(
                "Canary Gate",
                description="Verify rollout metrics before promotion",
                toggle=bool(ctx.state["canary"]),
                on_toggle=lambda c: c.state.__setitem__("canary", not c.state["canary"]),
                preview=lambda: TuiCard(
                    heading="ROLLOUT GATE",
                    title="Canary Verification",
                    badge="ON" if ctx.state["canary"] else "OFF",
                    fields=[("Release Tag", ctx.state["tag"])],
                ),
            ),
        ]),
        TuiSection("操作", "WORKFLOWS", [
            TuiItem(
                f"Set Release Tag ({ctx.state['tag']})...",
                on_select=lambda c: (
                    val := c.prompt("Release Tag", initial=c.state["tag"]),
                    c.state.__setitem__("tag", val) if val else None,
                ),
            ),
            app.appearance_studio_item(),
        ]),
    ]

if __name__ == "__main__":
    app.run()
```

---

## Optional `pydantic-ai-pax` &amp; Code Puppy v1.0 Integration

`tanukura-tui` remains **0-dependency** at runtime (`dependencies = []`), while shipping a built-in [`tanukura_tui.pax`](src/tanukura_tui/pax.py) adapter for **`pydantic-ai-pax`** and **Code Puppy v1.0+**:

- **Bi-Directional Theme Bridge:**
  - `apply_theme_to_pax("urushi-vermilion")` paints `pydantic_ai_pax.ui.rendering.theme` (`SHADES`, `ROLES`, `_SLOTS`, `_BASIC`) with any Tanukura craft palette.
  - `sync_theme_from_pax()` reads the active Pax / Code Puppy `/theme` palette and activates a matching `BentoTheme` inside `tanukura-tui`.
- **Native Pax Plugin &amp; `/plugins` Settings Menu:** Register `PAX_PLUGIN_DECLARATION` (`{"id": "tanukura_tui", "factory": "tanukura_tui.pax:TanukuraTuiPlugin"}`) to expose Look Modes (`bento`, `urushi`, `wagara`, `shoji`), Craft Themes, Wagara patterns, and Shippō rain intensity right inside Pax's `SettingsMenu`.
- **Async Harness Support:** Call `await app.run_async()` to launch any `TuiApp` cleanly from inside an active `asyncio` event loop.

---

## License

MIT License ([LICENSE](LICENSE)).
