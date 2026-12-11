#!/usr/bin/env python3
# corpus-command: extract run | read a paper whole for one question and subject; store the extraction
"""
Read a paper whole and store what the reader reports
(`corpus extract run --key K --question FILE --subject FILE`).

One model call per read: the whole paper, the question's prompt, no tools.
The reads are combined (statements matched by their quotes), every quote is
checked against the paper, and the result is stored under
extractions/{key}/{id}/. If a current extraction exists for the same paper,
question version, subject content and context, its ID is printed and no
call is made, unless --again. A run that was interrupted, or whose read
failed, is finished by the same command without repeating finished reads.

One extraction is current for a paper, question and subject: the newest. A
request under other context makes a new extraction, and the earlier one is
kept and reported as superseded.

--pages does not make an extraction of its own. The paper's text extraction
for the request is found (or made first), then one read with those PDF pages
attached as images adds the statements it read from the images to that
extraction, each marked with the pages supplied. The same pages again make
no call. Figure statements are not carried to an extraction that later
replaces this one; `extract show` lists the pages to run again.

--question FILE   the question (JSON: name, version, system, prompt, schema, ...)
--subject FILE    what it is asked about (JSON object with a "slug")
--context FILE    extra lines for the prompt (JSON array of strings)
--depth full|tail full (default): Sonnet, high effort, two reads, and a third
                  when the first two share under 80% of their statements; for
                  cited and defining papers. tail: Sonnet, low effort, one
                  read; for other papers that print the subject's name. A
                  tail request is answered by a current full extraction; a
                  full request on a paper read only at tail depth makes a new
                  extraction. A tail request is refused when the paper's last
                  extraction was full depth and is no longer current, unless
                  --demote.
--no-context      a one-off read without context for a subject that has one.
                  Without this flag such a run is refused: the subject's
                  context is the one last given to a run, and every
                  extraction made under other context is stale. A
                  --no-context read leaves that record alone and, when the
                  subject has a recorded context for this question, is
                  itself stale from the start. The record is kept per
                  question and subject: a question always asked without
                  context (unit-definition) stays current when another
                  question's runs give the same subject a context.
--pages 7,12      PDF pages to read as images, into the text extraction
--keys-file F     several papers; --workers papers at a time (default 2)

Calls bill the Claude subscription, never an API key. A supplement is
addressed as {parent}-{name}. Prints JSON.

A paper too long for one read (over 1.7 million characters, translation and
original together) is read in parts cut at its page markers, one call a
part for each read, and stored as one extraction ("read_in_parts" in the
result names the parts' pages). --pages for such a paper must lie in one part.

Exit 0: every paper is stored. Exit 1: nothing was stored (the request was
refused, or the one paper or every paper failed). Exit 4: some papers
failed and the rest are stored; each failed paper has "error" in the JSON.
Exit 3: the subscription's usage limit refused a call (a batch stops).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from corpus import extract, reader
from corpus.keys import add_key_args, resolve_keys


def supplied_file(path: str | None) -> dict | None:
    if not path:
        return None
    import hashlib
    return {"path": str(Path(path).resolve()), "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_key_args(ap)
    ap.add_argument("--question", required=True)
    ap.add_argument("--subject", required=True)
    ap.add_argument("--context")
    ap.add_argument("--depth", default="full", choices=sorted(extract.DEPTHS))
    ap.add_argument("--demote", action="store_true",
                    help="let a tail read replace a full-depth extraction that is no longer current")
    ap.add_argument("--no-context", action="store_true",
                    help="a one-off read without context for a subject that has one")
    ap.add_argument("--pages", help="PDF pages to attach as images, e.g. 7,12: one more read, which is given the paper's "
                                    "whole text as well as the images, and is added to the text extraction. A paper with no "
                                    "current text extraction for this question and subject gets one first (the usual "
                                    "--reads text reads), so the first --pages run costs those reads plus one")
    ap.add_argument("--image-only", action="store_true",
                    help="with --pages: a read given the page images and no paper text, so it is independent of the "
                         "text reads. Its statements are stored apart (result.json \"image_only_reads\"), never among the "
                         "extraction's statements; a quote it gives is checked against those pages' converted text only")
    ap.add_argument("--again", action="store_true", help="make a new extraction even if a current one exists")
    ap.add_argument("--workers", type=int, default=2, help="papers read at a time with --keys-file")
    ap.add_argument("--model", help="override the depth's model (tests; recorded as depth custom)")
    ap.add_argument("--effort", help="override the depth's effort (tests; recorded as depth custom)")
    args = ap.parse_args()

    keys = resolve_keys(args)
    if not keys:
        ap.error("give --key or --keys-file")
    try:
        question = extract.load_question(args.question)
        subject = extract.load_subject(args.subject)
        context = extract.load_context(args.context)
        pages = [int(p) for p in args.pages.split(",")] if args.pages else []
        extract.render(question, subject, context)
    except (extract.Problem, ValueError, OSError) as problem:
        print(str(problem), file=sys.stderr)
        return 1
    if args.no_context and args.context:
        ap.error("--no-context and --context exclude each other")
    if pages and len(keys) > 1:
        ap.error("--pages applies to one paper")
    supplied = {"question": supplied_file(args.question), "subject": supplied_file(args.subject),
                "context": supplied_file(args.context)}
    stop = []

    def one(key: str) -> dict:
        if stop:
            return {"key": key, "error": "not run: the usage limit was reached", "usage_limit": True}
        try:
            return extract.run(key, question, subject, context, pages=pages, image_only=args.image_only, depth=args.depth,
                               again=args.again, demote=args.demote, no_context=args.no_context,
                               model=args.model, effort=args.effort, supplied=supplied)
        except reader.UsageLimit as limit:
            stop.append(key)
            return {"key": key, "error": str(limit), "usage_limit": True}
        except (extract.Problem, reader.ReadFailed, FileNotFoundError, ValueError) as problem:
            return {"key": key, "error": str(problem)}

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = list(pool.map(one, keys))
    json.dump(results[0] if len(keys) == 1 else {"results": results}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    if any(r.get("usage_limit") for r in results):
        return 3
    failed = sum("error" in r for r in results)
    return 0 if not failed else 1 if failed == len(results) else 4


if __name__ == "__main__":
    sys.exit(main())
