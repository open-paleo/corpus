#!/usr/bin/env python3
# corpus-command: extract show | print one stored extraction of --key K, or list the paper's extractions
"""
Print a stored extraction (`corpus extract show --key K [--id ID]`).

Without --id: the paper's extractions, each with its status. With --id: the
combined result, statements included. Status is worked out now:
`evicted` (no statements are printed); `running` (a run is making its reads now: wait, do not rerun);
`incomplete` (reads unfinished and no run at work: run the request again);
`superseded` (a newer extraction exists for the same question and subject);
`stale` (the paper's folded text, the question's version or the subject's
content has changed since the read; says how many quotes are still
verbatim); else `current`. A current extraction that is not the latest
request (the latest was evicted) says whether its context or question
version differs from that request. A struck statement is printed with its
status and reason.

Prints JSON. Exits 1 when the paper has no extraction, or no such ID.
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus import extract
from corpus.keys import key_arg


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True, type=key_arg)
    ap.add_argument("--id")
    args = ap.parse_args()
    try:
        if args.id:
            out = extract.describe(extract.folder_of(args.key, args.id), statements=True)
        else:
            folders = extract.extraction_folders(args.key)
            if not folders:
                raise extract.Problem(f"{args.key}: no extractions")
            known = extract.latest()
            out = {"key": args.key, "extractions": [extract.describe(f, known=known) for f in folders]}
    except extract.Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
