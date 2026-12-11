#!/usr/bin/env python3
# corpus-command: extract cited-by | stored extractions whose statements cite a given paper
"""
Which units' extractions cite this paper
(`corpus extract cited-by --key K [--key K2 ...] [--keys-file F]`).

For a paper that has just been added: every statement in a current
extraction that cites it, grouped by question and subject. Matching is done
now, against the paper as the manifest has it today, so extractions made
before the paper arrived are found.

--question NAME   only extractions for this question
--all-statuses    stale and superseded extractions too (each row then says
                  which); struck statements and evicted extractions never

Per paper, under "subjects" -> "QUESTION/SUBJECT":
  matches      the statement's reference-list entry names the paper by a
               test the citation matcher accepts (test and score given)
  near_misses  a similar title under the acceptance threshold, or the same
               first author and year with no title test passed
  weak         the statement has only a citation as printed ("Bauer (1916)")
               and its surname and year are the paper's first author and year
Each row: the citing paper, extraction id, depth, statement number and
list, the citation as printed, the reference entry, and whether that entry
is verbatim in the citing paper ("entry_verbatim").

"citation_from" says where the paper's title was taken from: the manifest,
or, for a key the bib does not have yet, its markdown's title heading or
the acquisition note. "extractions_without_entries" counts the extractions
searched that carry no reference entries at all (weak matches only).
Prints JSON; no citing statement is not a failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from corpus import cited_by, manifest
from corpus.keys import nfc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", action="append", default=[])
    ap.add_argument("--keys-file")
    ap.add_argument("--question")
    ap.add_argument("--all-statuses", action="store_true")
    args = ap.parse_args()
    keys = [nfc(k) for k in args.key]
    if args.keys_file:
        text = Path(args.keys_file).read_text(encoding="utf-8")
        try:
            keys += [nfc(k) for k in json.loads(text)]
        except json.JSONDecodeError:
            keys += [nfc(line.split("#", 1)[0].strip()) for line in text.splitlines()
                     if line.split("#", 1)[0].strip()]
    keys = list(dict.fromkeys(keys))
    if not keys:
        ap.error("give --key or --keys-file")
    out = cited_by.cited_by(keys, manifest.load(track=False), question=args.question,
                            all_statuses=args.all_statuses)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
