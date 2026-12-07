"""3-point color-triangulated Unicode Braille image renderer (`tanukura-tui`, stdlib only).

Converts any RGB pixel buffer into high-contrast Unicode Braille (`U+2800`..`U+28FF`, 2×4 dots per
terminal cell) colored strictly with **3 triangulated RGB vertices** derived from the image's most
prominent color (Deep Shadow Vertex · Prominent Anchor Vertex · Luminous Highlight Vertex).

Zero external dependencies: pure Python stdlib + `tanukura_tui.ui` ANSI helpers.
"""

from __future__ import annotations

import colorsys
from collections.abc import Sequence
from dataclasses import dataclass

from tanukura_tui.ui import ANSI_RESET

__all__ = [
    "BraillePreview",
    "dominant_prominent_color",
    "render_halfblock_image",
    "render_triangulated_braille",
    "rgb_to_hex",
    "triangulate_color_points",
]

# Unicode Braille dot bit positions for a 2-column × 4-row subpixel cell:
#   (dx=0, dy=0) -> 0x01    (dx=1, dy=0) -> 0x08
#   (dx=0, dy=1) -> 0x02    (dx=1, dy=1) -> 0x10
#   (dx=0, dy=2) -> 0x04    (dx=1, dy=2) -> 0x20
#   (dx=0, dy=3) -> 0x40    (dx=1, dy=3) -> 0x80
_BRAILLE_BITS: tuple[tuple[int, int], ...] = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)


@dataclass(frozen=True)
class BraillePreview:
    """Rendered 3-point triangulated Braille preview of a template thumbnail."""

    lines: tuple[str, ...]
    prominent_rgb: tuple[int, int, int]
    triad_rgb: tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]
    cols: int
    rows: int
    source_path: str = ""

    @property
    def prominent_hex(self) -> str:
        return rgb_to_hex(*self.prominent_rgb)

    @property
    def triad_hex(self) -> tuple[str, str, str]:
        return (
            rgb_to_hex(*self.triad_rgb[0]),
            rgb_to_hex(*self.triad_rgb[1]),
            rgb_to_hex(*self.triad_rgb[2]),
        )


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(r))):02X}{max(0, min(255, int(g))):02X}{max(0, min(255, int(b))):02X}"


def _fg_rgb(rgb: tuple[int, int, int]) -> str:
    return f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def _hsv_to_rgb255(h: float, s: float, v: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def dominant_prominent_color(rgb_bytes: bytes | Sequence[int], width: int, height: int) -> tuple[int, int, int]:
    """Find the most prominent subject color in an RGB buffer, ignoring dark/blown-out background noise.

    Quantizes saturated mid-tone pixels into coarse HSV buckets weighted by saturation & mid-luma
    prominence, then returns the mean RGB of the winning bucket. Falls back cleanly on monochrome images.
    """
    n_pix = max(0, int(width) * int(height))
    if n_pix == 0 or len(rgb_bytes) < n_pix * 3:
        return (230, 126, 75)

    stride = max(1, n_pix // 2400)
    buckets: dict[tuple[int, int, int], list[float]] = {}
    fallback_sum = [0.0, 0.0, 0.0, 0.0]

    for idx in range(0, n_pix, stride):
        base = idx * 3
        r = rgb_bytes[base]
        g = rgb_bytes[base + 1]
        b = rgb_bytes[base + 2]
        luma = 0.299 * r + 0.587 * g + 0.114 * b
        if 18.0 <= luma <= 242.0:
            fallback_sum[0] += r
            fallback_sum[1] += g
            fallback_sum[2] += b
            fallback_sum[3] += 1.0

        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        if v < 0.14 or v > 0.96 or s < 0.18:
            continue
        # Weight vibrant, mid-bright subject pixels highest (peaks around v=0.68, high saturation)
        luma_w = 1.0 - abs(v - 0.65) * 0.7
        weight = (s ** 1.35) * max(0.25, luma_w)
        key = (int(h * 18) % 18, min(3, int(s * 4)), min(3, int(v * 4)))
        acc = buckets.get(key)
        if acc is None:
            buckets[key] = [weight, r * weight, g * weight, b * weight]
        else:
            acc[0] += weight
            acc[1] += r * weight
            acc[2] += g * weight
            acc[3] += b * weight

    if buckets:
        winner = max(buckets.values(), key=lambda x: x[0])
        w_tot = max(1e-6, winner[0])
        return (
            int(round(winner[1] / w_tot)),
            int(round(winner[2] / w_tot)),
            int(round(winner[3] / w_tot)),
        )

    if fallback_sum[3] > 0:
        cnt = fallback_sum[3]
        return (
            int(round(fallback_sum[0] / cnt)),
            int(round(fallback_sum[1] / cnt)),
            int(round(fallback_sum[2] / cnt)),
        )
    return (212, 198, 174)


def triangulate_color_points(
    r: int,
    g: int,
    b: int,
) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    """Round a prominent color into 3 triangulated tonal vertices `(deep, mid_anchor, highlight)`.

    Forms a tight color triangle around the dominant hue (`-18°` cool shadow vertex, rounded
    prominent midtone vertex, `+18°` luminous highlight vertex) so Braille artwork stays cohesive,
    vibrant, and readable on dark terminals.
    """
    h, s, v = colorsys.rgb_to_hsv(max(0, min(255, r)) / 255.0, max(0, min(255, g)) / 255.0, max(0, min(255, b)) / 255.0)
    # Snap hue to clean 15° steps (24-spoke color wheel) so triangulation is crisp & consistent
    h_snap = round(h * 24.0) / 24.0
    is_gray = s < 0.12

    if is_gray:
        low_rgb = _hsv_to_rgb255(h_snap, 0.06, 0.42)
        mid_rgb = _hsv_to_rgb255(h_snap, 0.08, 0.72)
        high_rgb = _hsv_to_rgb255(h_snap, 0.06, 0.96)
        return (low_rgb, mid_rgb, high_rgb)

    s_mid = max(0.42, min(0.92, s))
    v_mid = max(0.58, min(0.84, v))

    # Vertex 1: Deep cool-shifted shadow point (-18° = -0.05 turn)
    low_rgb = _hsv_to_rgb255((h_snap - 0.05) % 1.0, min(0.96, s_mid * 1.08), max(0.30, v_mid * 0.56))
    # Vertex 2: Prominent anchor point (the rounded dominant color)
    mid_rgb = _hsv_to_rgb255(h_snap, s_mid, v_mid)
    # Vertex 3: Warm luminous highlight point (+18° = +0.05 turn, lifted toward warm cream highlight)
    high_rgb = _hsv_to_rgb255((h_snap + 0.05) % 1.0, max(0.18, s_mid * 0.42), max(0.90, min(1.0, v_mid * 1.28)))
    return (low_rgb, mid_rgb, high_rgb)


def _resample_luma_grid(
    rgb_bytes: bytes | Sequence[int],
    src_w: int,
    src_h: int,
    dst_w: int,
    dst_h: int,
) -> list[list[float]]:
    """Area-average RGB pixels into a `dst_h × dst_w` luminance grid in `[0.0, 255.0]` (stdlib only)."""
    grid: list[list[float]] = []
    for dy in range(dst_h):
        y0 = int(dy * src_h / dst_h)
        y1 = max(y0 + 1, int((dy + 1) * src_h / dst_h))
        y1 = min(src_h, y1)
        row: list[float] = []
        for dx in range(dst_w):
            x0 = int(dx * src_w / dst_w)
            x1 = max(x0 + 1, int((dx + 1) * src_w / dst_w))
            x1 = min(src_w, x1)
            acc = 0.0
            cnt = 0
            for sy in range(y0, y1):
                row_off = sy * src_w * 3
                for sx in range(x0, x1):
                    p = row_off + sx * 3
                    acc += 0.299 * rgb_bytes[p] + 0.587 * rgb_bytes[p + 1] + 0.114 * rgb_bytes[p + 2]
                    cnt += 1
            row.append(acc / cnt if cnt else 0.0)
        grid.append(row)
    return grid


def render_triangulated_braille(
    rgb_bytes: bytes | Sequence[int],
    src_w: int,
    src_h: int,
    *,
    cols: int = 38,
    rows: int = 9,
    source_path: str = "",
) -> BraillePreview:
    """Render an RGB image as 3-point color-triangulated Unicode Braille (`cols × rows` terminal cells)."""
    c = max(4, int(cols))
    r = max(2, int(rows))
    pw = c * 2
    ph = r * 4

    prominent = dominant_prominent_color(rgb_bytes, src_w, src_h)
    triad = triangulate_color_points(*prominent)
    sgr_triad = (_fg_rgb(triad[0]), _fg_rgb(triad[1]), _fg_rgb(triad[2]))

    luma = _resample_luma_grid(rgb_bytes, max(1, int(src_w)), max(1, int(src_h)), pw, ph)

    # Auto-stretch contrast using 5th..95th percentiles so both dark and bright templates pop crisply
    flat = sorted(v for row in luma for v in row)
    lo = flat[int(len(flat) * 0.05)] if flat else 0.0
    hi = flat[int(len(flat) * 0.95)] if flat else 255.0
    span = max(24.0, hi - lo)
    norm = [[max(0.0, min(255.0, (val - lo) * 255.0 / span)) for val in row] for row in luma]

    # Floyd-Steinberg error-diffusion dithering for photographic Braille detail
    dither = [row[:] for row in norm]
    dots: list[list[bool]] = [[False] * pw for _ in range(ph)]
    for y in range(ph):
        row_d = dither[y]
        row_b = dots[y]
        for x in range(pw):
            old = row_d[x]
            on = old >= 112.0
            row_b[x] = on
            err = old - (255.0 if on else 0.0)
            if x + 1 < pw:
                row_d[x + 1] += err * (7.0 / 16.0)
            if y + 1 < ph:
                nxt = dither[y + 1]
                if x > 0:
                    nxt[x - 1] += err * (3.0 / 16.0)
                nxt[x] += err * (5.0 / 16.0)
                if x + 1 < pw:
                    nxt[x + 1] += err * (1.0 / 16.0)

    # Pack 2×4 dot cells into Unicode Braille & assign each cell to 1 of the 3 triangulated colors
    out_lines: list[str] = []
    for cy in range(r):
        py0 = cy * 4
        chunks: list[str] = []
        last_tier = -1
        for cx in range(c):
            px0 = cx * 2
            bits = 0
            cell_luma = 0.0
            for dy in range(4):
                by = py0 + dy
                b_pair = _BRAILLE_BITS[dy]
                n_row = norm[by]
                d_row = dots[by]
                cell_luma += n_row[px0] + n_row[px0 + 1]
                if d_row[px0]:
                    bits |= b_pair[0]
                if d_row[px0 + 1]:
                    bits |= b_pair[1]
            ch = chr(0x2800 | bits)
            if bits == 0:
                # Empty cell — keep clean background without extra ANSI churn
                if last_tier != -1:
                    chunks.append(ANSI_RESET)
                    last_tier = -1
                chunks.append(" ")
                continue
            avg_l = cell_luma / 8.0
            tier = 0 if avg_l < 98.0 else (1 if avg_l < 178.0 else 2)
            if tier != last_tier:
                chunks.append(sgr_triad[tier])
                last_tier = tier
            chunks.append(ch)
        if last_tier != -1:
            chunks.append(ANSI_RESET)
        out_lines.append("".join(chunks))

    return BraillePreview(
        lines=tuple(out_lines),
        prominent_rgb=prominent,
        triad_rgb=triad,
        cols=c,
        rows=r,
        source_path=source_path,
    )


def render_halfblock_image(
    rgb_bytes: bytes | Sequence[int],
    src_w: int,
    src_h: int,
    *,
    cols: int = 84,
    rows: int = 28,
    source_path: str = "",
) -> BraillePreview:
    """Render an RGB image using 24-bit Truecolor half-blocks (`▀`: fg=top pixel, bg=bottom pixel).

    Packs 2 vertical pixels per terminal cell (crisp `cols × (rows * 2)` RGB image) with zero
    external dependencies and native compatibility across Windows Terminal / modern ANSI terminals.
    """
    sw = max(1, int(src_w))
    sh = max(1, int(src_h))
    max_c = max(4, int(cols))
    max_r = max(2, int(rows))

    # Preserve source aspect ratio cleanly (each cell is ~1 col wide × 2 pixel rows tall)
    target_w = max_c
    target_h_px = max(2, int(round((sh / sw) * target_w)))
    if target_h_px > max_r * 2:
        target_h_px = max_r * 2
        target_w = max(4, min(max_c, int(round((sw / sh) * target_h_px))))
    if target_h_px % 2 == 1:
        target_h_px = max(2, target_h_px - 1)
    c = target_w
    r = max(1, target_h_px // 2)
    ph = r * 2

    prominent = dominant_prominent_color(rgb_bytes, sw, sh)
    triad = triangulate_color_points(*prominent)

    # Area-average RGB pixels into a `ph × c` grid
    grid: list[list[tuple[int, int, int]]] = []
    for dy in range(ph):
        y0 = int(dy * sh / ph)
        y1 = min(sh, max(y0 + 1, int((dy + 1) * sh / ph)))
        row_px: list[tuple[int, int, int]] = []
        for dx in range(c):
            x0 = int(dx * sw / c)
            x1 = min(sw, max(x0 + 1, int((dx + 1) * sw / c)))
            sr = sg = sb = cnt = 0
            for sy in range(y0, y1):
                off = sy * sw * 3
                for sx in range(x0, x1):
                    p = off + sx * 3
                    sr += rgb_bytes[p]
                    sg += rgb_bytes[p + 1]
                    sb += rgb_bytes[p + 2]
                    cnt += 1
            if cnt:
                row_px.append((sr // cnt, sg // cnt, sb // cnt))
            else:
                row_px.append((0, 0, 0))
        grid.append(row_px)

    out_lines: list[str] = []
    for cy in range(r):
        top_row = grid[cy * 2]
        bot_row = grid[cy * 2 + 1]
        chunks: list[str] = []
        last_pair: tuple[tuple[int, int, int], tuple[int, int, int]] | None = None
        for cx in range(c):
            tr = top_row[cx]
            br = bot_row[cx]
            pair = (tr, br)
            if pair != last_pair:
                chunks.append(f"\x1b[38;2;{tr[0]};{tr[1]};{tr[2]};48;2;{br[0]};{br[1]};{br[2]}m")
                last_pair = pair
            chunks.append("▀")
        chunks.append(ANSI_RESET)
        out_lines.append("".join(chunks))

    return BraillePreview(
        lines=tuple(out_lines),
        prominent_rgb=prominent,
        triad_rgb=triad,
        cols=c,
        rows=r,
        source_path=source_path,
    )
