"""Signs that a table in converted markdown is not the table on the page.

find() cuts a markdown file into its pipe tables with their PDF page;
signs() names what is wrong with one, from its structure alone; kind() says
what the table holds, by its words. Nothing here reads the PDF: the signs
nominate tables to look at, they do not prove damage (a cell that wraps onto
two lines and two rows stacked into one cell are both "<br>" in markdown).

  swallowed text   running text inside a cell: a page's column, a measured
                   section or a reference list that the converter boxed
                   (600+ characters of sentences in one cell, or reference
                   entries in cells)
  stacked rows     several rows of the printed table in one markdown row:
                   two or more cells of a row each hold the same number
                   (2+) of short "<br>" pieces
  uneven rows      rows with different numbers of cells
  cut words        cells that end on a hyphenated half word
  padding          a table that is mostly spaces
"""
from __future__ import annotations

import re

from corpus.pages import MARKER

TABLE = re.compile(r"(?:^[ \t]*\|[^\n]*(?:\n|$))+|<table\b.*?</table>", re.M | re.S | re.I)
HTML_ROW = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
HTML_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.S | re.I)
RULE = re.compile(r"\|?[\s:\-|]+\|?")
SENTENCE = re.compile(r"[a-z]{3,}[,;]? [a-z]{2,} [a-z]{2,} [a-z]{2,} [a-z]{2,}")
REFERENCE = re.compile(r"^[A-Z][\w'’\-]+, (?:[A-Z]\. ?){1,3},? .{0,160}?\b(?:1[89]\d\d|20[0-2]\d)[a-z]?[.,)]")
KINDS = (
    ("character matrix", re.compile(r"(?:[01?\-] ?){12,}")),
    ("measured section", re.compile(r"\b(?:sandstone|claystone|siltstone|mudstone|shale|limestone|conglomerate|"
                                    r"thickness|feet|metres|meters)\b", re.I)),
    ("locality or specimen", re.compile(r"\b[A-Z]{2,6}[ -]?[A-Z]{0,2}[ -]?\d{3,}\b|\blocalit|\bspecimen|\bholotype", re.I)),
    ("age or correlation", re.compile(r"\b(?:Campanian|Maastrichtian|Santonian|Albian|Aptian|Cretaceous|Jurassic|Triassic|"
                                      r"Formation|Member|Group|stage|zone|Ma)\b")),
    ("measurements", re.compile(r"\bmm\b|\bcm\b|\blength\b|\bwidth\b|\bheight\b", re.I)),
)


def find(text: str) -> list[dict]:
    """Each table, pipe or HTML: {"page", "start", "end", "html", "rows": [[cell, ...], ...]}."""
    marks = [(m.start(), int(m.group(1))) for m in MARKER.finditer(text)]
    out, at, page = [], 0, None
    for m in TABLE.finditer(text):
        while at < len(marks) and marks[at][0] <= m.start():
            page = marks[at][1]
            at += 1
        if m.group(0)[:6].lower() == "<table":       # vision OCR writes merged-cell tables as HTML
            rows = [[" ".join(cell.split()) for cell in HTML_CELL.findall(row)] for row in HTML_ROW.findall(m.group(0))]
            rows = [row for row in rows if row]
        else:
            rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
                    for line in m.group(0).strip().split("\n") if not RULE.fullmatch(line.strip())]
        if rows:
            out.append({"page": page, "start": m.start(), "end": m.end(), "rows": rows,
                        "html": m.group(0)[:6].lower() == "<table"})
    return out


def pieces(cell: str) -> list[str]:
    return [p.strip() for p in re.split(r"<br\s*/?>", cell) if p.strip()]


def signs(table: dict, size: int | None = None) -> dict[str, int]:
    """{sign: how many rows or cells show it}; empty for a table with none."""
    rows = table["rows"]
    out: dict[str, int] = {}
    cells = [cell for row in rows for cell in row]
    swallowed = sum(1 for cell in cells if len(cell) >= 600 and SENTENCE.search(cell))
    swallowed += sum(1 for cell in cells for piece in pieces(cell)[:1] if REFERENCE.match(piece))
    if swallowed:
        out["swallowed text"] = swallowed
    stacked = 0
    for row in rows:
        counts: dict[int, int] = {}
        for cell in row:
            parts = pieces(cell)
            if len(parts) >= 2 and sorted(len(p) for p in parts)[len(parts) // 2] <= 30 \
                    and not any(p.endswith("-") for p in parts[:-1]):
                counts[len(parts)] = counts.get(len(parts), 0) + 1
        stacked += any(n >= 2 for n in counts.values())
    if stacked:
        out["stacked rows"] = stacked
    widths = {len(row) for row in rows}
    if len(widths) > 1 and not table.get("html"):
        usual = max(widths, key=lambda w: sum(len(row) == w for row in rows))
        out["uneven rows"] = sum(len(row) != usual for row in rows)
    cut = sum(1 for cell in cells if re.search(r"[a-z]{2}-$", cell))
    if cut >= 2:
        out["cut words"] = cut
    size = size if size is not None else table["end"] - table["start"]
    real = sum(len(re.sub(r"\s", "", cell)) for cell in cells)
    if size > 20000 and real / size < 0.15:
        out["padding"] = 1
    return out


def kind(table: dict) -> str:
    text = " ".join(" ".join(row) for row in table["rows"]).replace("<br>", " ")
    return next((name for name, pattern in KINDS if pattern.search(text)), "other")


CAPTION = re.compile(r"^[ \t>*_#]*(?:TABLE|Table|TABLEAU|Tableau|TABELLE|Tabelle|TABLA|Tabla|TABELA|Tabela)\s+"
                     r"(\d{1,3}|[IVXL]{1,6})[a-z]?\s*[.:—–-]", re.M)
PAGE = re.compile(r"<!-- page (\d+) -->")


def captions_without_table(text: str) -> list[int]:
    """PDF pages that carry a table caption ("TABLE 13. ...") but no table:
    the converter kept the caption and left the body out (sullivan2006a p. 2),
    or wrote the table as loose lines. A caption at the foot of a page whose
    table opens the next page is not counted."""
    marks = [(m.start(), int(m.group(1))) for m in PAGE.finditer(text)]
    if not marks:
        return []
    with_table = {t["page"] for t in find(text)}
    out = []
    for m in CAPTION.finditer(text):
        page = next((p for at, p in reversed(marks) if at <= m.start()), None)
        if page is None or page in with_table or page in out:
            continue
        end = next((at for at, _ in marks if at > m.start()), len(text))
        after = text[m.end():end]
        if page + 1 in with_table and len(after.strip()) < 600:
            continue
        out.append(page)
    return out
