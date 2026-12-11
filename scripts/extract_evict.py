#!/usr/bin/env python3
# corpus-command: extract evict | mark an extraction as evicted: its statements are never returned again
"""
Mark an extraction as evicted (`corpus extract evict --key K --id ID --reason "..."`).

The folder stays, with the reason and date. No command returns its statements
again, and the same request run afterwards makes a new extraction.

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
    ap.add_argument("--reason", required=True)
    args = ap.parse_args()
    if not args.reason.strip():
        ap.error("--reason must say why")
    try:
        out = extract.evict(args.key, args.id, args.reason)
    except extract.Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
