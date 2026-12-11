#!/usr/bin/env python3
# corpus-command: repair tables-batch | judge every table of a list of papers and repair the damaged pages, within a budget
"""
The table clean-up for a list of papers, in order, stopping at a budget
(`corpus repair tables-batch --keys-file F --limit 40 --budget 25`).
Spends the API balance. Per paper:

1. skip: no markdown or PDF, translated (unless --translated: then the
   original is judged and repaired and the repaired pages translated again;
   one needing a whole conversion is held), a two-page-spread conversion, a vision conversion none of whose
   tables carries a structural sign, a paper already done (`--log`).
2. judge every table with Haiku (thinking on); tables it calls "minor" get a
   second look from Sonnet. Damaged pages are those either model faults,
   plus pages marker left empty (intake_qc.dropped_pages) and pages with a
   table caption but no table (tables.captions_without_table).
3. a marker paper whose text layer is a scan's OCR and that has any damaged
   page, or any paper with more than a third of its pages damaged, is
   converted whole by vision OCR; one over --whole-max pages is held for a
   person to approve instead. Otherwise the damaged pages are replaced
   (`corpus repair table-pages --apply`), and pages whose new tables still
   fail stay as they were, recorded in conversion.table_pages_unresolved.

One line per paper goes to .runtime/logs/table_cleanup.jsonl; the summary
gives cost per paper, per table judged and per page repaired.

--pages-only K,...  never convert these whole (a very long scan)
--redo K,...        take these up again though the log has them
--dry-run   judge only (still spends on judging), repair nothing
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from corpus import manifest, models, table_judge, tables
from corpus.config import LOG_DIR, MD_DIR, PDF_DIR, ROOT
from corpus.keys import nfc

SERIOUS = ("swallowed text", "stacked rows")
CONTEXT = ("Reproduce every table with one printed row per table row and every cell exactly as printed, in its own "
           "column; keep leader dots out. A measured section (beds with thicknesses at the right) is a table: bed "
           "text, then each thickness column. Text set in two columns is prose, read down the left column and then "
           "the right: never pair lines across the columns. Use an HTML table only when cells are merged across "
           "rows or columns.")
LOG = LOG_DIR / "table_cleanup.jsonl"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module                      # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


def is_scan(key: str) -> bool:
    import pypdfium2 as pdfium
    layer = load("qc_textlayer")
    doc = pdfium.PdfDocument(str(PDF_DIR / f"{key}.pdf"))
    try:
        step = max(1, len(doc) // 6)
        sample = list(range(0, len(doc), step))[:6]
        return sum(layer.page_is_scan(doc[i]) for i in sample) > len(sample) / 2
    finally:
        doc.close()


def run(args: list[str]) -> str:
    done = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True)
    return done.stdout + done.stderr


def one(key: str, entry: dict, args, qc) -> dict:
    conv = entry.get("conversion") or {}
    tool, row = conv.get("tool"), {"key": key, "tool": conv.get("tool"), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    md = MD_DIR / f"{key}.md"
    if not md.is_file() or not (PDF_DIR / f"{key}.pdf").is_file():
        return {**row, "action": "skipped", "why": "no markdown or PDF"}
    translated = (MD_DIR / f"{key}.original.md").is_file()
    if translated and not args.translated:
        return {**row, "action": "skipped", "why": "translated"}
    if translated:
        md = MD_DIR / f"{key}.original.md"         # tables are judged and repaired in the original
        row["translated_from"] = conv.get("translated_from")
    if "spread" in (conv.get("notes") or "").lower():
        return {**row, "action": "skipped", "why": "spread conversion"}
    text = md.read_text(encoding="utf-8", errors="replace")
    found = [t for t in tables.find(text) if t["page"]]
    flagged = [t for t in found if any(s in tables.signs(t) for s in SERIOUS)]
    if tool != "marker" and not flagged:
        return {**row, "action": "skipped", "why": "vision conversion, no flagged table"}
    pages = conv.get("page_count") or 0
    dropped = qc.dropped_pages(key) if tool == "marker" else []
    bare = tables.captions_without_table(text) if tool == "marker" else []
    items = [{"key": key, "page": t["page"], "table": text[t["start"]:t["end"]]} for t in found]
    first = table_judge.judge_all(items, models.HAIKU, think=True) if items else []
    again = [item for item, v in zip(items, first) if v["verdict"] in ("minor", "unclear", "error")]
    second = table_judge.judge_all(again, models.SONNET) if again else []
    spent = table_judge.spent(first) + table_judge.spent(second)
    bad = {v["page"] for v in first + second if v["verdict"] == "damaged"}
    damaged = sorted(bad | set(dropped) | set(bare))
    row.update({"pages": pages, "tables": len(items), "second_looks": len(again), "judge_cost": round(spent, 4),
                "damaged_table_pages": sorted(bad), "dropped_pages": dropped, "caption_only_pages": bare,
                "reasons": [f"p. {v['page']}: {v['reason'][:200]}" for v in first + second if v["verdict"] == "damaged"]})
    if not damaged:
        return {**row, "action": "clean", "cost": round(spent, 4)}
    if args.dry_run:
        return {**row, "action": "dry run", "cost": round(spent, 4)}
    scan = tool == "marker" and is_scan(key)
    row["scan_layer"] = scan
    if key not in args.pages_only_keys and (scan or (pages and len(damaged) > pages / 3)):
        if translated:
            return {**row, "action": "held", "why": f"translated paper needing a whole conversion and translation ({pages} pages)",
                    "cost": round(spent, 4)}
        if pages > args.whole_max:
            return {**row, "action": "held", "why": f"whole conversion of {pages} pages is over --whole-max", "cost": round(spent, 4)}

        def flag(m: dict) -> None:
            c = m[key].setdefault("conversion", {})
            c["vision_ocr_needed"] = True
            c["vision_ocr_reason"] = (f"table clean-up: {len(bad)} pages with damaged tables, {len(dropped)} dropped pages"
                                      + ("; scan-OCR text layer" if scan else ""))
        manifest.update(flag)
        out = run(["scripts/convert_vision.py", "--key", key, "--force", "--extra-context", CONTEXT])
        cost = re.search(r"Total cost: \$([\d.]+)", out)
        partial = re.search(r"partial=(\d+)", out)
        ok = bool(cost) and "ok=1" in out
        after = tables.find(md.read_text(encoding="utf-8", errors="replace")) if ok else []
        again = table_judge.judge_all([{"key": key, "page": t["page"], "table": md.read_text(encoding="utf-8")[t["start"]:t["end"]]}
                                       for t in after if t["page"]], models.HAIKU, think=True) if after else []
        spent += table_judge.spent(again) + (float(cost.group(1)) if cost else 0)
        return {**row, "action": "whole vision" if ok else "FAILED whole vision", "repair_cost": float(cost.group(1)) if cost else None,
                "pages_read": pages, "blocked_pages": int(partial.group(1)) if partial else 0,
                "still_damaged": sorted({v["page"] for v in again if v["verdict"] == "damaged"}),
                "tables_after": len(again), "cost": round(spent, 4), "output_tail": "" if ok else out[-400:]}
    out = run(["scripts/repair_table_pages.py", "--key", key, "--pages", ",".join(map(str, damaged)), "--apply"])
    tail = re.search(r"(\d+) pages to write, (\d+) held back (\[[^\]]*\])?.*?spent \$([\d.]+)", out)
    if not tail:
        return {**row, "action": "FAILED page repair", "cost": round(spent, 4), "output_tail": out[-400:]}
    low = [int(m.group(1)) for m in re.finditer(r"p\. (\d+): .*?numbers in the text layer (\d+)/(\d+)", out)
           if int(m.group(3)) >= 10 and int(m.group(2)) < 0.7 * int(m.group(3))]
    spent += float(tail.group(4))
    again = re.search(r"retranslated (\d+) pages, (\d+) left as they were.*?spent \$([\d.]+)", out)
    if again:
        spent += float(again.group(3))
        row.update({"pages_retranslated": int(again.group(1)), "pages_not_retranslated": int(again.group(2)),
                    "translation_cost": float(again.group(3))})
    elif translated and int(tail.group(1)):      # the original changed and its translation did not
        row.update({"pages_retranslated": 0, "pages_not_retranslated": int(tail.group(1)), "retranslation_tail": out[-300:]})
    matrix = 0
    if not scan and not translated:   # a vision-read character matrix has wrong symbols the judge passes; the layer has them right
        fixed = re.search(r": (\d+) rows corrected", run(["scripts/repair_matrix_rows.py", "--key", key, "--pages",
                                                          ",".join(map(str, damaged)), "--apply"]))
        matrix = int(fixed.group(1)) if fixed else 0
    return {**row, "action": "pages repaired", "pages_written": int(tail.group(1)), "matrix_rows_corrected": matrix,
            "held_back": json.loads(tail.group(3)) if tail.group(3) else [], "repair_cost": float(tail.group(4)),
            "low_number_agreement": low if not scan else [], "cost": round(spent, 4)}


def record(key: str, row: dict) -> None:
    """The outcome on the paper's manifest entry (conversion.table_check), which
    `corpus report outstanding` reads: the log is not kept in the repository."""
    check = {"at": row.get("at", "")[:10], "action": row["action"]}
    for name in ("why", "held_back", "still_damaged", "damaged_table_pages", "dropped_pages"):
        if row.get(name) and (name in ("why", "held_back", "still_damaged") or row["action"] in ("held", "dry run")):
            check[name] = row[name]

    def write(m: dict) -> None:
        if key in m:
            m[key].setdefault("conversion", {})["table_check"] = check
    manifest.update(write)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys-file", required=True)
    ap.add_argument("--limit", type=int, default=40, help="papers to work on (skipped ones do not count)")
    ap.add_argument("--budget", type=float, required=True, help="stop before the next paper once this many USD are spent")
    ap.add_argument("--whole-max", type=int, default=150)
    ap.add_argument("--pages-only", default="", help="comma-separated keys never converted whole: their damaged "
                    "pages are repaired even on a scan layer, and a paper held earlier is taken up again")
    ap.add_argument("--redo", default="", help="comma-separated keys to take up again though the log has them "
                    "(a held paper approved for a whole conversion: raise --whole-max too)")
    ap.add_argument("--exclude", default="", help="comma-separated keys to leave alone")
    ap.add_argument("--translated", action="store_true", help="take translated papers too: repair pages of the "
                    "original and translate those pages again")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    keys = [nfc(line.split("#", 1)[0].strip()) for line in Path(args.keys_file).read_text(encoding="utf-8").splitlines()]
    keys = [k for k in keys if k]
    excluded = {nfc(k.strip()) for k in args.exclude.split(",") if k.strip()}
    args.pages_only_keys = {nfc(k.strip()) for k in args.pages_only.split(",") if k.strip()}
    again = {nfc(k.strip()) for k in args.redo.split(",") if k.strip()}
    LOG.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if LOG.is_file():
        done = {json.loads(line)["key"] for line in LOG.read_text(encoding="utf-8").splitlines()
                if line.strip() and json.loads(line).get("action") not in ("dry run",)}
    qc = load("intake_qc")
    rows, spent, worked = [], 0.0, 0
    for key in keys:
        if key in excluded or (key in done and key not in args.pages_only_keys and key not in again):
            continue
        if worked >= args.limit or spent >= args.budget:
            break
        entry = manifest.load(track=False).get(key)
        if not entry:
            continue
        try:
            row = one(key, entry, args, qc)
        except Exception as error:                                   # noqa: BLE001 - log the paper, go on
            row = {"key": key, "action": "FAILED", "why": str(error)[:300], "cost": 0}
        if row["action"] != "skipped":
            worked += 1
            spent += row.get("cost") or 0
            rows.append(row)
            print(f"{worked:>3} {key:<26} {row['action']:<18} tables {row.get('tables', 0):>3}  damaged pages "
                  f"{len(row.get('damaged_table_pages', [])):>3}  dropped {len(row.get('dropped_pages', [])):>2}  "
                  f"${row.get('cost') or 0:.2f}  (total ${spent:.2f})", flush=True)
        record(key, row)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    counts = collections.Counter(r["action"] for r in rows)
    print(f"\n{len(rows)} papers: " + ", ".join(f"{n} {a}" for a, n in counts.most_common()) + f"; spent ${spent:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
