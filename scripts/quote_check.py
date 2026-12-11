#!/usr/bin/env python3
# corpus-command: quote check | are these quotes verbatim in paper --key K, and on which page

"""
Check quotations against one paper (`corpus quote check --key K`).

Quotes come on standard input: a JSON array of strings, or one quote per
line. Each is reported as found or not after folding (see corpus.quotes:
markup, accents, case, quotation marks, hyphens and white space are ignored;
letters and digits are not), with the PDF page of its first occurrence, how
often it occurs, and for a translated paper which half holds it.

--context adds the paragraph each found quote lies in, with the paragraph
before and after, so a statement can be checked in place.

A supplement is addressed as {parent}-{name}. Prints JSON. Exits 1 when the
paper is not held; a quote that is not found is a result, not a failure.

Each found quote carries "page" (the PDF page) and "printed_page", the number
the paper prints there, with "printed_page_how": printed on the page itself,
counted from neighbouring pages that print theirs, or not known (null).
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus.printed import printed_page
from corpus.keys import key_arg
from corpus.quotes import check, context, paper_parts


def read_quotes(text: str) -> list[str]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = [line for line in text.splitlines() if line.strip()]
    if isinstance(data, str):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise SystemExit("standard input: expected a JSON array of strings, or one quote per line")
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True, type=key_arg)
    ap.add_argument("--context", action="store_true",
                    help="include the paragraph around each found quote")
    args = ap.parse_args()

    parts = paper_parts(args.key)
    if not parts:
        print(f"{args.key}: no markdown held under this key", file=sys.stderr)
        return 1
    by_label = {part.label: part for part in parts}
    results = []
    for quote in read_quotes(sys.stdin.read()):
        result = check(parts, quote)
        span = result.pop("span")
        row = {"quote": quote, **result}
        if result.get("page"):               # the number the paper prints on that PDF page, and how it is known
            there = printed_page(args.key, result["page"])
            row["printed_page"], row["printed_page_how"] = there["printed"], there["how"]
        if args.context and span:
            row["context"] = context(by_label[result["in"]], span)
        results.append(row)
    out = {"key": args.key, "parts": [part.label for part in parts],
           "page_markers": any(part.page_at(len(part.text)) is not None for part in parts),
           "found": sum(r["found"] for r in results), "not_found": sum(not r["found"] for r in results),
           "results": results}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
