"""Spreadsheet supplements: displayed values, sheet markdown, chart detection."""
import datetime

import pytest

from corpus import sheets


@pytest.mark.parametrize("value, code, shown", [
    (73.496, "0.000", "73.496"),
    (73.4962, "0.00", "73.50"),
    (0.3, "\\±\\ General", "± 0.3"),
    (5.543e-10, "\\±\\ 0.00E-0", "± 5.54E-10"),
    (0.0123, "0.00%", "1.23%"),
    (1234.5, "#,##0.000", "1,234.500"),
    (72.47, "General", "72.47"),
    (65.0, "General", "65"),
    (-3.0, "0;(0)", "(3)"),
    (1.5, "0.0#", "1.5"),
    (12.0, '0" Ma"', "12 Ma"),
    (13, "@", "13"),                    # a number in a cell set to Text
    (13, "0;-0;0;@", "13"),
    (12.5, '"run "@', "run 12.5"),
])
def test_format_number(value, code, shown):
    assert sheets.format_number(value, code) == shown


def test_format_date():
    when = datetime.datetime(2017, 9, 26)
    assert sheets.format_date(when, "yyyy-mm-dd") == "2017-09-26"
    assert sheets.format_date(when, "d-mmm-yy") == "26-Sep-17"
    assert sheets.format_date(when, "General") == "2017-09-26"


def test_cell_names():
    assert [sheets.column_letter(c) for c in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]
    assert sheets.cell_name(119, 5) == "F120"


def test_sheet_markdown_marks_merges_hidden_and_comments():
    sheet = sheets.Sheet(name="Ages", hidden=True, nrows=4, ncols=3,
                         text={(0, 0): "Unit", (0, 1): "Age", (2, 0): "Kirtland | Fm", (2, 1): "73.496", (3, 1): "73.8"},
                         merges=[(2, 3, 0, 0)], hidden_rows={1}, hidden_cols={2}, notes={(2, 1): "recalibrated\nage"})
    text = sheets.sheet_markdown(sheet, 2)
    assert text.startswith("<!-- page 2 -->\n\n## Sheet 2: Ages (hidden sheet)")
    assert "Hidden rows: 2." in text and "Hidden columns: C." in text
    assert "| 3 | Kirtland \\| Fm {merged A3:A4} | 73.496 |" in text
    assert "- **B3** (73.496): recalibrated age" in text
    assert "| | A | B |" in text                       # the unused, hidden column C holds nothing
    assert "| 4 | Kirtland \\| Fm {repeated from A3} | 73.8 |" in text


def test_merged_numbers_are_not_repeated_and_gaps_are_named():
    sheet = sheets.Sheet(name="n", nrows=3, ncols=5, text={(0, 0): "73.5", (0, 4): "x", (2, 4): "y"},
                         numeric={(0, 0)}, merges=[(0, 2, 0, 0)])
    text = sheets.sheet_markdown(sheet, 1, ["n", "other"])
    assert "repeated from" not in text
    assert "Columns with no value are left out: B-D." in text and "Rows with no value are left out: 2." in text
    assert '[Page 1 of this file is sheet 1 of the workbook. Its sheets, by page: 1 "n"; 2 "other".]' in text


def test_chart_detection():
    table = sheets.Sheet(name="t", nrows=20, ncols=5, text={(r, c): "1" for r in range(20) for c in range(5)})
    assert not sheets.is_chart(table)
    chart = sheets.Sheet(name="c", nrows=100, ncols=50, text={(r, 0): str(r) for r in range(0, 100, 5)},
                         fill={(r, c): (255, 204, 153) for r in range(100) for c in range(1, 20)},
                         merges=[(r, r + 4, 3, 3) for r in range(0, 100, 5)] * 3)
    assert sheets.is_chart(chart)


def test_a_title_merged_across_the_table_stands_above_it():
    """A title merged over every column was repeated in each cell, so the
    table's first row read as eleven copies of a paragraph."""
    text = {(0, 0): "Tooth SI data used in Figure 5.", (1, 0): "Genus", (1, 1): "SI", (2, 0): "Abrosaurus",
            (2, 1): "1.96", (3, 0): "Middle: a note", (4, 0): "Hettangian", (4, 1): "2.1",
            (5, 0): "Data from ESM 5."}
    sheet = sheets.Sheet(name="s", nrows=6, ncols=2, text=text, numeric={(2, 1), (4, 1)},
                         merges=[(0, 0, 0, 1), (3, 3, 0, 1), (5, 5, 0, 1)])
    md = sheets.sheet_markdown(sheet, 1)
    assert "**A1:B1** (merged across the table): Tooth SI data used in Figure 5." in md
    assert md.index("**A1:B1**") < md.index("| | A | B |") < md.index("| 2 | Genus | SI |")
    assert "| 1 |" not in md and "repeated from" not in md
    assert "| 4 | Middle: a note {merged A4:B4} |  |" in md                 # inside the table: a row, not copied
    assert md.index("| 5 | Hettangian | 2.1 |") < md.index("**A6:B6** (merged across the table): Data from ESM 5.")


def test_bold_cells_are_marked():
    """Bold can be the only record of which rows a table used ("data used in
    date calculation are in bold")."""
    sheet = sheets.Sheet(name="U-Pb", nrows=2, ncols=2, text={(0, 0): "z1", (0, 1): "74.257", (1, 0): "z5", (1, 1): "74.9"},
                         numeric={(0, 1), (1, 1)}, font={(0, 0): (10, True, False, None), (0, 1): (10, True, False, None),
                                                         (1, 0): (10, False, False, None), (1, 1): (10, False, True, None)})
    md = sheets.sheet_markdown(sheet, 1)
    assert "| 1 | **z1** | **74.257** |" in md and "| 2 | z5 | 74.9 |" in md
    assert "2 cells set in bold are shown as `**bold**`." in md


def test_filled_cells_are_marked_with_their_colour():
    """A fill can carry meaning the text does not ("green boxes highlight the
    first published use of a character")."""
    sheet = sheets.Sheet(name="characters", nrows=2, ncols=2,
                         text={(0, 0): "1", (0, 1): "Premaxilla", (1, 0): "2", (1, 1): "Maxilla"},
                         fill={(0, 1): (204, 255, 204), (1, 0): (255, 255, 153)})
    md = sheets.sheet_markdown(sheet, 1)
    assert "| 1 | 1 | Premaxilla {fill #CCFFCC} |" in md and "| 2 | 2 {fill #FFFF99} | Maxilla |" in md
    assert "2 cells holding a value are filled" in md


def test_indexed_colours_resolve_through_the_workbook_palette():
    pytest.importorskip("openpyxl")
    from openpyxl.styles.colors import Color
    assert sheets._rgb(Color(indexed=42)) == (0xCC, 0xFF, 0xCC)          # Excel's default palette
    palette = ["00000000"] * 42 + ["00123456"]
    assert sheets._rgb(Color(indexed=42), palette) == (0x12, 0x34, 0x56)  # the workbook's own
    assert sheets._rgb(Color(indexed=64)) is None                         # system foreground
    assert sheets._rgb(Color(rgb="FFAABBCC")) == (0xAA, 0xBB, 0xCC)
