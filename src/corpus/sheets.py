"""Spreadsheet supplements (.xls, .xlsx) as markdown, and chart sheets as page images.

A workbook becomes one markdown file: a page marker and a section per sheet
(sheet N = page N), each a table whose header row is the column letters and
whose first column is the row number, so a statement can cite a cell. Cells
hold what Excel displays (the cached value of a formula, the number in its
cell format), not the stored float. A merged range keeps its value in the
top-left cell followed by `{merged A1:B4}`. In a table sheet a merged text
label is repeated in the range's other cells as `label {repeated from A1}`,
so every row names what it belongs to; numbers are never repeated, and in a
chart sheet nothing is. Hidden sheets, rows and columns are included and named as hidden.
Cell comments follow the table. Text set in bold is written `**bold**`, since a
table can say by bold alone which rows were used (ramezani2022a Table S2:
"Data used in date calculation are in bold"); other font styles are not carried.

A sheet that is a chart (coloured and merged blocks against an axis, few
values) loses its content in a table. `render_chart` draws such a sheet as
page-sized tiles, each repeating the frozen header rows and axis columns and
carrying row numbers and column letters in its margins.
"""
from __future__ import annotations

import datetime
from collections import Counter
import re
from dataclasses import dataclass, field
from pathlib import Path

LARGE_SHEET_CHARS = 200_000     # a sheet over this is marked large in the manifest


@dataclass
class Sheet:
    name: str
    hidden: bool = False
    nrows: int = 0
    ncols: int = 0
    text: dict = field(default_factory=dict)        # (r, c) -> displayed text
    numeric: set = field(default_factory=set)       # cells holding numbers (right-aligned)
    fill: dict = field(default_factory=dict)        # (r, c) -> (R, G, B)
    font: dict = field(default_factory=dict)        # (r, c) -> (points, bold, italic, (R, G, B))
    align: dict = field(default_factory=dict)       # (r, c) -> (horizontal, vertical, wrap, rotation)
    border: dict = field(default_factory=dict)      # (r, c) -> (top, bottom, left, right) booleans
    merges: list = field(default_factory=list)      # (r0, r1, c0, c1), inclusive
    hidden_rows: set = field(default_factory=set)
    hidden_cols: set = field(default_factory=set)
    notes: dict = field(default_factory=dict)       # (r, c) -> comment text
    col_width: dict = field(default_factory=dict)   # c -> points
    row_height: dict = field(default_factory=dict)  # r -> points
    frozen_rows: int = 0
    frozen_cols: int = 0
    scale: float = 1.0                              # set by chart_tiles
    fitted: bool = False                            # columns narrowed by chart_tiles


# ---------------------------------------------------------------- number formats

def general(value: float) -> str:
    """A number as Excel's General format shows it (to 10 significant digits)."""
    if value == int(value) and abs(value) < 1e11:
        return str(int(value))
    text = f"{value:.10g}"
    if "e" in text:
        mantissa, exponent = text.split("e")
        text = f"{mantissa}E{'+' if int(exponent) >= 0 else '-'}{abs(int(exponent)):02d}"
    return text


def _sections(code: str) -> list[str]:
    parts, current, quoted, i = [], "", False, 0
    while i < len(code):
        ch = code[i]
        if ch == '"':
            quoted = not quoted
        if ch == "\\" and i + 1 < len(code):
            current += code[i:i + 2]
            i += 2
            continue
        if ch == ";" and not quoted:
            parts.append(current)
            current = ""
        else:
            current += ch
        i += 1
    return parts + [current]


def format_number(value: float, code: str) -> str:
    """`value` as the Excel number format `code` displays it. Covers General,
    digit placeholders, thousands separators, percent, scientific notation, the
    Text format (@) and literal text; anything else falls back to General."""
    sections = _sections(code or "General")
    section = sections[0]
    if value < 0 and len(sections) > 1:
        section, value = sections[1], -value
    elif value == 0 and len(sections) > 2:
        section = sections[2]
    # tokens: literals and one numeric pattern
    out, pattern, i = [], None, 0
    while i < len(section):
        ch = section[i]
        if ch == "\\" and i + 1 < len(section):
            out.append(section[i + 1]); i += 2
        elif ch == '"':
            j = section.find('"', i + 1)
            j = len(section) if j < 0 else j
            out.append(section[i + 1:j]); i = j + 1
        elif ch == "[":
            j = section.find("]", i)
            i = len(section) if j < 0 else j + 1
        elif ch == "_" and i + 1 < len(section):
            out.append(" "); i += 2
        elif ch == "*" and i + 1 < len(section):
            i += 2
        elif section[i:i + 7].lower() == "general":
            out.append(None); pattern = "General"; i += 7
        elif ch == "@" and pattern is None:      # a cell set to Text that holds a number
            out.append(None); pattern = "General"; i += 1
        elif ch in "0#?":
            m = re.match(r"[0#?,.]+(?:E[+-][0#?]+)?%?", section[i:])
            if pattern is None:
                out.append(None); pattern = m.group(0)
            i += len(m.group(0))
        elif ch == "%" and pattern is not None and "%" not in pattern:
            pattern += "%"; i += 1
        else:
            out.append(ch); i += 1
    if pattern is None:
        return "".join(x for x in out if x is not None) or general(value)
    if pattern == "General":
        number = general(value)
    else:
        percent = pattern.endswith("%")
        body = pattern.rstrip("%")
        if percent:
            value *= 100
        if "E" in body:
            mantissa, exponent = body.split("E")
            decimals = len(mantissa.split(".")[1]) if "." in mantissa else 0
            m, e = f"{value:.{decimals}e}".split("e")
            sign = "-" if int(e) < 0 else ("+" if exponent.startswith("+") else "")
            number = f"{m}E{sign}{abs(int(e)):0{len(exponent) - 1}d}"
        else:
            whole, _, frac = body.partition(".")
            decimals = len(re.sub(r"[^0#?]", "", frac))
            number = f"{value:,.{decimals}f}" if "," in whole.strip(",") else f"{value:.{decimals}f}"
            optional = len(frac) - len(frac.rstrip("#"))
            if decimals and optional:                       # trailing '#' digits are dropped when zero
                head, tail = number.split(".")
                keep = decimals - optional
                tail = tail[:keep] + tail[keep:].rstrip("0")
                number = head + ("." + tail if tail else "")
        if percent:
            number += "%"
    return "".join(number if x is None else x for x in out)


_DATE_TOKENS = [("yyyy", "%Y"), ("yy", "%y"), ("mmmm", "%B"), ("mmm", "%b"), ("dddd", "%A"), ("ddd", "%a"),
                ("dd", "%d"), ("hh", "%H"), ("ss", "%S"), ("mm", "%m")]


def format_date(when: datetime.datetime, code: str) -> str:
    """A date as its cell format shows it, for the common tokens; ISO otherwise."""
    code = re.sub(r"\[[^\]]*\]", "", (code or "").split(";")[0]).replace("\\", "")
    lowered, result, i = code.lower(), "", 0
    if not re.search(r"[ymd]", lowered) or "general" in lowered:
        return when.date().isoformat() if when.time() == datetime.time() else when.isoformat(sep=" ")
    while i < len(lowered):
        for token, directive in _DATE_TOKENS:
            if lowered.startswith(token, i):
                if token == "mm" and (result.rstrip().endswith(":") or lowered.startswith(":", i + 2)):
                    directive = "%M"
                result += when.strftime(directive); i += len(token)
                break
        else:
            if lowered[i] in "dmhs" and (i + 1 == len(lowered) or lowered[i + 1] != lowered[i]):
                result += str({"d": when.day, "m": when.month, "h": when.hour, "s": when.second}[lowered[i]])
            elif lowered[i] != '"':
                result += code[i]
            i += 1
    return result


# ---------------------------------------------------------------- loading

def column_letter(c: int) -> str:
    letters = ""
    c += 1
    while c:
        c, rem = divmod(c - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def cell_name(r: int, c: int) -> str:
    return f"{column_letter(c)}{r + 1}"


def load_xls(path: Path) -> list[Sheet]:
    import xlrd
    book = xlrd.open_workbook(str(path), formatting_info=True)
    sheets = []
    for sh in book.sheets():
        s = Sheet(name=sh.name, hidden=bool(sh.visibility), nrows=sh.nrows, ncols=sh.ncols)
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                xf = book.xf_list[cell.xf_index] if cell.xf_index is not None else None
                code = book.format_map[xf.format_key].format_str if xf else "General"
                if cell.ctype == xlrd.XL_CELL_NUMBER:
                    s.text[r, c] = format_number(cell.value, code); s.numeric.add((r, c))
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        s.text[r, c] = format_date(xlrd.xldate_as_datetime(cell.value, book.datemode), code)
                    except Exception:
                        s.text[r, c] = general(cell.value)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    s.text[r, c] = "TRUE" if cell.value else "FALSE"
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    s.text[r, c] = xlrd.error_text_from_code.get(cell.value, "#ERR")
                elif cell.ctype == xlrd.XL_CELL_TEXT and str(cell.value).strip():
                    s.text[r, c] = str(cell.value)
                if xf is None:
                    continue
                if xf.background.fill_pattern:
                    rgb = book.colour_map.get(xf.background.pattern_colour_index)
                    if rgb and rgb != (255, 255, 255):
                        s.fill[r, c] = rgb
                b = xf.border
                if b.top_line_style or b.bottom_line_style or b.left_line_style or b.right_line_style:
                    s.border[r, c] = (bool(b.top_line_style), bool(b.bottom_line_style),
                                      bool(b.left_line_style), bool(b.right_line_style))
                if (r, c) in s.text:
                    f = book.font_list[xf.font_index]
                    s.font[r, c] = (f.height / 20, bool(f.bold), bool(f.italic), book.colour_map.get(f.colour_index) or (0, 0, 0))
                    a = xf.alignment
                    s.align[r, c] = (a.hor_align, a.vert_align, bool(a.text_wrapped), a.rotation)
        s.merges = [(r0, r1 - 1, c0, c1 - 1) for r0, r1, c0, c1 in sh.merged_cells]
        s.hidden_rows = {r for r, info in sh.rowinfo_map.items() if info.hidden}
        s.hidden_cols = {c for c, info in sh.colinfo_map.items() if info.hidden}
        s.notes = {(r, c): note.text for (r, c), note in sh.cell_note_map.items() if note.text.strip()}
        default_width = (sh.defcolwidth or 8) * 256
        s.col_width = {c: ((sh.colinfo_map[c].width if c in sh.colinfo_map else default_width) / 256 * 7 + 5) * 0.75
                       for c in range(sh.ncols)}
        s.row_height = {r: (sh.rowinfo_map[r].height if r in sh.rowinfo_map else sh.default_row_height or 255) / 20
                        for r in range(sh.nrows)}
        if getattr(sh, "panes_are_frozen", 0):
            s.frozen_rows, s.frozen_cols = sh.horz_split_pos or 0, sh.vert_split_pos or 0
        sheets.append(s)
    return sheets


def _rgb(colour, palette: list[str] | None = None) -> tuple | None:
    """(R, G, B) of an openpyxl colour given as RGB or as an index into the
    workbook's palette (Excel 97-2003 colours kept in an .xlsx are indexed:
    carrano2012a's green and yellow cells). Theme colours give None."""
    value = getattr(colour, "rgb", None)
    if getattr(colour, "type", None) == "indexed":
        from openpyxl.styles.colors import COLOR_INDEX
        index = colour.indexed
        palette = palette or COLOR_INDEX
        value = palette[index] if isinstance(index, int) and 0 <= index < min(len(palette), 64) else None
    if isinstance(value, str) and len(value) == 8:
        return tuple(int(value[i:i + 2], 16) for i in (2, 4, 6))
    return None


def load_xlsx(path: Path) -> list[Sheet]:
    import openpyxl
    from openpyxl.utils import get_column_letter
    book = openpyxl.load_workbook(str(path), data_only=True)
    palette = list(getattr(book, "_colors", None) or []) or None     # the workbook's own palette, if it has one
    sheets = []
    for ws in book.worksheets:
        s = Sheet(name=ws.title, hidden=ws.sheet_state != "visible", nrows=ws.max_row, ncols=ws.max_column)
        for row in ws.iter_rows():
            for cell in row:
                if type(cell).__name__ == "MergedCell":
                    continue
                r, c, value = cell.row - 1, cell.column - 1, cell.value
                if isinstance(value, bool):
                    s.text[r, c] = "TRUE" if value else "FALSE"
                elif isinstance(value, (int, float)):
                    s.text[r, c] = format_number(float(value), cell.number_format); s.numeric.add((r, c))
                elif isinstance(value, datetime.datetime):
                    s.text[r, c] = format_date(value, cell.number_format)
                elif isinstance(value, datetime.date):
                    s.text[r, c] = format_date(datetime.datetime.combine(value, datetime.time()), cell.number_format)
                elif value is not None and str(value).strip():
                    s.text[r, c] = str(value)
                if cell.comment and cell.comment.text.strip():
                    s.notes[r, c] = cell.comment.text
                if not cell.has_style:
                    continue
                if cell.fill is not None and cell.fill.fill_type == "solid":
                    rgb = _rgb(cell.fill.fgColor, palette)
                    if rgb and rgb != (255, 255, 255):
                        s.fill[r, c] = rgb
                b = cell.border
                sides = tuple(bool(getattr(b, side).style) for side in ("top", "bottom", "left", "right"))
                if any(sides):
                    s.border[r, c] = sides
                if (r, c) in s.text:
                    f, a = cell.font, cell.alignment
                    s.font[r, c] = (float(f.sz or 11), bool(f.b), bool(f.i), _rgb(f.color, palette) or (0, 0, 0))
                    s.align[r, c] = ({"center": 2, "right": 3, "left": 1}.get(a.horizontal, 0),
                                     {"top": 0, "center": 1}.get(a.vertical, 2), bool(a.wrap_text), int(a.text_rotation or 0))
        s.merges = [(m.min_row - 1, m.max_row - 1, m.min_col - 1, m.max_col - 1) for m in ws.merged_cells.ranges]
        s.hidden_rows = {r - 1 for r, dim in ws.row_dimensions.items() if dim.hidden}
        for letter, dim in ws.column_dimensions.items():
            if dim.hidden:
                s.hidden_cols.update(range((dim.min or 1) - 1, dim.max or dim.min or 1))
        for c in range(s.ncols):
            dim = ws.column_dimensions.get(get_column_letter(c + 1))
            s.col_width[c] = ((dim.width if dim is not None and dim.width else 8.43) * 7 + 5) * 0.75
        for r in range(s.nrows):
            dim = ws.row_dimensions.get(r + 1)
            s.row_height[r] = float(dim.height) if dim is not None and dim.height else 15.0
        if ws.freeze_panes:
            from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
            letters, number = coordinate_from_string(ws.freeze_panes)
            s.frozen_rows, s.frozen_cols = number - 1, column_index_from_string(letters) - 1
        sheets.append(s)
    return sheets


def load(path: Path) -> list[Sheet]:
    return load_xls(path) if path.suffix.lower() == ".xls" else load_xlsx(path)


# ---------------------------------------------------------------- markdown

def is_chart(sheet: Sheet) -> bool:
    """A sheet whose meaning is in filled and merged blocks: more coloured
    cells than cells with a value, and at least 50 merged ranges or a grid
    under one-tenth full."""
    area = max(1, sheet.nrows * sheet.ncols)
    return (len(sheet.fill) > max(100, len(sheet.text))
            and (len(sheet.merges) >= 50 or len(sheet.text) / area < 0.1))


def _clean(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _spans(numbers) -> str:
    """Sorted integers as '3-7, 12'."""
    numbers, out = sorted(numbers), []
    for n in numbers:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def used_extent(sheet: Sheet) -> tuple[list[int], list[int]]:
    """Rows and columns that hold a value, a comment or the start of a merged range."""
    cells = set(sheet.text) | set(sheet.notes)
    rows = sorted({r for r, _ in cells})
    cols = sorted({c for _, c in cells})
    return rows, cols


def _letter_spans(columns) -> str:
    """Sorted column indices as 'W-AA, AQ'."""
    columns, out = sorted(columns), []
    for c in columns:
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return ", ".join(column_letter(a) if a == b else f"{column_letter(a)}-{column_letter(b)}" for a, b in out)


def _banners(sheet: Sheet, rows: list[int], cols: list[int]) -> dict:
    """Rows taken up by a text label merged across every used column (a
    title, a caption, a note) and holding nothing else: row -> the label's
    top-left cell. Not in a chart sheet, where merged blocks are the chart."""
    if not cols or is_chart(sheet):
        return {}
    out = {}
    for r0, r1, c0, c1 in sheet.merges:
        if ((r0, c0) not in sheet.text or (r0, c0) in sheet.numeric or c0 > cols[0] or c1 < cols[-1]
                or any((r, c) in sheet.text for r in range(r0, r1 + 1) for c in cols if (r, c) != (r0, c0))):
            continue
        for r in range(r0, r1 + 1):
            out[r] = (r0, c0)
    return out


def sheet_markdown(sheet: Sheet, page: int, names: list[str] | None = None) -> str:
    """One sheet's section. `names` are the workbook's sheet names, for the
    line that says what a page of this file is."""
    from corpus.pages import marker
    rows, cols = used_extent(sheet)
    merged_at = {(r0, c0): (r0, r1, c0, c1) for r0, r1, c0, c1 in sheet.merges}
    repeated = {}                                   # other cells of a merged text label -> its top-left cell
    banners = _banners(sheet, rows, cols)           # rows -> a text label merged across the whole table
    if not is_chart(sheet):
        for r0, r1, c0, c1 in sheet.merges:
            if (r0, c0) in sheet.text and (r0, c0) not in sheet.numeric and (r0, c0) not in banners.values():
                for r in range(r0, r1 + 1):
                    for c in range(c0, c1 + 1):
                        if (r, c) != (r0, c0) and (r, c) not in sheet.text:
                            repeated[r, c] = (r0, c0)
    lines = [marker(page), "", f"## Sheet {page}: {sheet.name}" + (" (hidden sheet)" if sheet.hidden else ""), ""]
    if names:
        lines += [f"[Page {page} of this file is sheet {page} of the workbook. Its sheets, by page: "
                  + "; ".join(f'{n} "{name}"' for n, name in enumerate(names, 1)) + ".]", ""]
    facts = [f"{sheet.nrows} rows by {sheet.ncols} columns in the file; {len(sheet.text)} cells hold a value."]
    if rows:
        empty_cols = set(range(cols[0], cols[-1] + 1)) - set(cols)
        empty_rows = set(range(rows[0], rows[-1] + 1)) - set(rows)
        if empty_cols:
            facts.append(f"Columns with no value are left out: {_letter_spans(empty_cols)}.")
        if empty_rows:
            facts.append(f"Rows with no value are left out: {_spans(r + 1 for r in empty_rows)}.")
    if sheet.hidden_rows:
        facts.append(f"Hidden rows: {_spans(r + 1 for r in sheet.hidden_rows)}.")
    if sheet.hidden_cols:
        facts.append("Hidden columns: " + ", ".join(column_letter(c) for c in sorted(sheet.hidden_cols)) + ".")
    bold = {k for k, f in sheet.font.items() if f[1] and _clean(sheet.text.get(k, ""))}
    if bold:
        facts.append(f"{len(bold)} cells set in bold are shown as `**bold**`.")
    filled = {} if is_chart(sheet) else {k: rgb for k, rgb in sheet.fill.items() if _clean(sheet.text.get(k, ""))}
    if filled:
        by_colour = Counter(filled.values())
        facts.append(f"{len(filled)} cells holding a value are filled with a colour, shown after the value as "
                     "`{fill #RRGGBB}` (a sheet's caption or key often says what a colour means): "
                     + ", ".join(f"#{c[0]:02X}{c[1]:02X}{c[2]:02X} {n}" for c, n in by_colour.most_common()) + ".")
    if sheet.merges:
        facts.append(f"{len(sheet.merges)} merged ranges, each shown in its top-left cell as `{{merged A1:B4}}`"
                     + ("; a merged text label is repeated in the other cells of its range as "
                        "`label {repeated from A1}`" if repeated else "")
                     + ("; a text label merged across the table's whole width is given on a line of its own "
                        "above or below the table, or as a row with its other cells empty" if banners else "") + ".")
    lines += [" ".join(facts), ""]
    if not rows:
        lines += ["(no values)", ""]
        return "\n".join(lines)
    body = list(rows)
    head, tail = [], []
    while body and body[0] in banners:              # a title or note row above the table
        head.append(body.pop(0))
    while body and body[-1] in banners:             # ... or below it
        tail.insert(0, body.pop())
    def banner(r):
        r0, c0 = banners[r]
        _, r1, _, c1 = merged_at[r0, c0]
        return f"**{cell_name(r0, c0)}:{cell_name(r1, c1)}** (merged across the table): {_clean(sheet.text[r0, c0])}"
    for r in head:
        if r == banners[r][0]:
            lines += [banner(r), ""]
    if not body:
        return "\n".join(lines)
    lines.append("| | " + " | ".join(column_letter(c) for c in cols) + " |")
    lines.append("|---|" + "---|" * len(cols))
    for r in body:
        out = []
        for c in cols:
            text = _clean(sheet.text.get((r, c), ""))
            if (r, c) in bold:
                text = f"**{text}**"
            if (r, c) in filled:
                fill = filled[r, c]
                text += f" {{fill #{fill[0]:02X}{fill[1]:02X}{fill[2]:02X}}}"
            if (r, c) in merged_at and text:
                r0, r1, c0, c1 = merged_at[r, c]
                text += f" {{merged {cell_name(r0, c0)}:{cell_name(r1, c1)}}}"
            elif (r, c) in repeated:
                text = f"{_clean(sheet.text[repeated[r, c]])} {{repeated from {cell_name(*repeated[r, c])}}}"
            out.append(text)
        lines.append(f"| {r + 1} | " + " | ".join(out) + " |")
    lines.append("")
    for r in tail:
        if r == banners[r][0]:
            lines += [banner(r), ""]
    if sheet.notes:
        lines += [f"### Cell comments, sheet {page}", ""]
        for (r, c), note in sorted(sheet.notes.items()):
            label = _clean(sheet.text.get((r, c), ""))
            lines.append(f"- **{cell_name(r, c)}**" + (f" ({label})" if label else "") + ": " + " ".join(note.split()))
        lines.append("")
    return "\n".join(lines)


def workbook_markdown(sheets: list[Sheet]) -> tuple[str, list[dict]]:
    """The whole workbook's markdown and one record per sheet."""
    parts, records = [], []
    names = [sheet.name for sheet in sheets]
    for page, sheet in enumerate(sheets, 1):
        text = sheet_markdown(sheet, page, names)
        parts.append(text)
        rows, cols = used_extent(sheet)
        records.append({"page": page, "name": sheet.name, "rows": len(rows), "columns": len(cols),
                        "cells": len(sheet.text), "comments": len(sheet.notes), "merged_ranges": len(sheet.merges),
                        "characters": len(text), "hidden": sheet.hidden, "chart": is_chart(sheet)})
    return "\n---\n\n".join(parts), records


# ---------------------------------------------------------------- chart rendering

PAGE_W, PAGE_H = 1008.0, 756.0      # points: one landscape page image
GUTTER = 26.0                       # margin strip for row numbers and column letters
SCALE = 150 / 72                    # pixels per point


def _font(points: float, bold: bool, italic: bool):
    from PIL import ImageFont
    names = {(False, False): "Arial.ttf", (True, False): "Arial Bold.ttf",
             (False, True): "Arial Italic.ttf", (True, True): "Arial Bold Italic.ttf"}
    for folder in ("/System/Library/Fonts/Supplemental/", "/Library/Fonts/", "/usr/share/fonts/truetype/msttcorefonts/"):
        try:
            return ImageFont.truetype(folder + names[bold, italic], max(6, round(points * SCALE)))
        except OSError:
            continue
    for name in ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",):
        try:
            return ImageFont.truetype(name, max(6, round(points * SCALE)))
        except OSError:
            pass
    return ImageFont.load_default()


def _bands(sizes: dict, indices: list[int], fixed: list[int], room: float) -> list[list[int]]:
    """Cut `indices` into runs whose sizes fit `room` beside the fixed ones."""
    room -= sum(sizes[i] for i in fixed)
    bands, current, used = [], [], 0.0
    for i in indices:
        if current and used + sizes[i] > room:
            bands.append(current); current, used = [], 0.0
        current.append(i); used += sizes[i]
    if current:
        bands.append(current)
    return bands


def fit_columns(sheet: Sheet) -> None:
    """Narrow each column to what its text needs (never widen). A poster chart
    is many times wider than a page because its columns are padded; the
    horizontal axis of such a chart is a list of places or sections, not a
    scale, so only the padding is lost. Row heights are left alone: the
    vertical axis is the scale."""
    from PIL import Image, ImageDraw
    pen = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    merged_at = {(r0, c0): (r0, r1, c0, c1) for r0, r1, c0, c1 in sheet.merges}
    need = {c: 9.0 for c in range(sheet.ncols)}
    wide = []
    for (r, c), text in sheet.text.items():
        points, bold, italic, _ = sheet.font.get((r, c), (10, False, False, None))
        _, _, wrap, rotation = sheet.align.get((r, c), (0, 2, False, 0))
        r0, r1, c0, c1 = merged_at.get((r, c), (r, r, c, c))
        font = _font(points, bold, italic)
        if rotation not in (0, 255):
            width = points * 1.3 + 4
        elif wrap or r1 > r0:
            width = max(pen.textlength(word, font=font) for word in text.split() or [""]) / SCALE + 8
        else:
            width = pen.textlength(text, font=font) / SCALE + 8
        if c0 == c1:
            need[c] = max(need[c], width)
        else:
            wide.append((c0, c1, width))
    for c0, c1, width in wide:
        short = width - sum(need[c] for c in range(c0, c1 + 1))
        if short > 0:
            for c in range(c0, c1 + 1):
                need[c] += short / (c1 - c0 + 1)
    for c in range(sheet.ncols):
        sheet.col_width[c] = min(sheet.col_width[c], need[c])


def chart_tiles(sheet: Sheet, header_rows: int | None = None, axis_cols: int | None = None) -> list[dict]:
    """The tiles of a chart sheet: {"rows", "cols", "header_rows", "axis_cols"}
    (lists of 0-based indices; the repeated ones first). A sheet drawn at
    poster scale is first brought down so that its commonest type size is
    8 points (`sheet.scale` records the factor); one still wider than twelve
    pages then has its columns narrowed (`fit_columns`)."""
    import collections
    sizes = collections.Counter(f[0] for f in sheet.font.values())
    common = sizes.most_common(1)[0][0] if sizes else 10
    sheet.scale = 8 / common if common > 12 else 1.0
    if sheet.scale != 1.0:
        sheet.col_width = {c: w * sheet.scale for c, w in sheet.col_width.items()}
        sheet.row_height = {r: h * sheet.scale for r, h in sheet.row_height.items()}
        sheet.font = {k: (max(5.0, f[0] * sheet.scale),) + f[1:] for k, f in sheet.font.items()}
    sheet.fitted = sum(sheet.col_width.values()) > 12 * PAGE_W
    if sheet.fitted:
        fit_columns(sheet)
    marked = set(sheet.text) | set(sheet.fill) | set(sheet.border)
    for r0, r1, c0, c1 in sheet.merges:
        marked.add((r1, c1))
    last_row, last_col = max(r for r, _ in marked), max(c for _, c in marked)
    header = list(range(sheet.frozen_rows if header_rows is None else header_rows))
    axis = list(range(sheet.frozen_cols if axis_cols is None else axis_cols))
    rows = [r for r in range(len(header), last_row + 1) if r not in sheet.hidden_rows]
    cols = [c for c in range(len(axis), last_col + 1) if c not in sheet.hidden_cols]
    tiles = []
    for row_band in _bands(sheet.row_height, rows, header, PAGE_H - GUTTER - 4):
        for col_band in _bands(sheet.col_width, cols, axis, PAGE_W - GUTTER - 4):
            tiles.append({"rows": row_band, "cols": col_band, "header_rows": header, "axis_cols": axis})
    return tiles


def render_tile(sheet: Sheet, tile: dict):
    """One tile as a PIL image."""
    from PIL import Image, ImageDraw
    rows, cols = tile["header_rows"] + tile["rows"], tile["axis_cols"] + tile["cols"]
    x_of, y_of, x, y = {}, {}, GUTTER, GUTTER
    for c in cols:
        x_of[c] = x; x += sheet.col_width[c]
    for r in rows:
        y_of[r] = y; y += sheet.row_height[r]
    px = lambda v: round(v * SCALE)
    image = Image.new("RGB", (px(PAGE_W), px(PAGE_H)), "white")
    draw = ImageDraw.Draw(image)
    in_rows, in_cols = set(rows), set(cols)
    covered = {}                                         # cell -> its merged range
    for rng in sheet.merges:
        r0, r1, c0, c1 = rng
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                covered[r, c] = rng

    def box(r0, r1, c0, c1):
        """Pixel box of the part of a range that lies in this tile, or None."""
        rs = [r for r in range(r0, r1 + 1) if r in in_rows]
        cs = [c for c in range(c0, c1 + 1) if c in in_cols]
        if not rs or not cs:
            return None
        return (px(x_of[cs[0]]), px(y_of[rs[0]]), px(x_of[cs[-1]] + sheet.col_width[cs[-1]]),
                px(y_of[rs[-1]] + sheet.row_height[rs[-1]]))

    for r in rows:                                       # fills, then a faint grid
        for c in cols:
            rgb = sheet.fill.get(covered.get((r, c), (r, 0, c, 0))[0::2] if (r, c) in covered else (r, c))
            b = box(r, r, c, c)
            if rgb:
                draw.rectangle(b, fill=rgb)
            if (r, c) not in covered and sheet.scale == 1.0:
                draw.rectangle(b, outline=(225, 225, 225))
    for r0, r1, c0, c1 in sheet.merges:                  # merged ranges: one block, outlined
        b = box(r0, r1, c0, c1)
        if b:
            draw.rectangle(b, fill=sheet.fill.get((r0, c0), "white"), outline=(150, 150, 150))
    for (r, c), sides in sheet.border.items():           # drawn borders
        if r in in_rows and c in in_cols:
            x0, y0, x1, y1 = box(r, r, c, c)
            for on, line in zip(sides, ((x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1))):
                if on:
                    draw.line(line, fill="black", width=2)
    drawn = set()
    for (r, c), text in sorted(sheet.text.items()):      # values
        r0, r1, c0, c1 = covered.get((r, c), (r, r, c, c))
        if (r0, c0) in drawn:
            continue
        b = box(r0, r1, c0, c1)
        if not b:
            continue
        drawn.add((r0, c0))
        points, bold, italic, colour = sheet.font.get((r, c), (10, False, False, (0, 0, 0)))
        horizontal, vertical, wrap, rotation = sheet.align.get((r, c), (0, 2, False, 0))
        font = _font(points, bold, italic)
        x0, y0, x1, y1 = b
        turned = rotation not in (0, 255)
        width, height = (y1 - y0, x1 - x0) if turned else (x1 - x0, y1 - y0)
        if not wrap and not turned and (r0, r1, c0, c1) == (r, r, c, c) and horizontal in (0, 1) and (r, c) not in sheet.numeric:
            cc = c + 1                                   # text runs on over empty cells to the right
            while cc in in_cols and (r, cc) not in sheet.text and (r, cc) not in covered:
                width += px(sheet.col_width[cc]); cc += 1
        lines = [text]
        if wrap or (r0, r1, c0, c1) != (r, r, c, c):
            lines, words = [], text.split()
            for word in words:
                if lines and draw.textlength(lines[-1] + " " + word, font=font) <= width - 4:
                    lines[-1] += " " + word
                else:
                    lines.append(word)
        line_height = round(points * SCALE * 1.15)
        layer = Image.new("RGBA", (max(1, int(width)), max(1, int(height))), (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        block = line_height * len(lines)
        top = {0: 2, 1: (height - block) / 2}.get(vertical, height - block - 2)
        if turned:
            top = (height - block) / 2
        for n, line in enumerate(lines):
            w = pen.textlength(line, font=font)
            centred = horizontal == 2 or (turned and horizontal == 0)
            right = horizontal == 3 or (horizontal == 0 and (r, c) in sheet.numeric and not turned)
            left = (width - w) / 2 if centred else (width - w - 3 if right else 3)
            pen.text((left, max(0, top) + n * line_height), line, font=font, fill=tuple(colour) + (255,))
        if turned:
            layer = layer.rotate(rotation if rotation <= 90 else 90 - rotation, expand=True)
        image.paste(layer, (x0, y0), layer)
    ruler = _font(6.5, False, False)                     # margins: column letters and row numbers
    draw.rectangle((0, 0, px(PAGE_W), px(GUTTER) - 1), fill=(235, 235, 235))
    draw.rectangle((0, 0, px(GUTTER) - 1, px(PAGE_H)), fill=(235, 235, 235))
    last = -1e9                                          # a label wherever there is room for one
    for c in cols:
        label = column_letter(c)
        w = draw.textlength(label, font=ruler)
        left = px(x_of[c] + sheet.col_width[c] / 2) - w / 2
        draw.line((px(x_of[c]), px(GUTTER) - 6, px(x_of[c]), px(GUTTER)), fill=(150, 150, 150))
        if left >= last + 4:
            draw.text((left, px(GUTTER) - 30), label, font=ruler, fill=(60, 60, 60))
            draw.line((px(x_of[c]), px(GUTTER) - 14, px(x_of[c]), px(GUTTER)), fill=(90, 90, 90))
            last = left + w
    last = -1e9
    for r in rows:
        top = px(y_of[r])
        draw.line((px(GUTTER) - 6, top, px(GUTTER), top), fill=(150, 150, 150))
        if top >= last + 15:
            draw.text((2, top), str(r + 1), font=ruler, fill=(60, 60, 60))
            draw.line((px(GUTTER) - 14, top, px(GUTTER), top), fill=(90, 90, 90))
            last = top
    if tile["header_rows"] and tile["rows"]:
        yy = px(y_of[tile["rows"][0]])
        draw.line((0, yy, px(PAGE_W), yy), fill=(200, 0, 0), width=2)
    if tile["axis_cols"] and tile["cols"]:
        xx = px(x_of[tile["cols"][0]])
        draw.line((xx, 0, xx, px(PAGE_H)), fill=(200, 0, 0), width=2)
    return image


def tile_markdown(sheet: Sheet, tile: dict, page: int, pages: int) -> str:
    """What a tile's page holds, as text: its cell range and every labelled
    block in it with the block's range and fill colour."""
    from corpus.pages import marker
    rows, cols = tile["rows"], tile["cols"]
    span = f"{cell_name(rows[0], cols[0])}:{cell_name(rows[-1], cols[-1])}"
    lines = [marker(page), "", f"## Chart page {page} of {pages}: sheet \"{sheet.name}\", cells {span}", ""]
    if tile["header_rows"] or tile["axis_cols"]:
        repeated = []
        if tile["header_rows"]:
            repeated.append(f"rows 1-{len(tile['header_rows'])}")
        if tile["axis_cols"]:
            repeated.append(f"columns A-{column_letter(len(tile['axis_cols']) - 1)}")
        lines += ["Repeated on every page: " + " and ".join(repeated) + ".", ""]
    merged_at = {(r0, c0): (r0, r1, c0, c1) for r0, r1, c0, c1 in sheet.merges}
    in_rows, in_cols = set(rows) | set(tile["header_rows"]), set(cols) | set(tile["axis_cols"])
    body_rows, body_cols = set(rows), set(cols)
    for (r, c), text in sorted(sheet.text.items()):
        r0, r1, c0, c1 = merged_at.get((r, c), (r, r, c, c))
        touches = any(rr in in_rows for rr in range(r0, r1 + 1)) and any(cc in in_cols for cc in range(c0, c1 + 1))
        in_body = any(rr in body_rows for rr in range(r0, r1 + 1)) or any(cc in body_cols for cc in range(c0, c1 + 1))
        if not touches or not in_body:
            continue
        where = cell_name(r0, c0) + (f":{cell_name(r1, c1)}" if (r0, c0) != (r1, c1) else "")
        fill = sheet.fill.get((r, c))
        colour = f", fill #{fill[0]:02X}{fill[1]:02X}{fill[2]:02X}" if fill else ""
        lines.append(f"- {where}{colour}: {_clean(text)}")
    lines.append("")
    return "\n".join(lines)
