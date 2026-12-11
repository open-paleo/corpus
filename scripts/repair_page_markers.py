#!/usr/bin/env python3
# corpus-command: repair page-markers | add page markers to a conversion that has none
"""
Add `<!-- page N -->` markers to a conversion made before markers were
written (`corpus repair page-markers --key K [--apply]`, `--all` for every
such paper). Free: no model call.

Without markers a quote from the paper has no page (`corpus quote check`,
`extract run` report page null) and no page can be repaired or read again.

Each page's start is found by its own text: the page's cached vision read
when there is one, else the PDF's text layer. The first line of that text
(of 24 folded characters or more) that occurs in the markdown after the page
before, within a few pages' length, is the page's anchor; the marker goes at
the start of that line, or splits the paragraph there when the page begins
mid-paragraph. Lines above the anchor that were not found (a running head
the clean-up removed, a line the conversion changed) stay with the page
before: a marker can sit a line or two late, never early.

A page with no anchor (a plate, a blank) gets its marker directly before the
next page's, so it is empty. The report gives, per paper, the pages anchored
and each page whose text is under half or over twice the length of its
reference: read those before trusting the split.

A translated paper has its original marked this way. Its translation is
marked only when both files have the same number of `---` page separators,
by counting them; otherwise it is reported and left alone.

Dry run unless --apply. Nothing is written when fewer than --min-share of
the pages (default 0.8) are anchored.
"""
from __future__ import annotations

import argparse
import sys

from corpus import manifest
from corpus.config import MD_DIR, PDF_DIR, VISION_CACHE
from corpus.io import atomic_write_text, read_json
from corpus.keys import nfc
from corpus.pages import MARKER, marker
from corpus.quotes import fold, folded

SEPARATOR = "\n\n---\n\n"


def references(key: str) -> tuple[dict[int, str], str]:
    """{PDF page: its text}, and where it came from ("vision cache" or "text layer")."""
    cached = {}
    for f in sorted((VISION_CACHE / key).glob("page-*.json")):
        text = (read_json(f) or {}).get("markdown")
        if text and f.stem.split("-")[1].isdigit():
            cached[int(f.stem.split("-")[1])] = text
    pdf = PDF_DIR / f"{key}.pdf"
    if not pdf.is_file():
        return cached, "vision cache"
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    total = len(doc)
    if len(cached) >= 0.9 * total:
        doc.close()
        return {p: cached.get(p, "") for p in range(1, total + 1)}, "vision cache"
    layer = {p: doc[p - 1].get_textpage().get_text_bounded().replace("\r", "") for p in range(1, total + 1)}
    doc.close()
    return layer, "text layer"


def place(text: str, pages: dict[int, str]) -> tuple[dict[int, int], dict[int, int]]:
    """({page: offset in `text` where it starts}, {page: index of the line used as anchor})."""
    plain, index = fold(text)
    starts, used, at, passed = {}, {}, 0, 0
    for page in sorted(pages):
        lines = [line for line in pages[page].splitlines() if line.strip()]
        passed += len(folded(pages[page]))           # the pages since the last anchor, this one included
        reach = at + 3 * passed + 3000
        for n, line in enumerate(lines[:15]):
            anchor = folded(line)[:40]
            if len(anchor) < 24:
                continue
            hit = plain.find(anchor, at, reach + len(anchor))
            if hit >= 0:
                starts[page], used[page], at, passed = index[hit], n, hit + len(anchor), 0
                break
    return starts, used


def insert(text: str, starts: dict[int, int], pages: list[int]) -> str:
    """`text` with a marker for every page: at its start, or before the next page's when it has none."""
    where: dict[int, list[int]] = {}
    following = len(text)
    for page in sorted(pages, reverse=True):
        offset = 0 if page == min(pages) else starts.get(page, following)
        if page in starts or page == min(pages):
            while offset and not text[offset - 1].isspace():     # never inside a word or its markup
                offset -= 1
            line = text.rfind("\n", 0, offset) + 1
            if not text[line:offset].strip():
                offset = line
        where.setdefault(offset, []).insert(0, page)
        following = offset
    out, at = [], 0
    for offset in sorted(where):
        out.append(text[at:offset].rstrip("\n") if offset else "")
        out.append("".join(("\n\n" if out[-1] or i else "") + marker(p) for i, p in enumerate(where[offset])) + "\n\n")
        at = offset
    out.append(text[at:].lstrip("\n"))
    return "".join(out)


def repair(key: str, apply: bool, min_share: float) -> dict:
    translated = (MD_DIR / f"{key}.original.md").is_file()
    path = MD_DIR / (f"{key}.original.md" if translated else f"{key}.md")
    text = path.read_text(encoding="utf-8")
    if MARKER.search(text):
        if not translated or MARKER.search((MD_DIR / f"{key}.md").read_text(encoding="utf-8")):
            return {"key": key, "skipped": "already has markers"}
        numbers = [int(m.group(1)) for m in MARKER.finditer(text)]      # only the translation lacks them
        other = (MD_DIR / f"{key}.md").read_text(encoding="utf-8")
        if other.count(SEPARATOR) != len(numbers) - 1:
            return {"key": key, "skipped": f"the original has {len(numbers)} markers and the translation "
                                           f"{other.count(SEPARATOR) + 1} page separators: translate it again"}
        twin = SEPARATOR.join(marker(p) + "\n\n" + part.strip("\n") for p, part in zip(numbers, other.split(SEPARATOR)))
        if apply:
            atomic_write_text(MD_DIR / f"{key}.md", twin + "\n")
        return {"key": key, "file": f"{key}.md", "source": "page separators, numbered as the original", "pages": len(numbers),
                **({"written": True} if apply else {})}
    pages, source = references(key)
    if not pages:
        return {"key": key, "skipped": "no PDF and no cached pages to place the markers by"}
    if text.count(SEPARATOR) == len(pages) - 1 and len(pages) > 1 and source != "vision cache":
        # a vision conversion joined page by page, its cache gone: the separators are the page breaks
        conv = (manifest.load(track=False).get(key) or {}).get("conversion") or {}
        if conv.get("tool") == "claude-vision":
            new = SEPARATOR.join(marker(p) + "\n\n" + part.strip("\n") for p, part in zip(sorted(pages), text.split(SEPARATOR)))
            if apply:
                atomic_write_text(path, new + "\n")

                def by_separator(m: dict) -> None:
                    c = m[key].setdefault("conversion", {})
                    c["notes"] = "; ".join(x for x in (c.get("notes"), "page markers added at the page separators") if x)
                manifest.update(by_separator)
            return {"key": key, "file": path.name, "source": "page separators", "pages": len(pages),
                    **({"written": True} if apply else {}),
                    **({"translation": "NOT marked"} if translated else {})}
    starts, used = place(text, pages)
    with_text = [p for p in pages if len(folded(pages[p])) >= 200]
    share = sum(p in starts for p in with_text) / len(with_text) if with_text else 0.0
    new = insert(text, starts, sorted(pages))
    sizes = {int(m.group(1)): len(folded(body)) for m, body in zip(MARKER.finditer(new), MARKER.split(new)[2::2])}
    odd = [p for p in with_text if p in starts and not 0.5 <= (sizes.get(p, 0) + 1) / (len(folded(pages[p])) + 1) <= 2]
    out = {"key": key, "file": path.name, "source": source, "pages": len(pages), "anchored": len(starts),
           "share_of_text_pages": round(share, 2), "anchor_below_first_line": sum(1 for n in used.values() if n),
           "not_anchored": [p for p in with_text if p not in starts][:30], "length_off": odd[:30]}
    assert MARKER.sub("", new).split() == text.split(), "the text changed"
    if share < min_share:
        out["skipped"] = f"only {share:.0%} of the pages with text were placed"
        return out
    twin = None
    if translated:
        translation = MD_DIR / f"{key}.md"
        other = translation.read_text(encoding="utf-8")
        if other.count(SEPARATOR) == text.count(SEPARATOR) == len(pages) - 1 and not MARKER.search(other):
            twin = SEPARATOR.join(marker(p) + "\n\n" + part.strip("\n") for p, part in zip(sorted(pages), other.split(SEPARATOR)))
            out["translation"] = "marked by its page separators"
        else:
            out["translation"] = "NOT marked: its page separators do not match the original's"
    if apply:
        atomic_write_text(path, new)
        if twin is not None:
            atomic_write_text(MD_DIR / f"{key}.md", twin + ("\n" if not twin.endswith("\n") else ""))

        def note(m: dict) -> None:
            conv = m[key].setdefault("conversion", {})
            conv["notes"] = "; ".join(x for x in (conv.get("notes"), f"page markers added from the {source} "
                                                  f"({len(starts)} of {len(pages)} pages placed by their text)") if x)
        manifest.update(note)
        out["written"] = True
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", action="append")
    ap.add_argument("--all", action="store_true", help="every held paper whose markdown has no marker")
    ap.add_argument("--min-share", type=float, default=0.8)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if args.all:
        keys = []
        for k in sorted(manifest.load(track=False)):
            f = MD_DIR / f"{k}.md"
            if f.is_file() and f.stat().st_size > 2000 and not MARKER.search(f.read_text(encoding="utf-8")):
                keys.append(k)
    elif args.key:
        keys = [nfc(k) for k in args.key]
    else:
        ap.error("give --key or --all")
    bad = 0
    for key in keys:
        if not (MD_DIR / f"{key}.md").is_file():
            print(f"{key}: no markdown")
            bad += 1
            continue
        r = repair(key, args.apply, args.min_share)
        bad += "skipped" in r
        print("  ".join(f"{k}={v}" for k, v in r.items() if v not in ([], None)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
