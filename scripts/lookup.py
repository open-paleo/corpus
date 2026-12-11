#!/usr/bin/env python3
# corpus-command: lookup | which paper is this: by DOI, or by a reference-list entry
"""
Find the paper for a DOI (`corpus lookup --doi 10.1234/abc [--doi ...]`).

Two sources, both reported:
- the manifest: keys whose citation carries the DOI;
- the text: papers that print the DOI, from the passage index, with the PDF
  page of each occurrence. A DOI on a paper's first two pages is taken as the
  paper's own ("own_doi"); one printed later is a citation of another work.
  This finds a held paper whose manifest entry has no DOI yet.

--reference "ENTRY" (repeatable) takes a reference-list entry as some paper
prints it and returns every manifest entry that a test puts forward: DOI in
the entry, the held title inside it, a similar title (year within one), the
same first author, year and page range, or the cited title's words all in
the held title. Each candidate carries its test, a score and "accepted";
similar titles below the acceptance threshold are listed as near misses.
An entry copied from a paper carries that paper's errors, so read the
candidates: no candidate is a claim that the paper is the same.

Each key is reported with whether its PDF and markdown are held. Prints
JSON; a DOI or entry nothing matches is a result (empty lists), not a failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from corpus import passages
from corpus.config import MD_DIR, PDF_DIR
from corpus.manifest import load as manifest_load
from corpus.pages import is_empty


def normal(doi: str) -> str:
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I)
    return doi.rstrip(".,;)").lower()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doi", action="append", default=[], help="a DOI or doi.org URL (repeatable)")
    ap.add_argument("--reference", action="append", default=[],
                    help="a reference-list entry as printed (repeatable)")
    args = ap.parse_args()
    if not args.doi and not args.reference:
        ap.error("give --doi or --reference")

    manifest = manifest_load()
    by_doi: dict[str, list[str]] = {}
    for key, entry in manifest.items():
        doi = entry.get("doi") or (entry.get("citation") or {}).get("doi")
        if doi:
            by_doi.setdefault(normal(str(doi)), []).append(key)

    def held(key: str) -> dict:
        return {"key": key, "pdf": (PDF_DIR / f"{key}.pdf").is_file(),
                "markdown": not is_empty(MD_DIR / f"{key}.md")}

    results = []
    if args.reference:
        from corpus import cite_match
        index = cite_match.build_index(manifest)
        for entry in args.reference:
            rows = cite_match.candidates(entry, index)
            for row in rows:
                citation = manifest[row["key"]].get("citation") or {}
                row.update({**held(row["key"]), "title": citation.get("title"), "year": citation.get("year"),
                            "author": citation.get("author")})
                row.pop("pdf", None)
                row["pdf"] = held(row["key"])["pdf"]
            results.append({"reference": entry, "candidates": rows})
    if args.doi:
        con = passages.connect()
        passages.refresh(con)
    for given in args.doi:
        doi = normal(given)
        printed: dict[str, list] = {}
        for entry in passages.search(con, [doi]).values():
            pages = sorted({page for page, _, _, _ in entry["passages"].values() if page is not None})
            printed.setdefault(entry["key"], []).extend(pages or [None])
        text = [{**held(key), "pages": pages, "own_doi": any(p is not None and p <= 2 for p in pages)}
                for key, pages in sorted(printed.items())]
        results.append({"doi": doi, "manifest": [held(key) for key in sorted(by_doi.get(doi, []))],
                        "printed_in": sorted(text, key=lambda row: (not row["own_doi"], row["key"]))})
    json.dump(results[0] if len(results) == 1 else results, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
