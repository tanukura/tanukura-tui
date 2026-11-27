"""Beautiful ANSI Governing Standards & Specification Card renderer + syntax-highlighted JSON toggle."""

from __future__ import annotations

import json
import re
import textwrap
from typing import Any

from tanukura_tui.ui import (
    ANSI_BOLD,
    ANSI_NORMAL_INTENSITY,
    ANSI_RESET,
    BORDER_ZINC,
    ICON_BLUE,
    ICON_CYAN,
    ICON_ORANGE,
    STATUS_GREEN,
    STATUS_GREY,
    STATUS_RED,
    TANUKURA_CREAM,
    TANUKURA_RED,
    TEXT_SECONDARY,
    fg_hex,
    paint,
    render_bento_header_box,
    visual_cell_width,
)


def _card_divider_box_top(code: str, title: str, *, width: int = 78) -> str:
    bc = fg_hex(BORDER_ZINC)
    head = (
        f" {fg_hex(TANUKURA_RED)}規格 "
        f"{fg_hex(ICON_ORANGE)}{ANSI_BOLD}[{code}]{ANSI_NORMAL_INTENSITY} "
        f"{fg_hex(TANUKURA_CREAM)}{ANSI_BOLD}{title}{ANSI_NORMAL_INTENSITY}{bc} "
    )
    head_cells = visual_cell_width(head)
    left_d = 3
    right_d = max(3, width - 2 - left_d - head_cells)
    return f"{bc}╭{'─' * left_d}{head}{'─' * right_d}╮{ANSI_RESET}"


def _wrap_field(label: str, value: str, *, label_color: str = TEXT_SECONDARY, val_color: str = TANUKURA_CREAM, width: int = 76) -> list[str]:
    prefix = f"  {paint(label_color, f'{label:<16}')} "
    indent = " " * 19
    wrapped = textwrap.wrap(value, width=max(28, width - 19)) or [value]
    out = [f"{prefix}{paint(val_color, wrapped[0])}"]
    for cont in wrapped[1:]:
        out.append(f"{indent}{paint(val_color, cont)}")
    return out


def _format_single_standard_entry(key_fallback: str, entry: dict[str, Any], *, width: int = 84) -> list[str]:
    std_id = str(entry.get("format_id") or entry.get("standard_id") or key_fallback)
    title = str(entry.get("name") or entry.get("title") or std_id)
    lines: list[str] = [_card_divider_box_top(std_id, title, width=min(width, 86))]

    # Governing / Organizing Body
    bodies = [
        str(entry[k])
        for k in ("organizing_body", "governing_body", "maintaining_body", "creating_body")
        if entry.get(k)
    ]
    # Deduplicate while preserving order
    unique_bodies = list(dict.fromkeys(bodies))
    if unique_bodies:
        lines.extend(_wrap_field("Governing Body :", " · ".join(unique_bodies), val_color=ICON_CYAN, width=width))

    # Normative Spec IDs / Documents / Version
    spec_docs: list[str] = []
    for k in ("standard_ids", "spec_documents"):
        val = entry.get(k)
        if isinstance(val, list):
            spec_docs.extend(str(x) for x in val)
    if entry.get("spec_version"):
        spec_docs.append(f"Version {entry['spec_version']}")
    if entry.get("standard_id") and entry.get("standard_id") != std_id:
        spec_docs.append(str(entry["standard_id"]))
    if spec_docs:
        lines.extend(_wrap_field("Specifications :", " | ".join(spec_docs), val_color=TANUKURA_CREAM, width=width))

    # Extensions & MIME types
    exts = entry.get("extensions") or entry.get("file_extensions") or []
    mimes = entry.get("mime_types") or entry.get("media_types") or []
    meta_chips: list[str] = []
    if isinstance(exts, list) and exts:
        meta_chips.append("Ext: " + ", ".join(str(x) for x in exts))
    if isinstance(mimes, list) and mimes:
        meta_chips.append("MIME: " + ", ".join(str(x) for x in mimes))
    if entry.get("category"):
        meta_chips.append(f"Category: {entry['category']}")
    if entry.get("license_spdx"):
        meta_chips.append(f"License: {entry['license_spdx']}")
    if meta_chips:
        lines.extend(_wrap_field("Classification :", "  ·  ".join(meta_chips), val_color=ICON_ORANGE, width=width))

    # Reference URL
    url = entry.get("spec_url") or entry.get("specification_url")
    if url:
        lines.extend(_wrap_field("Reference URL  :", str(url), val_color=ICON_BLUE, width=width))

    # Purpose / Formula / Magic / Coordinate System / Algorithms
    for field_key, field_lbl in (
        ("purpose", "Purpose        :"),
        ("formula_or_grammar", "Formula / BNF  :"),
        ("magic_description", "Binary Header  :"),
        ("coordinate_system", "Coordinates    :"),
        ("container_type", "Container      :"),
    ):
        if entry.get(field_key):
            lines.extend(_wrap_field(field_lbl, str(entry[field_key]), val_color=TEXT_SECONDARY, width=width))

    if isinstance(entry.get("key_thresholds"), dict) and entry["key_thresholds"]:
        thresh_str = ", ".join(f"{k}={v}" for k, v in entry["key_thresholds"].items())
        lines.extend(_wrap_field("Thresholds     :", thresh_str, val_color=STATUS_GREEN, width=width))

    for list_key, list_lbl in (
        ("supported_algorithms", "Algorithms     :"),
        ("supported_encodings", "Encodings      :"),
        ("supported_color_modes", "Color Modes    :"),
        ("supports_translation_to", "Translates To  :"),
    ):
        val = entry.get(list_key)
        if isinstance(val, list) and val:
            lines.extend(_wrap_field(list_lbl, ", ".join(str(x) for x in val), val_color=TEXT_SECONDARY, width=width))

    # Forbidden constructs highlighted in crimson red!
    forbidden = entry.get("forbidden_constructs")
    if isinstance(forbidden, list) and forbidden:
        lines.append(f"  {paint(STATUS_RED, 'Forbidden       :', bold=True)}")
        for item in forbidden:
            for w in textwrap.wrap(str(item), width=max(30, width - 8)):
                lines.append(f"    {paint(STATUS_RED, '✗')} {paint(TANUKURA_CREAM, w)}")

    # Normative Rules & Invariants
    rules: list[str] = []
    for rk in ("structural_rules", "invariants", "validation_rules", "normative_rules", "key_invariants"):
        rval = entry.get(rk)
        if isinstance(rval, list):
            rules.extend(str(x) for x in rval)
    if rules:
        lines.append(f"  {paint(TANUKURA_CREAM, 'Normative Rules & Invariants:', bold=True)}")
        for rule in rules:
            wrapped_r = textwrap.wrap(rule, width=max(30, width - 8))
            if wrapped_r:
                lines.append(f"    {paint(STATUS_GREEN, '✓')} {paint(TEXT_SECONDARY, wrapped_r[0])}")
                for cont in wrapped_r[1:]:
                    lines.append(f"      {paint(TEXT_SECONDARY, cont)}")

    lines.append(f"{fg_hex(BORDER_ZINC)}╰{'─' * 44}{ANSI_RESET}")
    lines.append("")
    return lines


def render_formatted_standards(
    cartridge_name: str,
    raw_text: str,
    *,
    width: int = 92,
) -> list[str]:
    """Render standards/ontology JSON into structured, color-coded Tanukura Bento spec cards."""
    try:
        data = json.loads(raw_text)
    except Exception:
        return raw_text.splitlines() or ["(empty)"]

    if not isinstance(data, dict):
        return render_highlighted_json(cartridge_name, raw_text)

    standards_obj = data.get("standards")
    if isinstance(standards_obj, dict):
        entries = list(standards_obj.items())
    elif isinstance(standards_obj, list):
        entries = [(str(i + 1), item) for i, item in enumerate(standards_obj) if isinstance(item, dict)]
    elif isinstance(data.get("standard"), dict):
        st_single = data["standard"]
        entries = [(str(st_single.get("standard_id") or "SPEC"), st_single)]
    else:
        entries = []

    count = data.get("count") or data.get("standards_count") or len(entries)
    badge = f"{count} specs" if count else "registry"
    lines = render_bento_header_box(
        "GOVERNING STANDARDS REGISTRY",
        cartridge_name,
        badge,
        min_inner_width=52,
        border_color=TANUKURA_RED,
    )
    lines.append(
        f"  {paint(STATUS_GREEN, '●')} {paint(TANUKURA_CREAM, 'Formatted Specification View', bold=True)}"
        f"  {paint(STATUS_GREY, '·  Press')} {paint(ICON_ORANGE, 'j', bold=True)} "
        f"{paint(STATUS_GREY, 'to switch to Raw JSON')}"
    )
    lines.append("")

    # Optional VM Vanguard Ontology section
    ontology = data.get("ontology")
    if isinstance(ontology, dict) and ontology:
        lines.append(_card_divider_box_top("ONTOLOGY", "Hardware-Isolated VM & Lifecycle Taxonomy", width=min(width, 86)))
        for ok, ov in ontology.items():
            label = ok.replace("_", " ").title() + " :"
            if isinstance(ov, list):
                lines.extend(_wrap_field(label[:16], ", ".join(str(x) for x in ov), val_color=ICON_CYAN, width=width))
            elif isinstance(ov, dict):
                summary = "; ".join(f"{k}: {v}" for k, v in list(ov.items())[:4])
                lines.extend(_wrap_field(label[:16], summary, val_color=TEXT_SECONDARY, width=width))
        lines.append(f"{fg_hex(BORDER_ZINC)}╰{'─' * 44}{ANSI_RESET}")
        lines.append("")

    if entries:
        for key_id, entry in entries:
            if isinstance(entry, dict):
                lines.extend(_format_single_standard_entry(str(key_id), entry, width=width))
        return lines

    # Generic structured dictionary card fallback (for non-standards JSON outputs)
    for k, v in data.items():
        val_str = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
        lines.extend(_wrap_field(f"{k}:", val_str, val_color=TANUKURA_CREAM, width=width))
    return lines


_JSON_KEY_RE = re.compile(r'^(\s*)("[^"]+")(\s*:\s*)(.*)$')


def render_highlighted_json(title: str, raw_text: str) -> list[str]:
    """Render pretty-printed, syntax-tinted JSON with a mode toggle banner."""
    try:
        parsed = json.loads(raw_text)
        pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
    except Exception:
        pretty = raw_text

    lines = render_bento_header_box(
        "RAW JSON SPECIFICATION",
        title,
        "JSON",
        min_inner_width=52,
        border_color=ICON_CYAN,
    )
    lines.append(
        f"  {paint(ICON_CYAN, '●')} {paint(TANUKURA_CREAM, 'Raw JSON Document View', bold=True)}"
        f"  {paint(STATUS_GREY, '·  Press')} {paint(ICON_ORANGE, 'j', bold=True)} "
        f"{paint(STATUS_GREY, 'to switch to Formatted Cards')}"
    )
    lines.append("")

    for raw_line in pretty.splitlines():
        m = _JSON_KEY_RE.match(raw_line)
        if not m:
            stripped = raw_line.strip()
            if stripped in ("{", "}", "[", "]", "{},", "[],", "},", "],"):
                lines.append(paint(STATUS_GREY, raw_line))
            elif stripped.startswith('"'):
                lines.append(paint(TANUKURA_CREAM, raw_line))
            else:
                lines.append(paint(ICON_ORANGE, raw_line))
            continue
        indent, key_tok, colon, tail = m.groups()
        if tail.startswith('"'):
            tail_styled = paint(TANUKURA_CREAM, tail)
        elif tail.startswith(("true", "false")):
            tail_styled = paint(STATUS_GREEN, tail)
        elif tail[:1].isdigit() or tail.startswith("-"):
            tail_styled = paint(ICON_ORANGE, tail)
        else:
            tail_styled = paint(STATUS_GREY, tail)
        lines.append(f"{indent}{paint(ICON_CYAN, key_tok)}{paint(STATUS_GREY, colon)}{tail_styled}")

    return lines
