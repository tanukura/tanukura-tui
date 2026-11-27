<p align="left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/tanukura-wordmark-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/tanukura-wordmark-light.svg" />
    <img src="docs/assets/tanukura-wordmark-dark.svg" alt="Tanukura" width="312" />
  </picture>
</p>

# Tanukura TUI (`tanukura-tui`)

**Zero-Dependency Pure-ANSI / VT100 Python TUI Framework with Architectural Look Modes (`Bento`, `Urushi`, `Wagara`, `Shōji`), Declarative Workflows, Independent Split-Pane Scrolling & Procedural Braille Shaders**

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

## License

MIT License ([LICENSE](LICENSE)).
