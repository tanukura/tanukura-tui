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

## Install & Uninstall (the whole stack, one command each)

Two scripts in this folder drive the Code Puppy / MCP integration — and, more importantly,
take it all back out again:

```powershell
python install.py                   # Code Puppy + every detected harness
python install.py --status          # audit only: what is actually installed?
python install.py --project .       # project-scoped Code Puppy plugin

python uninstall.py                 # remove everything the install wrote
python uninstall.py --dry-run       # list it first, touch nothing
python uninstall.py --project .     # also the project-scoped copy
python uninstall.py --keep-settings # keep the loadout and settings
python uninstall.py --purge         # also delete Bento's runtime state
```

`install.py` delegates to `tanukura-bento-suite` (`bento install`), the one installer that
knows where each harness keeps its config. Pass `--suite <dir>` or set `TANUKURA_BENTO_SUITE`
when that checkout is not a sibling folder.

It also aliases `pup` to `tanukura-pup` in every PowerShell profile it finds — appended as a
marked block at the end of the file. A `pup` you defined yourself is never touched: PowerShell
lets the last `Set-Alias` win, and uninstalling pulls the block out again, so your definition
takes the name back. Set `TANUKURA_NO_PUP_ALIAS=1` to leave your profiles alone.

`uninstall.py` is the opposite on purpose: standard library only, no venv, no `uv sync`, no
installed package, and it never imports `tanukura_bento`. If the takeover broke, this is the
way out, so it must not depend on anything it is removing. It clears:

- the Code Puppy plugin directory — user scope *and* every `--project` scope;
- `config.db`: the `plugins`, `plugin_requirements`, `approved_files` and `settings` rows;
- the `tanukura-bento` MCP server entry in every harness config (JSON, JSONC and Codex TOML),
  leaving every other server and setting untouched;
- the skill and slash-command files it wrote (`skills/tanukura-bento`, `commands/tanukura.md`);
- every shim Bento recorded in its own `installation.json` (plus the conventional names), and
  the `tanukura-pup` shim next to `pup`;
- the `pup` → `tanukura-pup` alias block from every PowerShell profile the install recorded
  (or from `$PROFILE` when that record is gone), handing `pup` back to whatever you had;
- `loadout.json` and `~/.code_puppy/tanukura` (your theme, cartridges and settings) unless you
  pass `--keep-settings`.

Config files are rewritten atomically, so an interrupted run cannot truncate one. A JSONC file
whose comments cannot survive the rewrite is copied to `<name>.tanukura-backup` first and the
copy is reported. Bento's runtime state (`hub.db`, receipts, telemetry) is **reported, not
deleted** — add `--purge` for a scorched-earth revert. A file it cannot delete is reported and
the rest still runs. Deleting a plugin folder by hand is not the same thing — it leaves the
`config.db` rows, the SHA-256 approvals and the MCP entries behind, in Code Puppy and in every
other harness.

---

### Optional add-on: tanukura-tensor

[tanukura-tensor](https://github.com/tanukura/tanukura-tensor) routes Code Puppy's requests across
local GPUs and a GB10 cluster and feeds the drawer's tensor panel. It installs and backs out on its own;
this is the one-line way to fetch it (newest tag, else the default branch):

```bash
tanukura-tensor-addon install      # or: python -m tanukura_tui.tensor_addon install [--ref vX.Y.Z]
tanukura-tensor-addon status
tanukura-tensor-addon uninstall    # runs its uninstall.py, then removes the clone it made
```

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

## Troubleshooting

### Code Puppy's chat screen takes over and never lets you back out

Symptom — every keystroke prints the same traceback and nothing works:

```
TypeError: BentoEditorMixin.feed() takes 2 positional arguments but 3 were given
...
File "...\pydantic_ai_pax\ui\prompt\prompt_keys.py", line 218, in dispatch
    self.feed(name, key_data)
```

Cause: `pax` calls `feed(name, key_data)` — two arguments after `self`. The Bento takeover
used to replace that method with a one-argument version, so every key raised before `pax`
saw it, including the ones that quit. The only way out was closing the terminal.

Getting out of it:

| Press | What it does |
| --- | --- |
| `Ctrl+C` while a turn is running | Cancels the turn; press it again within two seconds to quit |
| `Ctrl+C` on an idle prompt | Quits straight away |
| `Ctrl+D` on an empty prompt | Toggles the GPU drawer — it does **not** quit |
| `Ctrl+D` with text in the prompt | Deletes forward, as in `pax` |
| `Esc` | Does **not** quit — it dismisses, or rewinds the conversation on a second press |

Turn the takeover off without uninstalling anything:

```powershell
$env:TANUKURA_NO_TUI_TAKEOVER = "1"
```

Start Code Puppy again. Splash, spinners, drawer, GPU panel and `/tanukura` keep working —
only the chat-screen takeover backs off.

The fix ships in `tanukura-bento`: the takeover is chrome only. It forces `pax`'s full screen,
pins the Bento title bar on the terminal's first row, and splits the window while the drawer is
out — `pax` is told the chat's width, so the transcript, the draft and the footer stay in the
left pane, and the takeover stamps the gutter, the divider and the drawer down the right-hand
columns after every paint. Closing the drawer hands `pax` the whole width back. On a terminal
too narrow to split, the drawer falls back to `pax`'s `panel` callback — the rows above the
queue — so it still rides above the editor.
`frame()`, `paint()` and the buffer stay `pax`'s, which is what makes `/` command completions,
a wrapped draft that scrolls with the cursor, bracketed paste and diff-based repaints behave
exactly as they do without the takeover. The one key the takeover owns is `Ctrl+D` on an empty
prompt, because the status row offers it as the drawer shortcut. A drawer that fails to draw
costs you the drawer, not the prompt.

### Removing the plugin — deleting the folder is not enough

Dropping `~/.code_puppy/plugins/tanukura` by hand leaves two records behind:

- the `tanukura` plugin row in `~/.code_puppy/config.db`, still pointing at a module that no
  longer exists;
- the SHA-256 approval in `approved_files`, recorded for a plugin installed with `--project`.

From this folder, one command clears all of it — the plugin directory, the `config.db` row,
the approval, the MCP entry in every harness, the shims and the settings folder:

```powershell
python uninstall.py --dry-run               # see exactly what would go, touch nothing
python uninstall.py                         # do it
python uninstall.py --project .\repo        # include a project-scoped plugin
python uninstall.py --keep-settings         # keep your loadout and settings
python uninstall.py --purge                 # and Bento's runtime state (hub, receipts)
```

`python install.py --status` audits what is installed. The lower-level `bento` CLI does the
same per harness if you only want one of them (`bento uninstall --project .\repo`).

### `pydantic-ai-pax` is not installed

`tanukura-tui` stays zero-dependency; the `pax` adapter is optional. `apply_theme_to_pax()`
and `sync_theme_from_pax()` both raise `ImportError` when `pydantic_ai_pax` is missing, so
guard them:

```python
from tanukura_tui.pax import apply_theme_to_pax, is_pax_installed, sync_theme_from_pax

if is_pax_installed():
    sync_theme_from_pax()
    apply_theme_to_pax("urushi-vermilion")
```

The `/plugins` settings menu only appears when the host (Code Puppy v1.0+ / Pax) is present.

---

## License

MIT License ([LICENSE](LICENSE)).
