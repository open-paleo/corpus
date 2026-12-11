#!/usr/bin/env python3
# corpus-command: find | reading list: which papers print the given names, with passages and pages
"""
A reading list for a set of names: which papers print them, how often, and
the passages, each with its PDF page (`corpus find --names FILE`).

This says which papers to read. It is not an answer to any question about
them: a passage is one paragraph, and the paper may say more elsewhere under
a name not in the list.

--names FILE   a JSON array of names, or one name per line. A name is matched
               as a phrase of whole words, case and accents ignored, no
               stemming; a name with a misread letter is not found.
--keys FILE    citation keys already cited for the subject (JSON array or one
               per line). Each is reported even when no name matches, and the
               ones the corpus does not hold are listed under coverage.
--only-cited   report only the papers in --keys: "does paper K print this
               name, and how often". This is how to restrict a search to a
               keys file: --keys alone restricts nothing, it only marks which
               of the papers found are already cited.
--max-passages N   passages printed per paper (default 20; counts are total).

A passage is a paragraph, or one item of a list. Each says whether it lies
in the paper's reference list ("in_references": after a References heading,
or an entry-shaped paragraph among others), and each paper gives its counts
with and without those ("names", "names_outside_references"); papers are
ordered by the count outside. The mark is a heuristic: on a hand-labelled
sample of 58 passages it missed 2 of 25 reference entries and marked 2 of 33
text passages as references (a numbered locality list, a caption printed
after the list; both since excluded). Read a passage before discarding it on
the mark alone.

A book held chapter by chapter (the manifest entry lists "chapters") is
reported with "whole_read": "no" and its chapter keys: read those.
"whole_read": "parts" (coverage: "read_in_parts") marks a paper too long for
one read: `extract run` reads it in several calls and stores one extraction.

Prints JSON. Exits 1 if --keys was given and the corpus holds none of them.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from corpus import extract, passages
from corpus.config import PDF_DIR
from corpus.keys import nfc, validate
from corpus.pages import is_empty
from corpus.quotes import paper_paths


def read_list(path: str) -> list[str]:
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = [line.split("#", 1)[0] for line in text.splitlines()]
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise SystemExit(f"{path}: expected a JSON array of strings, or one entry per line")
    return list(dict.fromkeys(item.strip() for item in data if item.strip()))


def characters(key: str) -> int:
    return sum(len(path.read_text(encoding="utf-8", errors="replace")) for _, path in paper_paths(key))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--names", required=True, help="file of names to look for")
    ap.add_argument("--keys", help="file of citation keys the record already cites")
    ap.add_argument("--only-cited", action="store_true",
                    help="report only the papers in --keys (does paper K print this name, and how often)")
    ap.add_argument("--max-passages", type=int, default=20)
    args = ap.parse_args()

    names = read_list(args.names)
    if not names:
        raise SystemExit("no names given")
    cited = [validate(nfc(k)) for k in read_list(args.keys)] if args.keys else []

    con = passages.connect()
    refreshed = passages.refresh(con)
    found = passages.search(con, names)
    patterns = {name: passages.pattern_of(name) for name in names}

    papers: dict[str, dict] = {}
    for path, entry in sorted(found.items()):
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        in_references = passages.ReferenceFinder(text)
        paper = papers.setdefault(entry["key"], {"key": entry["key"], "held": True, "names": {},
                                                 "names_outside_references": {},
                                                 "passage_count": 0, "passages": []})
        for _, (page, start, end, matched) in sorted(entry["passages"].items(), key=lambda kv: kv[1][1]):
            body = text[start:end]
            listed = in_references(start, end)
            for name in matched:
                # The index matched the phrase; count it in the text, at least once.
                count = max(1, len(patterns[name].findall(body)))
                paper["names"][name] = paper["names"].get(name, 0) + count
                if not listed:
                    outside = paper["names_outside_references"]
                    outside[name] = outside.get(name, 0) + count
            paper["passage_count"] += 1
            if len(paper["passages"]) < args.max_passages:
                paper["passages"].append({"page": page, "in": entry["label"], "in_references": listed,
                                          "names": matched, "text": body})

    for key in cited:
        if key not in papers:
            paths = [path for _label, path in paper_paths(key)]     # a supplement's file is elsewhere
            held = bool(paths) and not all(is_empty(path) for path in paths)
            papers[key] = {"key": key, "held": held, "names": {}, "names_outside_references": {},
                           "passage_count": 0, "passages": []}
            if not held:
                papers[key]["pdf_held"] = (PDF_DIR / f"{key}.pdf").is_file()
    if args.only_cited:
        if not args.keys:
            ap.error("--only-cited needs --keys")
        papers = {key: paper for key, paper in papers.items() if key in cited}
    for key, paper in papers.items():
        paper["cited"] = key in cited
        if paper["held"]:
            size = characters(key)
            paper["characters"] = size
            paper["whole_read"] = passages.whole_read(size)
            chapters = extract.chapters_of(key)
            if chapters:                             # a book read through its chapters, never whole
                paper["whole_read"] = "no"
                paper["chapters"] = [c["key"] for c in chapters]
        paper["passages_omitted"] = paper["passage_count"] - len(paper["passages"])

    files = con.execute("SELECT label, count(*) FROM files GROUP BY label").fetchall()
    out = {
        "names": names,
        "papers": sorted(papers.values(), key=lambda p: (-sum(p["names_outside_references"].values()),
                                                         -sum(p["names"].values()), p["key"])),
        "coverage": {
            "searched": {label: count for label, count in files},
            "index_refreshed": refreshed["indexed"] + refreshed["removed"],
            "matching": "whole words as a phrase; case and accents ignored; no stemming; "
                        "a name with a misread letter in it is not found",
            "names_without_a_match": [n for n in names if not any(n in p["names"] for p in papers.values())],
            "cited_not_held": [k for k in cited if not papers[k]["held"]],
            "cited_without_a_match": [k for k in cited if papers[k]["held"] and not papers[k]["names"]],
            "cannot_be_read_whole": [k for k, p in papers.items() if p.get("whole_read") == "no"],
            "read_in_parts": [k for k, p in papers.items() if p.get("whole_read") == "parts"],
        },
    }
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    if cited and not any(papers[k]["held"] for k in cited):
        print("none of the keys given is held", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
