#!/usr/bin/env python3
# corpus-command: repair table-pages | replace pages whose tables are wrongly converted with a vision read
"""
Replace whole pages of a marker conversion with a vision read of the page
image (`corpus repair table-pages --key K --pages 10,11,24`), for pages whose
tables `corpus qc tables --judge` faults. Spends the API balance: about
$0.02 to $0.05 a page.

A run without --apply reads the pages (cached, so --apply costs nothing
more) and reports, per page: the tables before and after, the verdict of the
table judge on each new table (Sonnet), and how many of the new page's
numbers are in the PDF's own text layer. --apply then writes the markdown
and records the pages in the manifest's conversion notes.

--pages SPEC       1-indexed PDF pages: "10-14, 24"
--judged           instead of --pages: every page holding a table the judge
                   calls damaged (runs the judge on all the paper's tables)
--judge-model      for --judged: haiku or sonnet (default sonnet)
--accept PAGE REASON
                   with --apply: the judge is wrong about this page's new
                   table. One page each time, only a page an earlier run held
                   back on the judge's verdict, and only the read it judged.
                   REASON says what the page image shows; it is kept in the
                   manifest (conversion.table_pages_accepted).

A page whose new tables are still judged damaged is not written without
--accept; it is listed, and the paper needs a person to look at that page.
A page that would lose text or its table is never written, whatever the flags:
move the text, or edit the markdown by hand.
Only the text between a page's marker and the next is replaced, so edits to
other pages survive. For a translated paper the pages are replaced in
K.original.md and then translated again into K.md
(`corpus convert retranslate`, about $0.02 a page more). Not for
convert_spread.py keys, whose markers are book pages.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from datetime import date
from pathlib import Path

from corpus import manifest, models, table_judge, tables
from corpus.supplementary import resolve_parent
from corpus.config import MD_DIR, SUPP_MD_DIR, VISION_CACHE, load_env
from corpus.io import atomic_write_json, atomic_write_text
from corpus.keys import nfc
from corpus.pages import MARKER
from corpus.pdf.render import page_turn_and_doubt, pdf_path, render_jpeg_file
from corpus.vision.ocr import ocr_one_page, select_prompt

CONTEXT = ("This page is being re-read because its tables were converted wrongly. Reproduce every table with one "
           "printed row per table row and every cell exactly as printed, in its own column; keep leader dots out. "
           "A measured section (numbered or lettered beds with thicknesses at the right) is a table of two or more "
           "columns: bed text, then each thickness column. Text set in two columns is prose, read down the left "
           "column and then the right: never pair lines across the columns. Use an HTML table only when cells are "
           "merged across rows or columns.")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def page_spec(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out += range(int(a), int(b) + 1)
        elif part:
            out.append(int(part))
    return sorted(set(out))


def page_span(text: str, page: int) -> tuple[int, int] | None:
    marks = list(MARKER.finditer(text))
    for i, m in enumerate(marks):
        if int(m.group(1)) == page:
            return m.end(), marks[i + 1].start() if i + 1 < len(marks) else len(text)
    return None


def next_marker(text: str, page: int) -> int | None:
    """The page number of the marker after `page`'s; None when it is the last."""
    marks = [int(m.group(1)) for m in MARKER.finditer(text)]
    at = marks.index(page) if page in marks else -1
    return marks[at + 1] if 0 <= at < len(marks) - 1 else None


def numbers_in_layer(new: str, layer: str) -> tuple[int, int]:
    """(numbers of two or more digits in the new text, how many of them the
    PDF text layer also has). Low agreement on a born-digital layer means the
    vision read changed numbers; on a scan layer it is only a hint."""
    have = set(NUMBER.findall(layer))
    mine = [n for n in NUMBER.findall(re.sub(r"<[^>]+>", " ", new)) if len(n.replace(",", "").replace(".", "")) >= 2]
    return len(mine), sum(n in have for n in mine)


def text_lost(new: str, old: str, layer: str) -> str | None:
    """Why a read must not replace the page: it lost the table, or most of the
    text. dalsasso2011a p. 2, print too small to read, came back as headings
    and [ILLEGIBLE]. Measured against the PDF's text layer where the page has
    one, else against the text now in the markdown."""
    def size(text: str) -> int:
        text = re.sub(r"<[^>]+>|!\[[^\]]*\]\([^)]*\)|\]\([^)]*\)|\[ILLEGIBLE\]", " ", text)
        return sum(c.isalnum() for c in text)
    if tables.find(old) and not tables.find(new):
        return "the new read has no table"
    kept, before = size(new), size(layer) if size(layer) >= 200 else size(old)
    if before >= 200 and kept < before / 2:
        return f"the new read has {kept} letters and figures where the page has {before}"
    return None


def _letters(text: str) -> str:
    text = re.sub(r"\]\([^)]*\)|</?(?:sup|sub|span|i|b|em|strong)\b[^>]*>", "", text)
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", text).lower())


def neighbour_text_dropped(new: str, old: str, elsewhere: str, own: str, beside: list[str]) -> list[str]:
    """Sentences of the old page that the PDF prints on the page before or after
    it, and that would stand nowhere once `new` replaces `old`. Marker files the
    end of one page under the next one's marker, so replacing a table page
    deleted them from 22 papers (li2018a lost four paragraphs; 2026-12-27)."""
    after, own, beside = _letters(elsewhere) + "\n" + _letters(new), _letters(own), [_letters(b) for b in beside]
    lost = []
    prose = re.sub(r"(?m)^[ \t]*\|.*$", "", re.sub(r"<table.*?</table>", "", old, flags=re.S | re.I))
    for sentence in re.split(r"(?<=[.;:。;])\s+|\n\s*\n", prose):
        x = _letters(sentence)
        if len(x) < (12 if re.search("[\u3040-\u9fff]", x) else 25):
            continue
        pieces = [x[i:i + 10] for i in range(0, len(x) - 9, 4)]
        found = lambda text: sum(p in text for p in pieces) / len(pieces)      # noqa: E731
        if found(after) < 0.5 and found(own) < 0.5 and max(map(found, beside), default=0) >= 0.6:
            lost.append(sentence.strip())
    return lost


def read_id(markdown: str) -> str:
    return hashlib.sha256(markdown.encode()).hexdigest()[:16]


def accepted_pages(pairs: list[list[str]], held: dict, applying: bool) -> dict[int, str]:
    """{page: reason} from --accept, or ValueError. An override is a decision
    about one page someone looked at: passed for every page of 24 papers in a
    loop, it switched the checks off where nothing had been questioned, and
    text was deleted (2026-12-27)."""
    out: dict[int, str] = {}
    for page, reason in pairs:
        if not page.isdigit():
            raise ValueError(f"--accept takes one page and a reason, not {page!r}")
        if not applying:
            raise ValueError("--accept goes with --apply, after a dry run has held the page back")
        if page not in held:
            raise ValueError(f"p. {page}: no earlier run held this page back on the judge's verdict, so there is nothing to accept")
        if len(reason.split()) < 4:
            raise ValueError(f"p. {page}: say what the page image shows and why the judge is wrong, not {reason!r}")
        if int(page) in out or reason.strip() in out.values():
            raise ValueError(f"p. {page}: each page is accepted once, for its own reason")
        out[int(page)] = reason.strip()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True)
    ap.add_argument("--pages")
    ap.add_argument("--judged", action="store_true")
    ap.add_argument("--judge-model", choices=("haiku", "sonnet"), default="sonnet")
    ap.add_argument("--accept", nargs=2, action="append", default=[], metavar=("PAGE", "REASON"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    key = nfc(args.key)
    path = MD_DIR / f"{key}.md"
    translated = (MD_DIR / f"{key}.original.md").is_file()
    if translated:                          # the conversion is the original; its translation follows below
        path = MD_DIR / f"{key}.original.md"
    entries = manifest.load(track=False)
    supplement = None                       # (parent, name) when the key is a supplement, {parent}-{name}
    if not path.is_file():
        path = SUPP_MD_DIR / f"{key}.md"
        supplement = resolve_parent(key, entries.keys())
        if not path.is_file() or not supplement:
            sys.exit(f"{key}: no markdown under this key or supplement name")
    text = path.read_text(encoding="utf-8")
    cache_dir = VISION_CACHE / key / "table-pages"
    held_file = cache_dir / "held.json"     # pages held back on the judge's verdict: {page: {read, judge, at}}
    held_before = json.loads(held_file.read_text(encoding="utf-8")) if held_file.is_file() else {}
    try:
        accepted = accepted_pages(args.accept, held_before, args.apply)
    except ValueError as error:
        sys.exit(f"{key}: {error}")
    judge_model, think = (models.HAIKU, True) if args.judge_model == "haiku" else (models.SONNET, False)
    spent = 0.0
    if args.judged:
        found = [{"key": key, "page": t["page"], "table": text[t["start"]:t["end"]]} for t in tables.find(text) if t["page"]]
        before = table_judge.judge_all(found, judge_model, think=think)
        spent += table_judge.spent(before)
        pages = sorted({v["page"] for v in before if v["verdict"] == "damaged"})
    elif args.pages:
        pages = page_spec(args.pages)
    else:
        ap.error("give --pages or --judged")
    if not pages:
        print(f"{key}: no page to repair")
        return 0
    prompt, prompt_id = select_prompt(CONTEXT)
    prompt_id += "+tables-v1"
    cache_dir.mkdir(parents=True, exist_ok=True)
    load_env()
    import anthropic
    import pypdfium2 as pdfium

    pdf = pdf_path(key)
    doc = pdfium.PdfDocument(str(pdf))
    layers = {p: doc[p - 1].get_textpage().get_text_bounded() if 0 < p <= len(doc) else "" for p in pages}
    page_total = len(doc)
    looked = {p: page_turn_and_doubt(doc, p - 1) if 0 < p <= len(doc) else (0, False) for p in pages}
    turns = {p: turn for p, (turn, _) in looked.items()}                              # printed sideways
    extra_layers = {}
    for p in pages:                          # the pages after one whose following marker is missing
        follows = next_marker(text, p)
        if follows != p + 1:
            for q in range(p + 1, min(follows or page_total + 1, page_total + 1)):
                extra_layers[q] = doc[q - 1].get_textpage().get_text_bounded()
    near = {p: [doc[q - 1].get_textpage().get_text_bounded() for q in (p - 1, p + 1) if 0 < q <= page_total] for p in pages}
    doc.close()

    async def read_all() -> dict[int, dict]:
        client = anthropic.AsyncAnthropic()
        gate = asyncio.Semaphore(3)

        async def one(page: int):
            async with gate:
                jpeg = render_jpeg_file(pdf, page - 1, dpi=150, turn=turns[page])
                try:
                    # a page now turned upright is read afresh, not taken from a sideways read in the cache
                    return page, await ocr_one_page(client, models.SONNET, prompt,
                                                    prompt_id + ("+turned" if turns[page] else ""), page - 1, jpeg, cache_dir)
                except Exception as error:                          # noqa: BLE001 - report the page, go on
                    return page, {"error": str(error)[:200]}
        return dict(await asyncio.gather(*(one(p) for p in pages)))

    reads = asyncio.run(read_all())
    spent += sum(models.cost(models.SONNET, r.get("input_tokens", 0), r.get("output_tokens", 0),
                             r.get("cache_read", 0), r.get("cache_write", 0))
                 for r in reads.values() if not r.get("cached_hit") and "error" not in r)
    new_tables = [{"key": key, "page": p, "table": r["markdown"][t["start"]:t["end"]]}
                  for p, r in reads.items() if "error" not in r for t in tables.find(r["markdown"])]
    after = table_judge.judge_all(new_tables, models.SONNET) if new_tables else []
    spent += table_judge.spent(after)
    write, held, overruled = [], [], {}
    for page in pages:
        read, span = reads[page], page_span(text, page)
        if "error" in read or span is None:
            print(f"  p. {page}: NOT READ ({read.get('error', 'no page marker in the markdown')})")
            held.append(page)
            continue
        follows = next_marker(text, page)
        if follows != page + 1 and page < page_total and any(len(extra_layers.get(q, "")) > 600 for q in range(page + 1, follows or page_total + 1)):
            # hattori2021a: marker filed pages 77-83 under the marker of page 76, and replacing "page 76" removed them
            print(f"  p. {page}: NOT WRITTEN (the markdown has no marker for the following page, so text of later pages "
                  f"is filed under this one and would be lost: reconvert the paper or add the markers first)")
            held.append(page)
            continue
        old = text[span[0]:span[1]]
        others = text[:span[0]] + text[span[1]:] + "\n".join(r["markdown"] for q, r in reads.items() if q != page and "error" not in r)
        if dropped := neighbour_text_dropped(read["markdown"], old, others, layers[page], near[page]):
            print(f"  p. {page}: NOT WRITTEN (text of the page beside it is filed here and would be deleted; move it to "
                  f"its own page in {path.name}{' and in the translation' if translated else ''}, then run this again):")
            for sentence in dropped:
                print(f"      {sentence[:160]}")
            held.append(page)
            continue
        if (loss := text_lost(read["markdown"], old, layers[page])):
            print(f"  p. {page}: NOT WRITTEN ({loss}: look at the page; if the read is right, edit the markdown by hand)")
            held.append(page)
            continue
        verdicts = [v for v in after if v["page"] == page]
        bad = [v for v in verdicts if v["verdict"] in ("damaged", "error", "unclear")]
        total, shared = numbers_in_layer(read["markdown"], layers[page])
        print(f"  p. {page}{' (turned upright)' if turns[page] else ''}{' (CHECK which way up it was read)' if looked[page][1] else ''}: tables {len(tables.find(old))} -> {len(verdicts)}; "
              f"{len(old)} -> {len(read['markdown'])} characters; "
              + (f"numbers in the text layer {shared}/{total}; " if len(NUMBER.findall(layers[page])) >= 5
                 else "no numbers in this page's text layer to compare; ")
              + ("new tables: " + ", ".join(v["verdict"] for v in verdicts) if verdicts else "no table in the new read"))
        for v in bad:
            print(f"      STILL {v['verdict']}: {v['reason'][:240]}")
        judged = [v["reason"] for v in bad]
        if not bad:
            held_before.pop(str(page), None)
        elif page in accepted and held_before[str(page)]["read"] == read_id(read["markdown"]):
            overruled[page] = {"reason": accepted[page], "judge": judged, "at": date.today().isoformat()}
            held_before.pop(str(page), None)
        else:
            if page in accepted:
                print("      NOT ACCEPTED: the read has changed since the run that held it back; look again at what the judge says now")
            held_before[str(page)] = {"read": read_id(read["markdown"]), "judge": judged, "at": date.today().isoformat()}
            held.append(page)
            continue
        write.append(page)
    atomic_write_json(held_file, held_before)
    print(f"{key}: {len(write)} pages to write, {len(held)} held back {held if held else ''}; spent ${spent:.2f}")
    if not args.apply:
        print("dry run: --apply writes the pages")
        return 1 if held else 0
    for page in sorted(write, reverse=True):
        a, b = page_span(text, page)
        text = text[:a] + "\n\n" + reads[page]["markdown"].strip() + "\n\n" + text[b:]
    atomic_write_text(path, text)
    note = "" if not write else (f"pages {', '.join(map(str, write))} replaced by vision reads (claude-vision, {date.today().isoformat()}): "
            + ("tables printed sideways, read again upright" if all(turns[n] for n in write) else "tables wrongly converted by marker"))

    def record(m: dict) -> None:
        conv = (m[supplement[0]].setdefault("supplementary", {}).setdefault(supplement[1], {}) if supplement
                else m[key].setdefault("conversion", {}))
        conv["notes"] = "; ".join(x for x in (conv.get("notes"), note) if x)
        conv["table_pages_repaired"] = sorted(set(conv.get("table_pages_repaired") or []) | set(write))
        if overruled:
            conv["table_pages_accepted"] = {**(conv.get("table_pages_accepted") or {}), **{str(p): o for p, o in overruled.items()}}
        if turned := {p for p in write if turns[p]}:
            conv["turned_pages"] = sorted(set(conv.get("turned_pages") or []) | turned)
        if held:
            conv["table_pages_unresolved"] = sorted(held)
        else:
            conv.pop("table_pages_unresolved", None)
        left = sorted(set((conv.get("table_check") or {}).get("damaged_table_pages") or []) - set(write))
        if write and (conv.get("table_check") or {}).get("action") in (None, "clean", "damaged pages found", "pages repaired"):
            # what `corpus report outstanding` reads; a batch's held or blocked verdict is left alone
            conv["table_check"] = {"at": date.today().isoformat(), "action": "damaged pages found" if left else "pages repaired",
                                   "by": "repair table-pages", **({"damaged_table_pages": left} if left else {}),
                                   **({"held_back": sorted(held)} if held else {})}
    if write or held:
        manifest.update(record)
    if translated and write:
        done = subprocess.run([sys.executable, str(Path(__file__).parent / "convert_retranslate.py"), "--key", key,
                               "--pages", ",".join(map(str, write)), "--apply"], capture_output=True, text=True)
        print((done.stdout + done.stderr).strip()[-1500:])
        if done.returncode:
            return 1
    return 1 if held else 0


if __name__ == "__main__":
    sys.exit(main())
