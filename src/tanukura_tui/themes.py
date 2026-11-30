"""Tanukura · Bento TUI Color Themes (5 built-in + custom) & Traditional Japanese Wagara (和柄) Backgrounds.

Includes:
- 5 Built-in Japanese Craft Color Themes (`urushi-vermilion` [Default], `kinpaku-gold`, `aizome-indigo`,
  `matcha-moss`, `yozakura-plum`) + full user-defined Custom Theme support (protected built-ins).
- 5 Traditional Japanese Geometric Wagara Background Patterns (`seigaiha` [Default], `asanoha`, `shippo`,
  `kikko`, `kagome`) + `muji` solid obsidian option, precomputed as seamless 1-cell Unicode Braille tiles.
- 42-line Web-UI-Style Bento Showcase Card renderer (`render_appearance_bento_card`) for right-pane previewing
  and independent right-pane scroll testing.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

_HEX_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")

# Braille bit mapping: (dx, dy) in 2x4 subpixel grid -> Unicode Braille bitmask
_BRAILLE_BITS: dict[tuple[int, int], int] = {
    (0, 0): 0x01,
    (0, 1): 0x02,
    (0, 2): 0x04,
    (0, 3): 0x40,
    (1, 0): 0x08,
    (1, 1): 0x10,
    (1, 2): 0x20,
    (1, 3): 0x80,
}


def normalize_hex_color(raw: str, fallback: str = "#E03E26") -> str:
    """Validate and normalize `#RRGGBB` uppercase hex string."""
    s = (raw or "").strip()
    if not _HEX_COLOR_RE.match(s):
        return fallback.upper()
    clean = s.lstrip("#").upper()
    return f"#{clean}"


def scale_hex_brightness(hex_color: str, factor: float) -> str:
    """Scale RGB channels of `#RRGGBB` by `factor` (clamped to `0..255`)."""
    norm = normalize_hex_color(hex_color, "#23232A").lstrip("#")
    r = max(0, min(255, int(round(int(norm[0:2], 16) * factor))))
    g = max(0, min(255, int(round(int(norm[2:4], 16) * factor))))
    b = max(0, min(255, int(round(int(norm[4:6], 16) * factor))))
    return f"#{r:02X}{g:02X}{b:02X}"


def derive_canvas_fade_pair(canvas_grey_hex: str) -> tuple[str, str]:
    """Derive `(canvas_mid, canvas_near_black)` from `canvas_grey_hex` for the 1-char proximity fade."""
    return (
        scale_hex_brightness(canvas_grey_hex, 0.72),
        scale_hex_brightness(canvas_grey_hex, 0.48),
    )


def wcag_contrast_on_black(hex_color: str) -> float:
    """Compute WCAG 2.x relative luminance contrast ratio against `#000000`."""
    norm = normalize_hex_color(hex_color, "#FFFFFF").lstrip("#")
    channels = []
    for i in (0, 2, 4):
        v = int(norm[i : i + 2], 16) / 255.0
        channels.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    lum = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return round((lum + 0.05) / 0.05, 2)


# ---------------------------------------------------------------------------
# Color Theme Specification & 5 Default Japanese Craft Themes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BentoTheme:
    """Complete color token palette for the Tanukura · Bento TUI."""

    id: str
    name: str
    kanji: str
    subtitle: str
    lore: str
    primary: str             # Structural frame lines, active Bento border, 狸/印 seal
    cream: str               # Headings, active labels, keycaps
    secondary: str           # Preset diamonds ◆ & preset card accents
    focus: str               # Active row pointer `>` & interactive highlights
    action: str              # Function launcher `▸` & sync `↻` icons
    canvas_grey: str         # Open-space Wagara pattern (dist >= 3)
    canvas_mid: str          # 2-cell transition shade (dist == 2)
    canvas_near_black: str   # 1-character halo next to Bentos/lines/text (dist == 1)
    builtin: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kanji": self.kanji,
            "subtitle": self.subtitle,
            "lore": self.lore,
            "primary": self.primary,
            "cream": self.cream,
            "secondary": self.secondary,
            "focus": self.focus,
            "action": self.action,
            "canvas_grey": self.canvas_grey,
            "canvas_mid": self.canvas_mid,
            "canvas_near_black": self.canvas_near_black,
            "builtin": self.builtin,
        }


DEFAULT_THEME_ID = "urushi-vermilion"
DEFAULT_BACKGROUND_ID = "seigaiha"

BUILTIN_THEMES: dict[str, BentoTheme] = {
    "urushi-vermilion": BentoTheme(
        id="urushi-vermilion",
        name="Urushi Vermilion",
        kanji="漆朱",
        subtitle="Canonical Hanko Vermilion & Torinoko Washi Cream (Default)",
        lore=(
            "Inspired by traditional Japanese cinnabar lacquerware (Shu-nuri) and "
            "carved vermilion hanko seals stamped onto handmade Torinoko cream paper."
        ),
        primary="#E03E26",
        cream="#F4E3C1",
        secondary="#FB923C",
        focus="#22D3EE",
        action="#60A5FA",
        canvas_grey="#23232A",
        canvas_mid="#19191F",
        canvas_near_black="#111115",
        builtin=True,
    ),
    "kinpaku-gold": BentoTheme(
        id="kinpaku-gold",
        name="Kinpaku Gold Leaf",
        kanji="金箔",
        subtitle="Kanazawa Maki-e Gold Leaf, Terracotta & Sumi Ivory",
        lore=(
            "Modeled after Kanazawa Kinpaku gold-leaf inlays dusted over black Ro-iro "
            "urushi lacquer—matching Tanukura's desktop hardware console rail."
        ),
        primary="#D9B978",
        cream="#F2EBDD",
        secondary="#E07A5F",
        focus="#FBBF24",
        action="#93C5FD",
        canvas_grey="#29241B",
        canvas_mid="#1D1A13",
        canvas_near_black="#12100C",
        builtin=True,
    ),
    "aizome-indigo": BentoTheme(
        id="aizome-indigo",
        name="Aizome Indigo Dye",
        kanji="藍染",
        subtitle="Tokushima Awa Indigo, Frosted Linen & Wisteria Violet",
        lore=(
            "Draws from fermented sukumo indigo vats of Tokushima—crisp Ai-Asagi "
            "structural lines paired with cool woven linen and twilight wisteria."
        ),
        primary="#38BDF8",
        cream="#E2E8F0",
        secondary="#A78BFA",
        focus="#67E8F9",
        action="#818CF8",
        canvas_grey="#1B2432",
        canvas_mid="#131A24",
        canvas_near_black="#0C1118",
        builtin=True,
    ),
    "matcha-moss": BentoTheme(
        id="matcha-moss",
        name="Matcha & Cedar",
        kanji="抹茶",
        subtitle="Uji Bamboo Green, Hinoki Cypress Cream & Yuzu Gold",
        lore=(
            "Evokes a quiet Kyoto roji tea garden after rain—fresh Wakatake bamboo "
            "rules, warm Uji parchment, celadon glaze, and bright yuzu accents."
        ),
        primary="#4ADE80",
        cream="#ECF3E4",
        secondary="#FBBF24",
        focus="#2DD4BF",
        action="#86EFAC",
        canvas_grey="#1B2820",
        canvas_mid="#131D17",
        canvas_near_black="#0C130F",
        builtin=True,
    ),
    "yozakura-plum": BentoTheme(
        id="yozakura-plum",
        name="Yozakura Blossom",
        kanji="夜桜",
        subtitle="Lantern-Lit Night Cherry Blossom, Ume Plum & Moonlight",
        lore=(
            "Captures lantern-lit cherry blossoms against a midnight sumi sky—warm "
            "sakura-gami cream text framed by rose lacquer and ume-murasaki plum."
        ),
        primary="#F472B6",
        cream="#FDF2F8",
        secondary="#C084FC",
        focus="#FDA4AF",
        action="#93C5FD",
        canvas_grey="#2A1E27",
        canvas_mid="#1E151C",
        canvas_near_black="#130E12",
        builtin=True,
    ),
}


#: Non-protected theme presets: selectable like a builtin, but outside the five protected craft
#: palettes, so they can be overridden or dropped without tripping the builtin guard.
PRESET_THEMES: dict[str, BentoTheme] = {
    "sumi-e": BentoTheme(
        id="sumi-e",
        name="Sumi-e Ink Wash",
        kanji="墨絵",
        subtitle="Pine-Soot Sumi Ink, Washi Paper & Vermilion Seal",
        lore=(
            "Monochrome Zen brushwork: pine-soot sumi ink washes graded across washi "
            "paper, with a single vermilion hanko seal as the only chromatic accent."
        ),
        primary="#E5E7EB",
        cream="#F5F2EA",
        secondary="#9CA3AF",
        focus="#D4D4D8",
        action="#DC2626",
        canvas_grey="#222226",
        canvas_mid="#17171A",
        canvas_near_black="#0E0E10",
        builtin=False,
    ),
}

#: Every theme resolvable by id: the five protected builtins plus the preset gallery.
THEME_PRESETS: dict[str, BentoTheme] = {**BUILTIN_THEMES, **PRESET_THEMES}


def build_custom_theme_from_dict(theme_id: str, raw: dict[str, Any]) -> BentoTheme:
    """Hydrate and sanitize a user-defined custom theme dictionary."""
    base = BUILTIN_THEMES[DEFAULT_THEME_ID]
    primary = normalize_hex_color(str(raw.get("primary") or base.primary), base.primary)
    cream = normalize_hex_color(str(raw.get("cream") or base.cream), base.cream)
    secondary = normalize_hex_color(str(raw.get("secondary") or base.secondary), base.secondary)
    focus = normalize_hex_color(str(raw.get("focus") or base.focus), base.focus)
    action = normalize_hex_color(str(raw.get("action") or base.action), base.action)
    c_grey = normalize_hex_color(str(raw.get("canvas_grey") or base.canvas_grey), base.canvas_grey)
    auto_mid, auto_near = derive_canvas_fade_pair(c_grey)
    c_mid = normalize_hex_color(str(raw.get("canvas_mid") or auto_mid), auto_mid)
    c_near = normalize_hex_color(str(raw.get("canvas_near_black") or auto_near), auto_near)

    return BentoTheme(
        id=theme_id,
        name=str(raw.get("name") or theme_id),
        kanji=str(raw.get("kanji") or "自定")[:4],
        subtitle=str(raw.get("subtitle") or f"User custom palette ({primary} / {cream})"),
        lore=str(
            raw.get("lore")
            or "Custom craftsman palette stored in your shared Tanukura · Bento profile."
        ),
        primary=primary,
        cream=cream,
        secondary=secondary,
        focus=focus,
        action=action,
        canvas_grey=c_grey,
        canvas_mid=c_mid,
        canvas_near_black=c_near,
        builtin=False,
    )


# ---------------------------------------------------------------------------
# Traditional Japanese Wagara (和柄) Background Generators (Precomputed Tiles)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WagaraBackgroundSpec:
    """Metadata and precomputed 1-cell Braille tile for a Japanese Wagara background style."""

    id: str
    name: str
    kanji: str
    subtitle: str
    lore: str
    tile: tuple[tuple[str, ...], ...]


def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _rasterize_braille_tile(
    cols: int,
    rows: int,
    predicate: Any,
) -> tuple[tuple[str, ...], ...]:
    out: list[tuple[str, ...]] = []
    for r in range(rows):
        row_chars: list[str] = []
        for c in range(cols):
            mask = 0
            for dy in range(4):
                py = r * 4 + dy
                for dx in range(2):
                    px = c * 2 + dx
                    if predicate(px, py):
                        mask |= _BRAILLE_BITS[(dx, dy)]
            row_chars.append(chr(0x2800 + mask) if mask else " ")
        out.append(tuple(row_chars))
    return tuple(out)


def _tile_seigaiha() -> tuple[tuple[str, ...], ...]:
    """青海波 Seigaiha: Staggered 4-ring concentric ocean wave arches."""
    tile_cols, tile_rows = 24, 12
    w_period = float(tile_cols * 2)
    h_step = float(tile_rows * 4) / 4.0
    radius = w_period * 0.49
    y_aspect = 1.08
    ring_fracs = (0.26, 0.51, 0.75, 0.98)

    def _hit(px: int, py: int) -> bool:
        base_k = int(math.floor(py / h_step))
        for k in range(base_k + 3, base_k - 4, -1):
            cy = k * h_step + h_step
            offset_x = (w_period * 0.5) if (k % 2) else 0.0
            cx = round((px - offset_x) / w_period) * w_period + offset_x
            dist = math.hypot(px - cx, (py - cy) * y_aspect)
            if dist <= radius:
                return any(abs(dist - radius * frac) <= 0.62 for frac in ring_fracs)
        return False

    return _rasterize_braille_tile(tile_cols, tile_rows, _hit)


def _build_seigaiha_horizon_lut() -> tuple[tuple[tuple[int, int, float] | None, ...], ...]:
    """Precompute `(k_rel, ring_idx, local_u)` for a `6-row × 24-col` Seigaiha supercell (`2` horizons).

    Because `6` terminal rows = `24` subdots = `2 * h_step` (one even + one odd horizon) and `24` cols = `w_period`,
    for ANY screen cell `(col, row)`:
      `horizon_k = (row // 6) * 2 + k_rel`
    uniquely identifies the exact single horizontal row of 4-ring wave arches owning `(col, row)` in O(1) time!
    """
    w_period = 48.0
    h_step = 12.0
    radius = w_period * 0.49
    y_aspect = 1.08
    ring_fracs = (0.26, 0.51, 0.75, 0.98)

    rows_lut: list[tuple[tuple[int, int, float] | None, ...]] = []
    for r_mod in range(6):
        row_entries: list[tuple[int, int, float] | None] = []
        for c_mod in range(24):
            best: tuple[int, int, float] | None = None
            for dy in range(4):
                py = r_mod * 4 + dy
                base_k = int(math.floor(py / h_step))
                for dx in range(2):
                    px = c_mod * 2 + dx
                    for k in range(base_k + 3, base_k - 4, -1):
                        cy = k * h_step + h_step
                        offset_x = (w_period * 0.5) if (k % 2) else 0.0
                        cx = round((px - offset_x) / w_period) * w_period + offset_x
                        dist = math.hypot(px - cx, (py - cy) * y_aspect)
                        if dist <= radius:
                            for r_idx, frac in enumerate(ring_fracs):
                                if abs(dist - radius * frac) <= 0.62:
                                    local_u = max(-1.0, min(1.0, (px - cx) / radius))
                                    if best is None or k > best[0] or (k == best[0] and r_idx > best[1]):
                                        best = (k, r_idx, local_u)
                                    break
                            break
            row_entries.append(best)
        rows_lut.append(tuple(row_entries))
    return tuple(rows_lut)


_SEIGAIHA_HORIZON_LUT: tuple[tuple[tuple[int, int, float] | None, ...], ...] = _build_seigaiha_horizon_lut()


def seigaiha_cell_horizon_meta(col: int, row: int) -> tuple[int, int, float] | None:
    """Return `(horizon_k, ring_idx_0_to_3, local_u_neg1_to_pos1)` for Seigaiha cell `(col, row)`, or `None`."""
    entry = _SEIGAIHA_HORIZON_LUT[row % 6][col % 24]
    if entry is None:
        return None
    k_rel, ring_idx, local_u = entry
    return (row // 6) * 2 + k_rel, ring_idx, local_u


def _tile_asanoha() -> tuple[tuple[str, ...], ...]:
    """麻の葉 Asanoha: Traditional 6-pointed geometric hemp-leaf star lattice."""
    # Rectangular periodic supercell for triangular lattice: W = 24 subdots (12 cols), H = 40 subdots (10 rows)
    tile_cols, tile_rows = 12, 10
    w_cell = float(tile_cols * 2)    # 24.0
    h_cell = float(tile_rows * 4)    # 40.0 (two staggered triangle rows of height 20.0)
    half_w = w_cell * 0.5            # 12.0
    row_h = h_cell * 0.5             # 20.0

    def _in_triangle(px: float, py: float, ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> bool:
        # Check distance to any of the 3 outer edges OR any of the 3 internal spokes to centroid!
        gx, gy = (ax + bx + cx) / 3.0, (ay + by + cy) / 3.0
        for x1, y1, x2, y2 in (
            (ax, ay, bx, by),
            (bx, by, cx, cy),
            (cx, cy, ax, ay),
            (ax, ay, gx, gy),
            (bx, by, gx, gy),
            (cx, cy, gx, gy),
        ):
            if _point_to_segment_dist(px, py, x1, y1, x2, y2) <= 0.56:
                return True
        return False

    # Pre-list vertices across a 3x3 neighborhood of periodic cells so edges wrap seamlessly
    tris: list[tuple[float, float, float, float, float, float]] = []
    for iy in range(-1, 3):
        y0 = iy * row_h
        y1 = (iy + 1) * row_h
        shift0 = half_w if (iy % 2) else 0.0
        shift1 = half_w if ((iy + 1) % 2) else 0.0
        for ix in range(-1, 3):
            ax = ix * w_cell + shift0
            bx = (ix + 1) * w_cell + shift0
            cx_dn = ix * w_cell + shift1
            dx_dn = (ix + 1) * w_cell + shift1
            if iy % 2 == 0:
                tris.append((ax, y0, bx, y0, cx_dn + half_w, y1))
                tris.append((bx, y0, cx_dn + half_w, y1, dx_dn + half_w, y1))
            else:
                tris.append((ax, y0, cx_dn, y1, dx_dn, y1))
                tris.append((ax, y0, bx, y0, dx_dn, y1))

    def _hit(px: int, py: int) -> bool:
        fx, fy = float(px % int(w_cell)), float(py % int(h_cell))
        return any(_in_triangle(fx, fy, *t) for t in tris)

    return _rasterize_braille_tile(tile_cols, tile_rows, _hit)


def _tile_shippo() -> tuple[tuple[str, ...], ...]:
    """七宝 Shippō: Seven Treasures interlocking circles forming 4-pointed star petals."""
    tile_cols, tile_rows = 12, 6
    step = 24.0  # 12 cols * 2 = 24 subdots; 6 rows * 4 = 24 subdots -> exact square circle grid!
    radius = step * 0.5  # Radius 12, centers at (0,0) and (12,12) interlock by R!
    centers = [
        (ix * 12.0, iy * 12.0)
        for ix in range(-1, 4)
        for iy in range(-1, 4)
        if (ix + iy) % 2 == 0
    ]

    def _hit(px: int, py: int) -> bool:
        fx, fy = float(px % 24), float(py % 24)
        for cx, cy in centers:
            d = math.hypot(fx - cx, fy - cy)
            if abs(d - radius) <= 0.60 or abs(d - 1.8) <= 0.55:
                return True
        return False

    return _rasterize_braille_tile(tile_cols, tile_rows, _hit)


def _tile_kikko() -> tuple[tuple[str, ...], ...]:
    """亀甲 Kikkō: Tortoiseshell double-walled hexagonal samurai armor tessellation."""
    # Hex grid periodic box: W = 24 subdots (12 cols), H = 40 subdots (10 rows, two staggered hex rows of 20)
    tile_cols, tile_rows = 12, 10
    w_p, h_p = 24.0, 40.0
    centers: list[tuple[float, float]] = []
    for row_i in range(-1, 4):
        cy = row_i * 20.0
        ox = 12.0 if (row_i % 2) else 0.0
        for col_i in range(-1, 3):
            centers.append((col_i * 24.0 + ox, cy))

    def _hex_ring(fx: float, fy: float, cx: float, cy: float, r_outer: float) -> bool:
        verts = [
            (
                cx + r_outer * math.cos(math.pi / 6.0 + k * math.pi / 3.0),
                cy + r_outer * math.sin(math.pi / 6.0 + k * math.pi / 3.0),
            )
            for k in range(6)
        ]
        for k in range(6):
            x1, y1 = verts[k]
            x2, y2 = verts[(k + 1) % 6]
            if _point_to_segment_dist(fx, fy, x1, y1, x2, y2) <= 0.56:
                return True
        return False

    def _hit(px: int, py: int) -> bool:
        fx, fy = float(px % int(w_p)), float(py % int(h_p))
        for cx, cy in centers:
            if _hex_ring(fx, fy, cx, cy, 13.4) or _hex_ring(fx, fy, cx, cy, 7.6):
                return True
        return False

    return _rasterize_braille_tile(tile_cols, tile_rows, _hit)


def _tile_kagome() -> tuple[tuple[str, ...], ...]:
    """籠目 Kagome: Traditional woven bamboo tri-hexagonal 6-pointed star lattice."""
    tile_cols, tile_rows = 12, 10
    w_p, h_p = 24.0, 40.0
    # Three infinite families of parallel woven bamboo slats (horizontal + +/-60 deg diagonals)
    lines: list[tuple[float, float, float, float]] = []
    for k in range(-4, 6):
        y_line = k * 10.0 + 5.0
        if k % 2 == 0:
            lines.append((-24.0, y_line, 48.0, y_line))
    # Diagonal families passing through lattice midpoints so triangles & hexagons alternate cleanly
    for k in range(-6, 8):
        x0 = k * 12.0
        lines.append((x0 - 24.0, -40.0, x0 + 24.0, 40.0))
        lines.append((x0 + 24.0, -40.0, x0 - 24.0, 40.0))

    def _hit(px: int, py: int) -> bool:
        fx, fy = float(px % int(w_p)), float(py % int(h_p))
        return any(_point_to_segment_dist(fx, fy, x1, y1, x2, y2) <= 0.52 for x1, y1, x2, y2 in lines)

    return _rasterize_braille_tile(tile_cols, tile_rows, _hit)


WAGARA_BACKGROUNDS: dict[str, WagaraBackgroundSpec] = {
    "seigaiha": WagaraBackgroundSpec(
        id="seigaiha",
        name="Seigaiha · Ocean Waves",
        kanji="青海波",
        subtitle="Staggered 4-ring concentric wave arches (Default)",
        lore=(
            "Ancient Heian court motif of boundless calm ocean waves—symbolizing "
            "lasting peace, resilience, and auspicious continuity across Tanukura."
        ),
        tile=_tile_seigaiha(),
    ),
    "asanoha": WagaraBackgroundSpec(
        id="asanoha",
        name="Asanoha · Hemp Star",
        kanji="麻の葉",
        subtitle="Six-pointed geometric hemp-leaf star lattice",
        lore=(
            "Crisp radiating six-fold star geometry traditionally carved into kumiko "
            "woodwork screens—chosen for straight, rapid, unbreakable growth."
        ),
        tile=_tile_asanoha(),
    ),
    "shippo": WagaraBackgroundSpec(
        id="shippo",
        name="Shippō · Seven Treasures",
        kanji="七宝",
        subtitle="Interlocking circles forming four-pointed hanabishi petals",
        lore=(
            "Cloisonné circle tessellation where each ring overlaps four neighbors "
            "to bloom diamond star petals—representing harmony and rich connection."
        ),
        tile=_tile_shippo(),
    ),
    "kikko": WagaraBackgroundSpec(
        id="kikko",
        name="Kikkō · Tortoiseshell",
        kanji="亀甲",
        subtitle="Double-walled hexagonal samurai armor honeycomb",
        lore=(
            "Nested hexagonal plates modeled on longevity tortoiseshell and traditional "
            "yoroi lamellar armor—architectural, structured, and protective."
        ),
        tile=_tile_kikko(),
    ),
    "kagome": WagaraBackgroundSpec(
        id="kagome",
        name="Kagome · Bamboo Weave",
        kanji="籠目",
        subtitle="Tri-hexagonal woven bamboo basket star lattice",
        lore=(
            "Woven split-bamboo craft motif forming interlocking hexagrams around open "
            "hexagonal eyes—traditionally used as a protective ward against harm."
        ),
        tile=_tile_kagome(),
    ),
    "muji": WagaraBackgroundSpec(
        id="muji",
        name="Muji · Pure Sumi Ink",
        kanji="無地",
        subtitle="Unpatterned solid obsidian ground (pattern off)",
        lore=(
            "Quiet, unornamented sumi-ink ground (*Ma* negative space) for maximum "
            "minimalism when zero background texture is desired."
        ),
        tile=((" ",),),
    ),
}


def _build_asanoha_facet_lut() -> tuple[tuple[int | None, ...], ...]:
    """Precompute sequential diamond-facet index `0..3` within each `10-row × 12-col` Asanoha star cell.

    Matches the prismatic facet flow:
      0 = upper-left facet (green in sketch)
      1 = central bridge / upper-right facet (yellow in sketch)
      2 = lower-inner facet (blue in sketch)
      3 = outer-right trailing facet (red in sketch)
    """
    tile = _tile_asanoha()
    lut: list[tuple[int | None, ...]] = []
    for r in range(10):
        row_vals: list[int | None] = []
        y_half = r % 5  # 5 rows per staggered diamond tier
        odd_tier = (r // 5) % 2
        for c in range(12):
            if tile[r][c] == " ":
                row_vals.append(None)
                continue
            # Shift x by 6 cols on odd tiers so every diamond aligns around col 0..11
            cx_rel = (c - (6 if odd_tier else 0)) % 12
            if cx_rel < 3:
                seq = 0  # Left diamond wing (green)
            elif cx_rel < 6:
                seq = 1 if y_half < 3 else 2  # Upper spine (yellow) vs lower-inner facet (blue)
            elif cx_rel < 9:
                seq = 2 if y_half >= 2 else 1  # Inner-right facet (blue) vs upper-right bridge (yellow)
            else:
                seq = 3  # Outer-right wing (red)
            row_vals.append(seq)
        lut.append(tuple(row_vals))
    return tuple(lut)


_ASANOHA_FACET_LUT: tuple[tuple[int | None, ...], ...] = _build_asanoha_facet_lut()


def asanoha_cell_facet_meta(col: int, row: int) -> tuple[int, int, int] | None:
    """Return `(col_band, facet_seq_0_to_3, diamond_tier)` for Asanoha cell `(col, row)`, or `None`."""
    seq = _ASANOHA_FACET_LUT[row % 10][col % 12]
    if seq is None:
        return None
    tier = row // 5
    shifted_col = col - (6 if (tier % 2) else 0)
    col_band = shifted_col // 12
    return col_band, seq, tier


def _build_kikko_hex_lut() -> tuple[tuple[tuple[int, int, int] | None, ...], ...]:
    """Precompute `(hex_col_rel, hex_row_rel, ring_0_inner_1_outer)` for each `10-row × 12-col` Kikkō cell."""
    centers: list[tuple[int, int, float, float]] = []
    for row_i in range(-1, 4):
        cy = row_i * 20.0
        ox = 12.0 if (row_i % 2) else 0.0
        for col_i in range(-1, 3):
            centers.append((col_i, row_i, col_i * 24.0 + ox, cy))

    tile = _tile_kikko()
    lut: list[tuple[tuple[int, int, int] | None, ...]] = []
    for r in range(10):
        row_items: list[tuple[int, int, int] | None] = []
        fy = r * 4.0 + 1.5
        for c in range(12):
            if tile[r][c] == " ":
                row_items.append(None)
                continue
            fx = c * 2.0 + 0.5
            best_c = min(centers, key=lambda item: math.hypot(fx - item[2], fy - item[3]))
            d = math.hypot(fx - best_c[2], fy - best_c[3])
            ring = 0 if d < 10.5 else 1
            row_items.append((best_c[0], best_c[1], ring))
        lut.append(tuple(row_items))
    return tuple(lut)


_KIKKO_HEX_LUT: tuple[tuple[tuple[int, int, int] | None, ...], ...] = _build_kikko_hex_lut()


def kikko_cell_hex_meta(col: int, row: int) -> tuple[int, int, int] | None:
    """Return `(abs_hex_col, abs_hex_row, ring_0_or_1)` for Kikkō cell `(col, row)`, or `None`."""
    entry = _KIKKO_HEX_LUT[row % 10][col % 12]
    if entry is None:
        return None
    hc_rel, hr_rel, ring = entry
    return (col // 12) + hc_rel, (row // 10) * 2 + hr_rel, ring


def wagara_glyph_for_style(style_id: str, col: int, row: int) -> str:
    """Return the deterministic 1-cell Wagara character for `style_id` at `(col, row)`."""
    spec = WAGARA_BACKGROUNDS.get(style_id) or WAGARA_BACKGROUNDS[DEFAULT_BACKGROUND_ID]
    tile = spec.tile
    return tile[row % len(tile)][col % len(tile[0])]
