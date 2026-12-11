#!/usr/bin/env python3
# corpus-command: convert sheet | spreadsheet supplement (.xls/.xlsx) -> markdown, chart sheets also as page images
"""
Convert a spreadsheet supplement to markdown (`corpus convert sheet --stem S`).

The file is supplementary/{parent}-{name}.xls or .xlsx and stays where it is;
the markdown goes to markdown/supplementary/{parent}-{name}.md and the record
onto manifest[parent]["supplementary"][name] (tool "sheet-tables").

One section per sheet, opened by a page marker: sheet N is page N. The table's
header row is the column letters and its first column the row number, so a
cell can be cited. Cells hold what Excel displays (a formula's cached value,
a number in its cell format). A merged range is shown in its top-left cell as
`{merged A1:B4}`; hidden sheets, rows and columns are included and named;
cell comments are listed after the table. The record's "sheets" gives each
sheet's size, and "large_sheets" the pages of sheets over 200,000 characters.

A chart sheet (coloured and merged blocks against an axis; `corpus.sheets.is_chart`,
or named with --chart) is also drawn as page-sized tiles into
supplementary/{stem}-chart.pdf, a supplement of its own ({stem}-chart) whose
markdown lists, per page, the cell range and the labelled blocks on it, so
`corpus page image` and `corpus extract run --pages` work on it. The sheet's
page is recorded in the workbook record's "charts_not_transcribed", which
`corpus report outstanding` lists. Each tile repeats the frozen header rows
and axis columns; give --header-rows / --axis-cols when the sheet freezes none.

Needs xlrd (.xls) or openpyxl (.xlsx): pip install 'open-paleo-corpus[sheet]'.
Dry run unless --apply: prints the sheets and what would be written.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from corpus import manifest, sheets
from corpus.config import SUPP_MD_DIR, SUPP_PDF_DIR
from corpus.io import atomic_write_text
from corpus.supplementary import resolve_parent, supp_record


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stem", required=True, help="{parent}-{name}, the file's name without its extension")
    ap.add_argument("--chart", action="append", default=[], metavar="SHEET",
                    help="treat this sheet (name or number) as a chart; repeatable")
    ap.add_argument("--no-chart", action="store_true", help="render no sheet as a chart")
    ap.add_argument("--header-rows", type=int, help="rows repeated on every chart page (default: the frozen rows)")
    ap.add_argument("--axis-cols", type=int, help="columns repeated on every chart page (default: the frozen columns)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    source = next((SUPP_PDF_DIR / f"{args.stem}{ext}" for ext in (".xlsx", ".xls")
                   if (SUPP_PDF_DIR / f"{args.stem}{ext}").is_file()), None)
    if source is None:
        print(f"no supplementary/{args.stem}.xls or .xlsx", file=sys.stderr)
        return 1
    parent = resolve_parent(args.stem, manifest.load().keys())
    if parent is None:
        print(f"{args.stem}: no manifest key is a prefix of this name", file=sys.stderr)
        return 1
    book = sheets.load(source)
    text, records = sheets.workbook_markdown(book)
    for record, sheet in zip(records, book):
        named = str(record["page"]) in args.chart or sheet.name in args.chart
        record["chart"] = False if args.no_chart else (record["chart"] or named)
    charts = [r["page"] for r in records if r["chart"]]
    large = [r["page"] for r in records if r["characters"] > sheets.LARGE_SHEET_CHARS]
    for r in records:
        print(f"  sheet {r['page']}: {r['name']!r}  {r['rows']} rows x {r['columns']} columns, {r['cells']} values, "
              f"{r['comments']} comments, {r['merged_ranges']} merged, {r['characters']:,} characters"
              + ("  HIDDEN" if r["hidden"] else "") + ("  CHART" if r["chart"] else "")
              + ("  LARGE" if r["page"] in large else ""))

    chart_stem, chart_md, tiles_by_sheet = f"{args.stem}-chart", [], []
    for page in charts:
        sheet = book[page - 1]
        tiles = sheets.chart_tiles(sheet, args.header_rows, args.axis_cols)
        tiles_by_sheet.append((sheet, tiles))
        print(f"  chart sheet {page}: {len(tiles)} page images "
              f"(header rows {len(tiles[0]['header_rows'])}, axis columns {len(tiles[0]['axis_cols'])})")
    if not args.apply:
        print("dry run; --apply writes the markdown" + (", the chart PDF" if charts else "") + " and the manifest record")
        return 0

    md_path = SUPP_MD_DIR / f"{args.stem}.md"
    SUPP_MD_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_text(md_path, text)
    chart_pages = 0
    if charts:
        import img2pdf
        total = sum(len(t) for _, t in tiles_by_sheet)
        with tempfile.TemporaryDirectory() as folder:
            files = []
            for sheet, tiles in tiles_by_sheet:
                for tile in tiles:
                    chart_pages += 1
                    image = sheets.render_tile(sheet, tile)
                    path = Path(folder) / f"{chart_pages:04d}.png"
                    image.save(path, dpi=(150, 150), optimize=True)
                    files.append(str(path))
                    chart_md.append(sheets.tile_markdown(sheet, tile, chart_pages, total))
            (SUPP_PDF_DIR / f"{chart_stem}.pdf").write_bytes(img2pdf.convert(files))
        atomic_write_text(SUPP_MD_DIR / f"{chart_stem}.md", "\n---\n\n".join(chart_md))

    notes = ("Workbook to markdown, one section and page marker per sheet (sheet N = page N); displayed values in "
             "their cell formats; a merged range is shown in its top-left cell as {merged A1:B4}; hidden sheets, rows "
             "and columns included and named; cell comments listed after each table. Not carried: fill colours, "
             "borders, fonts, column widths, images and embedded charts.")
    if charts:
        notes += (f" Sheet {', '.join(map(str, charts))} is a chart of coloured and merged blocks: drawn as "
                  f"{chart_pages} page images in {chart_stem}.")

    def mutate(m: dict) -> None:
        record = supp_record(m, *parent)
        record.update({"pdf_path": str(source.relative_to(SUPP_PDF_DIR.parent)),
                       "markdown_path": str(md_path.relative_to(SUPP_MD_DIR.parent.parent)),
                       "tool": "sheet-tables", "page_count": len(book), "converted_at": manifest.now(),
                       "notes": notes, "sheets": records})
        for name, value in (("large_sheets", large), ("charts_not_transcribed", charts)):
            if value:
                record[name] = value
            else:
                record.pop(name, None)
        if charts:
            chart = supp_record(m, parent[0], f"{parent[1]}-chart")
            chart.update({"pdf_path": f"supplementary/{chart_stem}.pdf",
                          "markdown_path": f"markdown/supplementary/{chart_stem}.md",
                          "tool": "sheet-chart", "page_count": chart_pages, "converted_at": manifest.now(),
                          "rendered_from": str(source.relative_to(SUPP_PDF_DIR.parent)),
                          "notes": (f"Page images of the chart sheet(s) of {source.name}, drawn from the workbook's "
                                    "cell fills, merged ranges, borders and text (not Excel's own rendering): "
                                    "row numbers and column letters in the margins; the rows and columns before "
                                    "the red lines repeat on every page. The markdown lists each page's cell range "
                                    "and labelled blocks with their fill colours.")})

    manifest.update(mutate)
    print(f"wrote {md_path}" + (f", supplementary/{chart_stem}.pdf ({chart_pages} pages)" if charts else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
