#!/usr/bin/env python3
# corpus-command: page printed | the page number a paper prints on PDF page --page N of --key K
"""
The printed page number of a PDF page (`corpus page printed --key K --page N`,
--page repeatable or a range "7-12"; without --page, every page).

Page markers and quote checks count the PDF's pages; a citation needs the
number the paper prints. It is read from the first and last lines of each
page (the PDF text layer, else the converted text) and settled by the
difference most nearby pages agree on (`corpus.printed`). Each page says how
it is known: "printed on the page", "not printed on this page; counted from
the pages on both sides (...)" or from one side only, or null with "no page
number found". Read the page image (`corpus page image`) when it matters and
the answer is counted or null: a plate or an insert may not be paginated.

Prints JSON: {"key", "pages": [{"page", "printed", "how", "lines"}]}.
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus.keys import nfc
from corpus.printed import edge_lines, printed_page


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True)
    ap.add_argument("--page", action="append", default=[])
    ap.add_argument("--lines", action="store_true", help="include each page's first and last lines")
    args = ap.parse_args()
    key = nfc(args.key)
    pages: list[int] = []
    for spec in args.page:
        for part in spec.split(","):
            a, _, b = part.strip().partition("-")
            if a:
                pages += range(int(a), int(b or a) + 1)
    known = edge_lines(key)
    if not known:
        print(f"{key}: no PDF text and no markdown held under this key", file=sys.stderr)
        return 1
    rows = []
    for page in pages or sorted(known):
        row = {"page": page, **printed_page(key, page)}
        if not args.lines:
            row.pop("lines")
        rows.append(row)
    json.dump({"key": key, "pages": rows}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
