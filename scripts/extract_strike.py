#!/usr/bin/env python3
# corpus-command: extract strike | mark one statement of an extraction as struck, and remember its quote
"""
Strike one statement (`corpus extract strike --key K --id ID --statement N --reason "..."`).

The statement stays in the result, marked struck with the reason, and its
quote is remembered in extractions/{key}/struck.json: when a later read of
the same paper for the same question and subject returns that quote, the
statement arrives already struck, with this reason.

Prints JSON. Exits 1 when there is no such extraction or statement.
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
    ap.add_argument("--id", required=True)
    ap.add_argument("--statement", required=True, type=int, help="the statement's n")
    ap.add_argument("--reason", required=True)
    args = ap.parse_args()
    if not args.reason.strip():
        ap.error("--reason must say why")
    try:
        out = extract.strike(args.key, args.id, args.statement, args.reason)
    except extract.Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
