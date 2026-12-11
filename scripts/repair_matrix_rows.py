#!/usr/bin/env python3
# corpus-command: repair matrix-rows | correct character-matrix rows of a page from the PDF's born-digital text layer
"""
Character-matrix rows taken from the text layer
(`corpus repair matrix-rows --key K [--pages SPEC] [--apply]`). Spends nothing.

A vision read of a character matrix passes the table judge and is still
wrong in single symbols: "o" for "0", a "1" read as "?" (butler2008b pp.
36-39: 35 rows of 190). Where the PDF's text layer is born-digital it has
every symbol right and only the spacing wrong, so for each matrix row of the
markdown (a label, then cells of 0-9 ? - and polymorphism letters) this finds
the layer line that opens with the same label, removes its spaces, and cuts
it into cells of the lengths the row already has.

A row whose symbols number the same as the layer's keeps its cell lengths.
One that lost or gained symbols is cut again by its usual cell length, if
that gives the same number of cells; any other row is listed and left alone. Pipe tables
only. Dry run unless --apply. Not for a scan's OCR layer.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys

from corpus.config import MD_DIR, SUPP_MD_DIR
from corpus.io import atomic_write_text
from corpus.keys import nfc
from corpus.pages import MARKER
from corpus.pdf.render import pdf_path

ROW = re.compile(r"^\|([^|\n]+)\|(.*)\|[ \t]*$")
SYMBOLS = re.compile(r"[0-9?\-A-Za-z/(){}\[\]&,+]*")


def squeeze(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def matrix_cells(cells: list[str]) -> bool:
    body = "".join(cells)
    return (len(body) >= 8 and all(SYMBOLS.fullmatch(c) for c in cells)
            and sum(ch in "01?-" for ch in body) >= 0.8 * len(body))


def repair_page(block: str, layer: str) -> tuple[str, int, int, list[str]]:
    """(new block, rows rewritten, rows already right, rows left alone with the reason)."""
    lines = [line.strip() for line in layer.replace("\r", "\n").split("\n") if line.strip()]
    out, fixed, same, left = [], 0, 0, []
    for row in block.split("\n"):
        m = ROW.match(row)
        cells = [c.strip() for c in m.group(2).split("|")] if m else []
        if not m or not matrix_cells([c for c in cells if c]):
            out.append(row)
            continue
        label = re.sub(r"[*_`]|<[^>]+>", "", m.group(1)).strip()
        want = squeeze(label)
        if not want or len(re.findall(r"[A-Za-z]", label)) < 3 or matrix_cells([label.replace(" ", "")]):
            # the rule under the header row, or a row with no taxon label to find it by
            out.append(row)
            continue
        line = next((ln for ln in lines if want and squeeze(ln).startswith(want)), None)
        if line is None:
            left.append(f"{label}: no line of the text layer opens with this label")
            out.append(row)
            continue
        # drop the label from the layer line, character by character of its squeezed form
        at = used = 0
        while used < len(want) and at < len(line):
            used += bool(squeeze(line[at]))
            at += 1
        symbols = re.sub(r"\s+", "", line[at:])
        if len(symbols) != sum(len(c) for c in cells):
            # The read lost or added symbols: cut the layer's by the row's usual
            # cell length, and take it only if that gives the same number of cells.
            new = []
            for usual, _ in collections.Counter(len(c) for c in cells if c).most_common():
                new = [symbols[i:i + usual] for i in range(0, len(symbols), usual)]
                if len(new) == len(cells):
                    break
            if len(new) != len(cells):
                left.append(f"{label}: the text layer has {len(symbols)} symbols, the row {sum(len(c) for c in cells)}")
                out.append(row)
                continue
        else:
            new, pos = [], 0
            for cell in cells:
                new.append(symbols[pos:pos + len(cell)])
                pos += len(cell)
        if new == cells:
            same += 1
            out.append(row)
        else:
            fixed += 1
            out.append("|" + m.group(1) + "| " + " | ".join(new) + " |")
    return "\n".join(out), fixed, same, left


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True)
    ap.add_argument("--pages", help="PDF pages, e.g. 36-39; default every page")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    key = nfc(args.key)
    path = next((p for p in (MD_DIR / f"{key}.md", SUPP_MD_DIR / f"{key}.md") if p.is_file()), None)
    if path is None:
        sys.exit(f"{key}: no markdown")
    import pypdfium2 as pdfium
    text = path.read_text(encoding="utf-8")
    marks = [(m.start(), int(m.group(1))) for m in MARKER.finditer(text)]
    wanted = None
    if args.pages:
        wanted = set()
        for piece in args.pages.split(","):
            a, _, b = piece.strip().partition("-")
            wanted |= set(range(int(a), int(b or a) + 1))
    doc = pdfium.PdfDocument(str(pdf_path(key)))
    total = 0
    for i in range(len(marks) - 1, -1, -1):
        start, page = marks[i]
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        if (wanted and page not in wanted) or not 0 < page <= len(doc):
            continue
        block, fixed, same, left = repair_page(text[start:end], doc[page - 1].get_textpage().get_text_bounded())
        if fixed or left:
            print(f"  p. {page}: {fixed} rows corrected, {same} already right, {len(left)} left alone")
            for reason in left[:8]:
                print(f"      {reason}")
        text = text[:start] + block + text[end:]
        total += fixed
    doc.close()
    print(f"{key}: {total} rows corrected" + ("" if args.apply else " (dry run: --apply writes)"))
    if args.apply and total:
        atomic_write_text(path, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
