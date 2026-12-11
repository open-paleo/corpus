#!/usr/bin/env python3
# corpus-command: qc tables | signs that a markdown table is not the table on the page
"""
Scan converted markdown for tables that look wrongly converted
(`corpus qc tables --all`, `--key K`, `--keys-file F`). Report only; reads no
PDF and calls no model.

Signs (corpus.tables): swallowed text (running text or reference entries
boxed into cells), stacked rows (several printed rows in one markdown row),
uneven rows, cut words, padding. Each table is also given a kind by its
words: measured section, locality or specimen, age or correlation,
measurements, character matrix, other.

The signs nominate; they do not prove. Look at the page (`corpus page image
--key K --page N`) before repairing. A page whose table is damaged is
repaired by a vision read of that page spliced over marker's text.

--json FILE   every flagged table: key, page, kind, signs, tool, first cells
--top N       papers listed in the summary (default 40)

--judge       then ask a model, for each table with a serious sign, whether
              the table matches the image of its page (corpus.table_judge;
              spends the API balance, about $0.001 a table on the default
              model, verdicts cached by the table's text; the outcome is
              written to each paper's conversion.table_check). Prints each table
              judged "damaged" with the model's one-line reason.
--judge-all   judge every table of the given papers, flagged or not (for
              intake: the signs miss some damaged tables)
--judge-model haiku (default; thinking on) or sonnet (about $0.012 a table)

A translated paper is scanned in its original (`K.original.md`), which is
what was converted from the page.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

from corpus import manifest, tables
from corpus.config import MD_DIR, SUPP_MD_DIR
from corpus.supplementary import resolve_parent
from corpus.keys import nfc

SERIOUS = ("swallowed text", "stacked rows")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--key", action="append", default=[])
    ap.add_argument("--keys-file")
    ap.add_argument("--json")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--judge-all", action="store_true")
    ap.add_argument("--judge-model", choices=("haiku", "sonnet"), default="haiku")
    args = ap.parse_args()
    keys = [nfc(k) for k in args.key]
    if args.keys_file:
        keys += [nfc(line.split("#", 1)[0].strip()) for line in Path(args.keys_file).read_text(encoding="utf-8").splitlines()
                 if line.split("#", 1)[0].strip()]
    if args.all:
        keys = sorted(nfc(p.name[:-3]) for p in MD_DIR.glob("*.md") if not p.name.endswith(".original.md"))
        if SUPP_MD_DIR.is_dir():
            keys += sorted(nfc(p.name[:-3]) for p in SUPP_MD_DIR.glob("*.md"))
    if not keys:
        ap.error("give --all, --key or --keys-file")
    entries = manifest.load(track=False)
    flagged, totals = [], collections.Counter()
    to_judge: list[dict] = []
    by_kind: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    missing: list[str] = []
    examined: list[str] = []
    for key in keys:
        path = MD_DIR / f"{key}.original.md"
        if not path.is_file():
            path = MD_DIR / f"{key}.md"
        tool = ((entries.get(key) or {}).get("conversion") or {}).get("tool")
        if not path.is_file():
            # a supplement, addressed as {parent}-{name}
            path = SUPP_MD_DIR / f"{key}.md"
            parent = resolve_parent(key, entries.keys())
            if parent:
                tool = ((entries[parent[0]].get("supplementary") or {}).get(parent[1]) or {}).get("tool")
        if not path.is_file():
            missing.append(key + ("" if key in entries else " (not a key or supplement)"))
            continue
        examined.append(key)
        text = path.read_text(encoding="utf-8", errors="replace")
        found = tables.find(text)
        totals["papers with tables"] += bool(found)
        for table in found:
            totals["tables"] += 1
            what = tables.kind(table)
            by_kind[what]["tables"] += 1
            marks = tables.signs(table)
            if (args.judge_all or (args.judge and any(name in marks for name in SERIOUS))) and table["page"]:
                to_judge.append({"key": key, "page": table["page"], "kind": what, "signs": marks, "tool": tool,
                                 "table": text[table["start"]:table["end"]]})
            if not marks:
                continue
            totals["flagged tables"] += 1
            for name in marks:
                totals[name] += 1
                by_kind[what][name] += 1
            if any(name in marks for name in SERIOUS):
                by_kind[what]["serious"] += 1
            flagged.append({"key": key, "page": table["page"], "kind": what, "signs": marks, "tool": tool,
                            "rows": len(table["rows"]), "characters": table["end"] - table["start"],
                            "opens": " | ".join(table["rows"][0])[:120],
                            "table_check": ((entries.get(key) or {}).get("conversion") or {}).get("table_check")})
    if missing:
        print(f"no markdown for {len(missing)} of the keys given: " + ", ".join(missing[:40])
              + (" ..." if len(missing) > 40 else ""), file=sys.stderr)
    print(f"{len(keys) - len(missing)} papers; " + "; ".join(f"{count} {name}" for name, count in totals.most_common()))
    print("\nby kind of table (tables, flagged with a serious sign, each sign):")
    for what, counts in sorted(by_kind.items(), key=lambda item: -item[1]["serious"]):
        rest = ", ".join(f"{n} {name}" for name, n in counts.most_common() if name not in ("tables", "serious"))
        print(f"  {what:<22} {counts['tables']:>6} tables, {counts['serious']:>5} serious   {rest}")
    pages: dict[str, set] = collections.defaultdict(set)
    serious: collections.Counter = collections.Counter()
    for row in flagged:
        if any(name in row["signs"] for name in SERIOUS):
            pages[row["key"]].add(row["page"])
            serious[row["key"]] += 1
    print(f"\npages holding a table with a serious sign: {sum(len(p) for p in pages.values())} in {len(pages)} papers")
    print(f"\nworst {args.top} papers (tables with a serious sign, pages):")
    for key, count in serious.most_common(args.top):
        # the row's own tool: a supplement has no manifest entry of its own
        tool = next((row.get("tool") for row in flagged if row["key"] == key), None)
        # what a judge has already said of this paper's tables: the signs are printed whether or not it passed them
        check = ((entries.get(key) or {}).get("conversion") or {}).get("table_check") or {}
        said = f"   judged: {check['action']} ({check.get('at', '')})" if check.get("action") else "   not judged"
        print(f"  {key:<28} {count:>4} tables on {len(pages[key]):>3} pages   {tool}{said}")
    verdicts = judged(to_judge, args.judge_model) if to_judge else []
    if args.judge_all:
        record_checks(examined, verdicts, args.judge_model)
    if args.json:
        Path(args.json).write_text(json.dumps({"flagged": flagged, "verdicts": verdicts} if verdicts else flagged,
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if any(v["verdict"] in ("damaged", "error", "unclear") for v in verdicts) else 0


def record_checks(keys: list[str], verdicts: list[dict], which: str) -> None:
    """Every table of these papers has been judged: write the outcome to
    conversion.table_check (a supplement's to its record on the parent), which
    `corpus report outstanding` reads. "clean", or "damaged pages found" with
    the pages, until `corpus repair table-pages` repairs them."""
    from datetime import date
    bad: dict[str, set[int]] = collections.defaultdict(set)
    for v in verdicts:
        if v["verdict"] in ("damaged", "error", "unclear"):
            bad[v["key"]].add(v["page"])

    def write(m: dict) -> None:
        for key in keys:
            parent = None if key in m else resolve_parent(key, m.keys())
            if key not in m and not parent:
                continue
            record = (m[parent[0]].setdefault("supplementary", {}).setdefault(parent[1], {}) if parent
                      else m[key].setdefault("conversion", {}))
            check = {"at": date.today().isoformat(), "action": "damaged pages found" if bad[key] else "clean",
                     "by": f"qc tables --judge-all ({which})"}
            if bad[key]:
                check["damaged_table_pages"] = sorted(bad[key])
            earlier = (record.get("table_check") or {}).get("action")
            if bad[key] or earlier in (None, "clean", "damaged pages found"):
                record["table_check"] = check           # a clean result leaves "pages repaired", "held", ... as recorded
    manifest.update(write)


def judged(items: list[dict], which: str) -> list[dict]:
    from corpus import models, table_judge
    model, think = (models.HAIKU, True) if which == "haiku" else (models.SONNET, False)
    out = table_judge.judge_all(items, model, think=think,
                                progress=lambda done, of: print(f"  judged {done} of {of}", file=sys.stderr, flush=True))
    counts = collections.Counter(v["verdict"] for v in out)
    print(f"\njudge ({model}): {len(out)} tables; " + ", ".join(f"{n} {name}" for name, n in counts.most_common())
          + f"; spent ${table_judge.spent(out):.3f}")
    pages = {(v["key"], v["page"]) for v in out if v["verdict"] == "damaged"}
    print(f"pages with a table judged damaged: {len(pages)}")
    for v in sorted(out, key=lambda v: (v["key"], v["page"])):
        if v["verdict"] != "matches":
            print(f"  {v['verdict']:<8} {v['key']} p. {v['page']} ({v['kind']}): {v['reason'][:260]}")
    return out


if __name__ == "__main__":
    sys.exit(main())
