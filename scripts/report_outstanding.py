#!/usr/bin/env python3
# corpus-command: report outstanding | conversion work still owed: unchecked tables, unresolved pages, held and scan-layer papers
"""
What is still owed on the conversions, from the manifest
(`corpus report outstanding [--keys-file F] [--list]`). Nothing is spent.

  charts not transcribed   conversion.charts_not_transcribed: pages whose chart,
                           drawn table or range bars are stored as a short
                           description; read the page image when needed
                           (`corpus extract run --pages`)
  unresolved table pages   conversion.table_pages_unresolved: a table known to be
                           wrong that a page re-read did not fix
  damaged table pages,     conversion.table_check "damaged pages found": `corpus qc tables
  not repaired             --judge-all` faulted a table and `repair table-pages` has not run
  held                     the clean-up wanted a whole vision conversion and the
                           paper is over the size limit: a person decides
  blocked                  a conversion a model safeguard or other limit refused
  translated               has tables but was skipped: a repair changes the source,
                           so the repaired pages need translating again
  scan layer               marker conversions whose text layer is a scan's OCR
                           (conversion.text_layer), by garbled-text score: 1.0 or
                           more reads as clearly garbled, convert whole
  not yet checked          marker conversions with no conversion.table_check

--keys-file F   only these keys, in the file's order (e.g. the most-cited list)
--list          print every key of each group, not the first 15
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from corpus import manifest
from corpus.config import MD_DIR, SUPP_MD_DIR
from corpus.supplementary import resolve_parent
from corpus.keys import nfc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys-file")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    entries = manifest.load(track=False)
    keys = list(entries)
    if args.keys_file:
        wanted = [nfc(line.split("#", 1)[0].strip()) for line in Path(args.keys_file).read_text(encoding="utf-8").splitlines()]
        keys = [k for k in wanted if k in entries]
        supplements = [k for k in wanted if k and k not in entries and (SUPP_MD_DIR / f"{k}.md").is_file()]
        unknown = [k for k in wanted if k and k not in entries and k not in supplements]
        if unknown:
            print(f"not a key or supplement: {', '.join(unknown)}\n", file=sys.stderr)
    else:
        supplements = sorted(nfc(p.name[:-3]) for p in SUPP_MD_DIR.glob("*.md")) if SUPP_MD_DIR.is_dir() else []
    groups: dict[str, list[str]] = {name: [] for name in (
        "unresolved table pages", "damaged table pages, not repaired", "charts not transcribed", "held", "repair put off", "blocked", "translated", "scan layer, clearly garbled",
        "scan layer, lower score", "not yet checked")}
    for key in keys:
        conv = entries[key].get("conversion") or {}
        if not conv.get("tool"):
            continue
        check = conv.get("table_check") or {}
        pages = conv.get("page_count") or "?"
        if conv.get("table_pages_unresolved"):
            groups["unresolved table pages"].append(f"{key}  pp. {', '.join(map(str, conv['table_pages_unresolved']))}")
        if check.get("action") == "damaged pages found":
            groups["damaged table pages, not repaired"].append(f"{key}  pp. {', '.join(map(str, check.get('damaged_table_pages') or []))}")
        if check.get("action") == "held":
            groups["held"].append(f"{key}  {pages} pages; damaged table pages {check.get('damaged_table_pages') or []}, "
                                  f"dropped {check.get('dropped_pages') or []}")
        if conv.get("charts_not_transcribed"):
            groups["charts not transcribed"].append(f"{key}  pp. {', '.join(map(str, conv['charts_not_transcribed']))}")
        if conv.get("repair_deferred"):
            groups["repair put off"].append(f"{key}  {pages} pages; {conv['repair_deferred'].get('what', '')}")
        if check.get("action") == "blocked":
            groups["blocked"].append(f"{key}  {check.get('why', '')}")
        if check.get("action") == "skipped" and check.get("why") == "translated":
            groups["translated"].append(key)
        layer = conv.get("text_layer") or {}
        if conv.get("tool") == "marker" and layer.get("kind") == "scan-ocr":
            score = layer.get("garble")
            name = "scan layer, clearly garbled" if (score or 0) >= 1.0 else "scan layer, lower score"
            groups[name].append(f"{key}  {pages} pages; score {score if score is not None else 'not scored'}")
        if conv.get("tool") == "marker" and not check and (MD_DIR / f"{key}.md").is_file():
            groups["not yet checked"].append(key)
    # A supplement is {parent}-{name}; its record is on the parent's entry.
    for stem in supplements:
        parent = resolve_parent(stem, entries.keys())
        record = ((entries[parent[0]].get("supplementary") or {}).get(parent[1]) or {}) if parent else {}
        if record.get("table_pages_unresolved"):
            groups["unresolved table pages"].append(f"{stem}  pp. {', '.join(map(str, record['table_pages_unresolved']))}")
        if (record.get("table_check") or {}).get("action") == "damaged pages found":
            groups["damaged table pages, not repaired"].append(
                f"{stem}  pp. {', '.join(map(str, record['table_check'].get('damaged_table_pages') or []))}")
        if record.get("charts_not_transcribed"):
            groups["charts not transcribed"].append(
                f"{stem}  sheet {', '.join(map(str, record['charts_not_transcribed']))} (page images: {stem}-chart)")
        if record.get("tool") == "marker" and not record.get("table_check"):
            groups["not yet checked"].append(f"{stem}  (supplement)")
    for name, rows in groups.items():
        print(f"{name}: {len(rows)}")
        for row in rows if args.list else rows[:15]:
            print(f"  {row}")
        if not args.list and len(rows) > 15:
            print(f"  ... {len(rows) - 15} more (--list)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
