# tanukura-tui — Agent Guardrails & Contracts

Read the root `../AGENTS.md` first. `tanukura-tui` is a **zero-dependency pure-ANSI/VT100 Python TUI framework** — do NOT add third-party runtime dependencies.

## 1. Do Not Overhaul Working Code
- Make minimal, surgical edits scoped strictly to the user's request.
- Do not redesign themes (`themes.py`), look styles (`styles.py`), Wagara canvas shaders (`ui.py`), or layout engines (`layout.py`, `engine.py`) unless explicitly asked.
- Keep `compute.py` (pure model/state, zero hardware I/O) and `compute_view.py` (pure renderer of `ComputeView`) strictly decoupled.

## 2. Non-Negotiable `COMPUTE` Dashboard Contracts
Agents MUST preserve every one of the following invariants in `src/tanukura_tui/compute.py` and `src/tanukura_tui/compute_view.py`:

1. **Pure Live Mode (No Timeline Bar / No Timeline Zoom):**
   - `ComputePanel` runs purely live in-memory. Do **NOT** re-add `歴 TIMELINE`, `時 TIMELINE ZOOM`, `compute_history.py`, disk JSONL history persistence, or timeline scrubbing unless the user explicitly asks to restore them (archived in `../_backups/compute_timeline_backup/`).
2. **Bento Geometry, Top 24-Row Console Deck & Floating Over Wagara:**
   - Main Bento boxes cap at **120 inner text chars** (`BENTO_MAX_OUTER_WIDTH = 124`), centered horizontally.
   - Row 0 is pushed down by 1 row (`base_top = 1`) so the continuous Wagara background pattern renders across the top margin, side margins, and vertical gaps (**max 4 blank rows** between Bentos).
   - When `console_deck` is attached, ALL telemetry Bentos AND `凡 LEGEND` shift down **24 lines** (`CONSOLE_DECK_OFFSET_ROWS = 24`, starting at row `25`), leaving rows `1..22` for the top-loading `機 CONSOLE DECK` (left) and `選 MENU` (right).
   - Every Bento box (including `機 CONSOLE DECK`, `選 MENU`, `凡 LEGEND`, and `EMULATOR`) MUST float *over* the continuous Wagara canvas via `apply_canvas_circle_pattern(..., protected_rects=protected)` — never push the pattern down or bleed pattern glyphs inside boxes.
3. **Right-Side `選 MENU` & `凡 LEGEND` Bento:**
   - `凡 LEGEND` sits side-by-side on the right at row `25` (shifted down 24 lines under `選 MENU` when Console Deck is active).
   - `凡 LEGEND` MUST **NOT** contain a `CONTROLS` section.
   - `LEVELS` in `凡 LEGEND` MUST include all 5 LED/status colors: **grey (`off`)**, **blue (`ready`)**, **green (`ok/on`)**, **yellow (`warn`)**, **red (`crit`)**.
4. **Cartridge Recipe Protocol (`tanukura.cartridge/v1`), Console Deck & `EMULATOR`:**
   - `cartridge.py` owns the zero-dependency `tanukura.cartridge/v1` `.cart.toml` spec (`3-tier-hybrid`, `tp-cluster`, `single-node`) and flagship built-in **`SAMURAI-KATANA`** (Spark TP2 `DeepSeek-V4.1-Flash-1017` compiler + local `prism-ml/bonsai-27b` executor + `:8766` bridge, with `preserve_warm_cluster = true`).
   - `console_deck.py` renders the empty cartridge bay (`off` grey LED), top-down **slide-in animation** when inserting a cartridge (`SAMURAI-KATANA` name on top lip & front face, colored textured grip glyphs `▓▒░≡`), and 5-state LED (`off`/`ready`/`ok`/`warn`/`crit`).
   - `emulator_view.py` provides the interactive Cartridge Blaster workshop for building & saving custom `.cart.toml` recipes directly into `MENU -> CARTRIDGES`.
4. **Device & TP Group Labels:**
   - Shorten verbose GPU names cleanly (e.g., `NVIDIA GeForce RTX 5060 Ti` -> `RTX 5060 Ti`, never `NVIDIA GeF`).
   - Show served model name on remote Spark/TP devices.
   - Format VRAM >= 100 GB as integer used (`105/121G`) so trailing `G` never clips.
   - Label TP group latency rows as `双 <GROUP>` (e.g., `双 SPARK TP2`), NOT as rank-0 `◈ spark-a`.
5. **Latency & Queue 4-Stage Pipeline:**
   - **Queue**: discrete slots (`▪`/`▫`) flowing into `→ ⚙` with running count (`2/1r`).
   - **TTFT**: NEVER replace with a static idealized bell curve. Must show:
     - Row 1 (`ttft live` / `ttft p50`): live horizontal gauge reacting to `ttft_last_ms`.
     - Row 2 (`ttft dist`): real differential histogram bars (`▁▂▃▄▅▆▇█`) from `ttft_buckets` with bright cream `▼` showing where `ttft_last_ms` landed.
     - Row 3 (`ttft p99`): labeled quantile axis (`p50 ...`, `p95 ...`, `p99 ...`) reserving right-side room so `p99` is never clipped off.
   - **ITL**: Token dots (`■──■`) start **flush-left** at the bar axis; each token-to-token ms value (`14 14 14 ...ms`) sits on the **left directly underneath its own `■──■` gap**, followed by the mini colored sparkline on the right and `steady`/`jitter`/`stutter` + `±spread`.
   - **KV Cache & Pressure**: paged GPU HBM blocks (`┃■■■ ▫▫▫┃`) + `evict` (`──▶ swap (cpu/disk)`) & `preempt` (`──▶ req queue`) aligned at `bar_start`.
6. **Shared Vertical Axes:**
   - Every horizontal meter starts and ends on the exact same left/right columns, and single-value rows (`rps`, `evict`, `preempt`, `tokens`) start on that exact `bar_start` column.

## 3. Verification
Run the full test suite and linter before finishing any change:
```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests/
```
All tests in `tests/test_compute.py` are regression locks for the contracts above — do not weaken them.
