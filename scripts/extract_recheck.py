#!/usr/bin/env python3
# corpus-command: extract recheck | check stored extractions' quotes and reference entries again, with no model call
"""
Recheck stored quotes (`corpus extract recheck --key K [--id ID]`, or `--all`).

When the quote checker learns a case (a sentence split by a page break above
footnotes, a table row quoted cell by cell), results stored earlier still say
"not found". This runs today's check over each statement's quote and each
reference entry of an extraction and writes what changed into its
result.json. No model is called and no statement is added or removed.

An extraction whose paper text has changed is skipped: it is stale, and its
quotes would be compared with text the reader never saw. Evicted and
unfinished extractions are skipped too.

Prints JSON: per extraction, the statements whose check changed.
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus import extract
from corpus.keys import key_arg


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", type=key_arg)
    ap.add_argument("--id")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    if args.all:
        keys = sorted(p.name for p in extract.DIR.iterdir() if p.is_dir())
    elif args.key:
        keys = [args.key]
    else:
        ap.error("give --key or --all")
    done, skipped = [], []
    for key in keys:
        folders = [extract.folder_of(key, args.id)] if args.id else extract.extraction_folders(key)
        for folder in folders:
            try:
                out = extract.recheck(folder)
            except extract.Problem as problem:
                skipped.append(str(problem))
                continue
            if out["changed"] or not args.all:
                done.append(out)
    json.dump({"rechecked": done, "skipped": skipped}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
