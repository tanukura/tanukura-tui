"""DataTableTile: when the tile is too narrow, the flex column gives way, not the last column."""

from __future__ import annotations

from tanukura_tui.widgets import DataTableTile, TableColumn


def test_a_narrow_table_shrinks_its_flex_column_first() -> None:
    cols = [TableColumn("a", "A", width=16), TableColumn("m", "MODEL", width=12, flex=1), TableColumn("t", "TEMP", width=5)]
    tile = DataTableTile("T", cols, lambda: [])
    widths = tile._resolve_col_widths(36, 2)
    assert widths[0] == 16 and widths[2] == 5  # the fixed columns keep their width
    assert sum(widths) + 2 * 2 + 2 + 1 <= 36 and widths[1] >= 4
    assert tile._resolve_col_widths(80, 2)[1] > 12  # and it still grows when there is room
