---
name: intake
description: Discover new/updated PDFs in pdfs/, classify by era + scope, run marker/vision/translation/QC, index, and commit
---

> **This checkout's own steps:** if `.claude/skills/intake/archive.md` exists, read it
> first. It is a private repository's layer on this skill (extra steps, local
> conventions) and is never part of the public repository; where it and this
> file differ, it wins for this checkout.

End-to-end intake for new or replaced PDFs sitting in `pdfs/`: the batch workflow in CLAUDE.md, plus the era classification, scope limiting and stub triage described in `docs/notes/conversion.md`.

## 1. Discover what changed

Run the discovery script. It does NFC-normalized `disk - acquired` plus the `git status pdfs/` cross-check (replacements + already-acquired-uncommitted) in one pass, and prints a Path A / B / C / D / V classification hint per pending key with year + page-count metadata pulled from the manifest:

```bash
./.runtime/venv/bin/python scripts/intake_discover.py          # --json for machine-readable output
```

Output columns: `key | state (new/untracked/modified/tracked) | in_m | in_bib | year | pp | KB | path-hint | note`. The `state` column maps to:

- **new** — disk-but-not-acquired, fresh intake.
- **untracked** — PDF on disk but not in git tracking AND already-acquired in manifest. This is the already-acquired-uncommitted case (often a failed-fetch sentinel such as `unpaywall_no_oa` + a real PDF dropped later). The script flags it with `prior source=...`. Treat as a new acquisition with `previous_source` preserved (the acquire script does this automatically).
- **modified** — PDF tracked in git but content changed. Replacement re-convert (Path D). Surface to user.
- **unconverted** — PDF on disk, acquisition already recorded (typically by a fetcher: `corpus fetch unpaywall` / `pmc` / `oa-direct`), but no markdown and not marked citation-only. Convert it by the normal path for its year; **skip §3** for it, since `intake_acquire.py` would overwrite the fetcher's `source` with `manual`. In a public checkout, where `pdfs/` is gitignored, this is the only way fetched papers reach intake. Papers from `corpus bhl fetch` arrive this way already flagged `vision_ocr_needed` (Path B, §7): check a volume match's page range and any end-of-volume plates against the citation before OCR.

The `path-hint` column suggests:
- `B` for pre-1900 papers (vision OCR direct).
- `A` for ≥1900 papers (marker first).
- `C` if the PDF is much larger than the cited page range (whole-volume scope-limit candidate; ask user).
- `D` is set automatically when `state=modified`.
- `V` when the text layer carries manuscript line numbers (vision OCR, never marker).
- `?` when no year metadata is available (inspect manifest).

### Split-key collisions — STOP and rename before proceeding

The script also detects **bare-key-next-to-split-key collisions** and prints a
`⚠  SPLIT-KEY COLLISION` block (and a `⚠SPLIT` marker on the row). This catches
the case the OS file-exists prompt misses: dropping `foo2015` when `foo2015a`
and `foo2015b` already exist. An exact-name clash is caught at copy time by the
filesystem, but a bare-vs-split clash is not — it slips through to intake and
forces a rename/move later.

If any collision is reported, **STOP before acquiring/converting** and surface
it to the user with the script's suggested rename (the next free letter, e.g.
`foo2015c`). Once the user confirms the correct key, rename the PDF in `pdfs/`
and re-run `intake_discover.py` to confirm the warning clears, then continue.
Don't acquire a bare key that the script flagged without resolving it first.

### Replacements named by the user

Plus any keys the user explicitly named for re-conversion (e.g. "X.pdf has been updated"). These have `acquired` already but need re-running as Path D.

### Orphans — process inline; flag at the end

Orphans (PDFs whose key isn't in the manifest at all, shown as `in_m=ORPH`) are **not skipped**. The corpus may include reference-only papers that aren't in the upstream `open-paleo/data` bib, and PDFs are routinely dropped *ahead* of bib propagation (the open-paleo workflow pulls genus information from corpus papers before committing the bib entry). Process them through the normal classification + conversion path. A PDF dropped under a publisher's filename needs a key first: an orphan takes `{surname}{year}z` (then `y`, `x`), never the next free bib letter, which the bib may later give to another paper (`docs/notes/intake-manifest-keys.md`, "Orphan keys"). The acquire script (§3) creates a stub manifest entry with `in_bib=False` and otherwise-blank citation metadata; `manifest_refresh.py` will overlay bib metadata and flip `in_bib=True` when the bib catches up. Until then the stub has no title, author or year, so give each one its citation at §3 (`--acquired-for`).

Flag the not-in-bib set in your final summary so the user knows which keys still need bib follow-up. If you suspect the bib already has new entries that should overlay before processing (e.g., the user mentions a recent push), run `/refresh-bib` first — but in the absence of that signal, just process.

### Naming a dropped PDF: the key may already be taken

`intake_discover.py` reads the DOI printed on page 1 (page 2 after a cover
sheet) of every pending PDF and prints `⚠DOI` and a `⚠  DOI OF ANOTHER
MANIFEST KEY` block when it is the DOI of a different manifest key. For a
publisher-named file this usually means the paper is in the bib already
(rename it to that key, not a `z` key) or already held (a corrected or
re-downloaded copy); for an in-bib key it means a misfiled paper (stop and
ask). A paper with no DOI on its pages gets no warning, so the rename itself
is the second guard:

- Rename in a command of its own (`mv -n`), then confirm `pdfs/{key}.pdf` is
  the new file before running anything else. Never put the rename and a
  conversion in the same batch of commands: a refused `mv -n` leaves the
  held PDF at `pdfs/{key}.pdf`, and a `--force` conversion queued behind it
  overwrites the held markdown with no warning.
- If `pdfs/{key}.pdf` exists, the drop is a replacement candidate, not a new
  paper. Compare its per-page text with the held copy, report the
  differences (a corrected online version can change specimen numbers),
  and continue as Path D only once the replacement is decided.

### Failed-fetch sentinels on keys already processed

A key whose `acquisition.source` is a failed-fetch sentinel (`unpaywall_no_oa`, `oa_direct_landing_failed`, ...; the full list is `corpus.manifest.FAILED_SUFFIXES`) but whose PDF and markdown are already committed to git needs no re-intake: only the source field is stale. The discover script's `git status` cross-check excludes these, since they are tracked and committed.

### Supplementary data — a separate `=== N supplementary pending ===` block

`intake_discover.py` also scans `supplementary/` and prints a second table of
supplementary files of every type (`supplementary/{parent}-{name}.pdf`, `.doc`,
`.xlsx`, `.txt`, ...) that have no converted markdown yet and no record marking
them as stored without it, with the command that converts each type. These are **not** bib keys and **not** manifest entries — they're
auxiliary data (character matrices, appendices, plate sets, data tables) from a
paper already in `pdfs/`. See §8b for how to process them. If a row shows
`⚠ NO PARENT KEY`, the `{parent}-` prefix doesn't match any manifest key — STOP
and fix the filename (the parent paper must exist first). A file dropped under
its publisher's name (`531_2014_1032_MOESM1_ESM.doc`, `2018117.pdf`) shows up
this way: identify its paper from its first page and rename it.

## 2. Classify each PDF

For each candidate, decide which conversion path it takes. Get the year from the manifest entry's `citation.year` or `year`, and page count via `pypdfium2`. Check whether the cited `pages` field is much smaller than the PDF page count (whole-volume case).

### Path A — Marker first (modern, text-layer expected)

Default for `≥1900` papers. Marker handles them in 30-100s/PDF on Apple Silicon.

### Path B — Vision OCR direct (1800s and very early 1900s scans)

Pre-1900 PDFs are nearly always image-only scans of letterpress prints; marker's `--disable_ocr` mode produces markdown with page markers and no text and even with OCR it misreads old typography. Skip marker entirely; set `conversion.vision_ocr_needed=True` upfront with `vision_ocr_reason="1800s scan; skip marker"`.

- `<1900` → always Path B.
- `1900–1919` → decide by text-layer quality, not year: BAMNH, RSC Transactions, Comptes Rendus and JSTOR-scanned plate monographs usually need Path B; USGS and Smithsonian products often have clean text layers and take Path A. Probe interior pages, not page 1 (see `docs/notes/conversion.md`, "1900-1919 papers").

### Path C — Vision OCR scope-limited (whole-volume PDF, article ≪ PDF)

The PDF is a whole-volume scan but the cited article is a few pages: a 7-page scan holding a 1-page article, or a 104-page supplement holding a 2-page appendix. OCR only the article's pages (§5), not the whole file.

**Always ask the user for the cited→PDF page mapping before running.** The frontmatter offset is rarely zero (cited pp. 39-40 can be PDF pp. 48-49). Don't assume.

### Path D — Replacement re-convert

User-listed PDFs that already have `acquisition` and prior markdown. Treat like Path A (or B if pre-1900) but with `--force` on marker. Update `acquisition` with `previous_source` preserved.

### Path V — Line-numbered manuscript → vision OCR, never marker

Accepted manuscripts, bioRxiv preprints, AGU/Elsevier review copies and
manuscript-style supplements print a line-number gutter. Marker keeps the
words but deletes whole lines (15 of 457 in one manuscript) and shifts table
cells against those numbers (a reference column slipping a row), and no QC
script notices. `intake_discover.py` detects the gutter from the text layer
and prints `V`; supplements show "line-numbered → vision OCR". Do not run
marker on these, not even "to see". Flag vision upfront and pass the gutter
in the prompt:

```bash
./.runtime/venv/bin/python scripts/intake_acquire.py KEY --vision-ocr "line-numbered manuscript"
./.runtime/venv/bin/python scripts/convert_vision.py --key KEY --extra-context \
  "Manuscript with a LINE-NUMBER column in the margin. Never transcribe the line numbers or treat them as a table column. Body text is prose; only genuine data tables are tables, one printed row per table row, every cell exactly as printed."
```

Then check tables row by row against the text layer (it is born-digital and
reliable here) and run `scripts/qc_textlayer.py --key KEY`.
For a supplement, see §8b (vision path).

## 3. Set acquisitions atomically

Use the acquire script. It creates stub-orphan manifest entries for keys not yet in the manifest (`in_bib=False`, blank citation), preserves `previous_source` for already-acquired keys (audit trail across replacements + failed-fetch sentinel takeovers), and atomically rewrites `manifest.json`. For Path B/C/V keys you can flag vision-OCR upfront in the same call — that will skip marker entirely.

```bash
# Path A (marker first; default):
./.runtime/venv/bin/python scripts/intake_acquire.py KEY1 KEY2 ...
./.runtime/venv/bin/python scripts/intake_acquire.py --keys-file /tmp/intake_keys.txt

# Path B (pre-1900 scan; skip marker):
./.runtime/venv/bin/python scripts/intake_acquire.py KEY \
    --vision-ocr "1800s scan; skip marker"

# Replacement / book-chapter scan with no text layer:
./.runtime/venv/bin/python scripts/intake_acquire.py KEY \
    --vision-ocr "book chapter scan; no text layer (per user)"
```

`--source` (default `manual`) and `--url` set `acquisition.source` and `acquisition.url` when the PDF came from somewhere worth recording.

**A key not in the bib needs `--acquired-for "CITATION"`** (one key per call), the full citation copied from the paper's first page: authors, year, title, journal, volume and pages. `corpus lookup` and `cite_match` read the stub's title, first author, year and pages from it. Without it they have only the markdown's first heading, and a series title then matches every part of the series: `kielan-jaworowska1975y` (Part I, 1975) was accepted at score 1.0 for Part III (1979) until its citation was recorded. A citation in `acquisition.notes` is not read. The script warns about stubs created without one.

```bash
./.runtime/venv/bin/python scripts/intake_acquire.py KEY --acquired-for \
    "Kielan-Jaworowska, Z. 1975. Evolution of the therian mammals in the Late Cretaceous of Asia. Part I. Deltatheridiidae. Palaeontologia Polonica 33: 103-131."
```

The script prints a "stub-orphans pending bib propagation" list at the end — those carry through to step 10 (list them in the commit message + final summary).

## 4. Run marker (Paths A and D)

Write Path-A/D keys into `/tmp/intake_keys.txt` and run marker:

```bash
cat > /tmp/intake_keys.txt <<EOF
key1
key2
...
EOF

./.runtime/venv/bin/python scripts/convert_marker.py \
  --workers 1 --force --keys-file /tmp/intake_keys.txt
```

Marker takes ~30-60s/PDF on Apple Silicon; budget accordingly. **`--workers 1` is mandatory** — workers≥2 hits an MPS contention bug. The script splits long PDFs, scales down oversized pages and stops a run that outgrows memory (conversion notes, "Marker memory"); `--low-memory` applies the small settings to a whole batch.

**Embedded raster-image extraction is not part of intake**: the figures are rarely needed and cost several MB per paper. If you need the figures from a specific paper, run `/extract-images {key}` (`corpus pdf images --key {key}`) on demand; it rips them into `pdf_images/{key}/`.

### Manifest edits while marker runs

Scripts write the manifest under a lock and apply only the fields they changed, so another script or an inline edit can run while marker works. Make inline edits with `corpus.manifest.update(...)`, never a plain `json` read and write, which bypasses the lock (see `docs/notes/intake-manifest-keys.md`, "Concurrent manifest writes").

## 5. Scope-limited vision OCR (Path C)

With the user's PDF page range, OCR only those pages:

```bash
./.runtime/venv/bin/python scripts/convert_vision.py --key KEY --pages "48-49"
```

`--pages` takes a 1-indexed spec (`'1-24'`, `'1-3, 7'`) and needs exactly one `--key`. The markdown holds only those pages, joined with `"\n\n---\n\n"`; the manifest gets `tool=claude-vision`, the page count of the scope, and `SCOPE-LIMITED to PDF pages ...` in `conversion.notes`. The PDF stays whole. Responses are cached per PDF page (`.runtime/cache/vision/{key}/page-NNNN.json`), so a later full run cache-hits these pages.

`--pages` overwrites `markdown/{key}.md` with the selected pages only. Never use it to add pages to an existing conversion: `--pages 85-89` on an 84-page conversion leaves 5 pages.

To cut the PDF itself down to the article instead, use `/extract-pages` before converting.

## 6. Post-marker QC

After marker (Path A/D) finishes:

```bash
./.runtime/venv/bin/python scripts/qc_scan.py
./.runtime/venv/bin/python scripts/qc_languages.py
./.runtime/venv/bin/python scripts/intake_qc.py --keys-file /tmp/intake_keys.txt
```

`intake_qc.py` does the bytes-per-page sanity check + T&F cover-stub detection in one call. It implements the triage rules from `docs/notes/conversion.md` ("Stub markdown: wrong PDF or image-only body?"):

- `0` KB or `<200 B/page` over `>10` pages → `image_only` flag (image-only scan; set `vision_ocr_needed=True`).
- `<1000 B/page` with T&F cover-stub markers in the first 6 KB ("This article was downloaded by", "Informa Ltd", "Mortimer Street", "PLEASE SCROLL DOWN FOR ARTICLE") → `tf_cover_stub` flag.
- `<1000 B/page` but no T&F markers → `likely_stub` flag (eyeball the body before declaring ok). A genuinely short early-1900s paper (4 pages at about 1,000 B/page) reads like real text.
- any unreadable character (`�`) outside links → `unreadable` flag: a symbol the page prints and the text layer could not name, often the asterisk that marks an autapomorphy. One is enough. Restore them before the paper is read:

  ```bash
  ./.runtime/venv/bin/corpus repair unreadable --key KEY     # groups the glyphs, draws one of each
  # look at .runtime/unreadable/KEY.png, fill in .runtime/unreadable/KEY.json
  ./.runtime/venv/bin/corpus repair unreadable --key KEY --readings .runtime/unreadable/KEY.json           # dry run
  ./.runtime/venv/bin/corpus repair unreadable --key KEY --readings .runtime/unreadable/KEY.json --apply
  ```
- a number that lost the sign beside it → `lost_symbols` flag: the PDF's text layer has a control code there (a minus, °, ′, ±, –) and the markdown nothing, so −27.6 reads 27.6 and 10⁻¹⁶ reads 1016. Run `corpus repair symbols --key KEY` (part of `repair all`, §9a), which places signs by the words around them, then `corpus repair number-signs --key KEY`, which places those in tables and reference lists by the numbers (read its dry run, then `--apply`), and `corpus intake qc KEY` again. If the flag stays and the numbers matter, read the paper by vision (`corpus convert vision --key KEY --force`) and compare its numbers with the text layer.
- a table on a page printed sideways that was not read upright → `sideways_tables` flag: such reads slip rows of numbers. Vision conversions turn the page by themselves, so this is mostly a marker conversion; read the pages upright, whatever the table check (§7b) says of them:
- in a marker conversion, a paragraph, caption or table the PDF prints and the markdown lacks → `dropped_text` flag, with the page and how each gap begins. Marker can leave out the text under a figure, and a page still looks whole. Look at the page; a neighbouring article on the first or last page, or a figure's lettering, is no loss. Otherwise read the page again: `corpus repair table-pages --key KEY --pages N` (pages without a table too). Run `corpus qc dropped-text --key KEY` again after any repair of table pages: a vision read can skip the top of a page.

  ```bash
  ./.runtime/venv/bin/corpus repair table-pages --key KEY --pages N,N            # dry run; prints "(turned upright)"
  ./.runtime/venv/bin/corpus repair table-pages --key KEY --pages N,N --apply
  ```
- a table caption with no table on its page or the pages beside it → `missing_tables` flag: marker kept the caption and dropped the table, which the table check (§7b) cannot see. Look at the page (a table kept as a plain list is flagged too, and is fine); if the table is gone, `corpus repair table-pages --key KEY --pages N`. The repair's table judge can hold back or pass a correlation chart wrongly, so check which rows each unit spans by eye.
- in a vision conversion, a page that opens with a heading while the page before stops mid-sentence → `skipped_top` flag: the read may have started at a title halfway down the page and left out everything above it. Look at each page named (`corpus page image --key KEY --page N`). Most are fine: a figure, a table or a chapter opening stands between the halves of the sentence. If text is missing, write it in from the image, in `KEY.md` (or `KEY.original.md`, then `corpus convert retranslate --key KEY --pages N --apply`) and in the page's file under `.runtime/cache/vision/KEY/`, so that a later run does not bring the loss back.
- in a marker conversion, a paragraph, caption or table the PDF prints and the markdown lacks → `dropped_text` flag, with the page and how each gap begins. Marker can leave out the text under a figure, and a page still looks whole. Look at the page; a neighbouring article on the first or last page, or a figure's lettering, is no loss. Otherwise read the page again: `corpus repair table-pages --key KEY --pages N` (pages without a table too). Run `corpus qc dropped-text --key KEY` again after any repair of table pages: a vision read can skip the top of a page.
- Otherwise → `ok`.

The script exits non-zero (1) if any flagged rows; useful for scripted gates. For `image_only` / `tf_cover_stub` keys, set `vision_ocr_needed=True` (re-run `intake_acquire.py --vision-ocr`, or `qc_scan.py --apply` for the keys it flags) and rerun via §7.

For language-audit hits **on a key whose journal you know is English-published** (e.g. langdetect says 60% German on a paper from a Chinese journal), assume marker CID-garbage and route to vision OCR — translating gibberish produces hallucinations. Real CJK content routes to translation instead.

## 7. Vision OCR (Paths B, V + QC-flagged)

Run `convert_vision.py` — it reads `vision_ocr_needed=True` flags and processes those keys:

```bash
./.runtime/venv/bin/python scripts/convert_vision.py
```

It transcribes in the paper's own language, whatever the flag's reason says
(translation is §8), and prints the prompt it uses before the first page.
`--translate` OCRs straight into English and keeps no original: don't use it
at intake. **For a batch with Chinese, Japanese or Korean papers, convert the
shortest one first and read a few lines of its markdown** (the right language,
the title and formation names as printed) before starting the rest.

Without `--key` it skips keys whose `conversion.tool` is already `claude-vision`, even when flagged. For a replacement re-OCR (a new PDF, or after `/extract-pages`) pass `--key {key} --force`: the cache key does not include page content, and `--force` re-OCRs the pages and replaces their cache entries. Check the "Vision-OCR candidates: N" count against the keys you expected.

**Then audit the vision output against the PDF's own text layer** whenever the
PDF has one (born-digital papers, Chinese/Japanese journals, line-numbered
manuscripts):

```bash
./.runtime/venv/bin/python scripts/qc_textlayer.py --key KEY --show
```

Vision OCR writes fluent text and fails silently in two ways this catches:
skipped passages (a dated sentence dropped mid-page; whole pages can come back
empty) and plausible wrong characters. In Chinese/Japanese text the
substitutions change meaning and survive translation unseen (肱 humerus → 胫
tibia or 胱 bladder, 锄 vomer → 颧 jugal, 砾 gravel → 碎). On a **born-digital
CJK** layer, correct the substitutions from the layer BEFORE translating
(`scripts/repair_cjk.py KEY`, review the numbered list, then
`--apply --skip N,...`; see `docs/notes/conversion.md`,
"A born-digital Chinese PDF's own text layer is a full control"); a layer
whose CJK agreement is UNUSABLE has a broken font map and is no control.
On Latin-script layers most "subs" are the layer's own broken accents
(vision is right) and most "drops" are text inside charts and maps; read the
drops, and treat an empty or near-empty page as a real loss.

If output says `CHECK which way up p. N was read`, the page was printed sideways and nothing on it said which way to turn it. Look at it with `corpus page image --key {key} --page N`, which shows it as the model saw it: a table read upside down comes back tidy, with wrong numbers (`docs/notes/conversion.md`, "A table printed sideways").

If output reports `partial=N` for any key, individual pages were content-filter blocked: they appear in the markdown as `[VISION OCR FAILED FOR PAGE N: ...]` lines. Recover each page with `corpus convert recover` (`scripts/convert_recover.py`; see `docs/notes/conversion.md`, "Content-filter blocks"):

```bash
./.runtime/venv/bin/corpus convert recover --key {key} --page N [--page M ...]          # candidate + measurements
./.runtime/venv/bin/corpus convert recover --key {key} --page N [--page M ...] --apply  # write it (no new API calls)
```

It tries the intact page first, then cuts it only where there is no text (at a two-column page's gutter, and at blank rows), so no pieces overlap and nothing is stitched or duplicated. The first run saves a candidate and prints measurements only: word counts against the PDF's text layer, the longest repeated passage, and the headings in order. **Never print the recovered page text into the conversation**: the content filter applies to your own output too, and echoing a blocked page re-trips it. Read the measurements; a word count well off the text layer, a long repeat or headings out of order mean a bad cut. For a single-column page pass `--columns 1`; for a two-column page whose gutter is not detected, `--columns 2`; `--fresh` discards a saved candidate and OCRs again. `--apply` writes the page into the markdown and a cache entry, so a later `convert vision` run reuses it instead of re-blocking. Known limit: ink that crosses the gutter partway down a page (a figure edge, a stray mark) can still start a full-width band and swap a few lines between the columns; the headings check catches a large swap, not a small one.

## 7b. Verify every table (all conversion paths)

Marker converts tables wrongly often enough that every table of a new paper
is checked against its page before the paper is indexed: on old scans most
tables fail, on born-digital papers about a quarter, and a few vision tables
do too. Nothing structural gives the damage away (a shifted row of dates is a
well-formed table), so a model compares each table with the page image.
Run this after all conversion (§4/§5/§7) and **before** translation (§8),
since a repair changes the source text:

```bash
# every table of every paper in the batch, whatever it holds; ~$0.012 a table
./.runtime/venv/bin/corpus qc tables --keys-file /tmp/intake_keys.txt --judge-all --judge-model sonnet
# per paper with a table judged damaged: read the pages again and re-judge
./.runtime/venv/bin/corpus repair table-pages --key KEY --judged            # dry run: reads, reports
./.runtime/venv/bin/corpus repair table-pages --key KEY --judged --apply
```

- `intake_qc.py` (§6) also flags `dropped_pages`: PDF pages with text that
  marker left empty, often a whole-page table. Add those pages to the repair
  (`--pages 12,40`), or convert the paper whole.
- **Convert the whole paper by vision instead** (set `vision_ocr_needed`, §7,
  with the table instructions as `--extra-context`; they are `CONTEXT` in
  `scripts/repair_tables_batch.py`) when the text layer is a scan's OCR, when
  pages were dropped in number, or when more than about a third of the pages
  have a damaged table. It costs about $0.02 a page against $0.05-0.08 for a
  repaired table page, and it also cures misread letters in names, which the
  table check cannot see. Judge the tables again afterwards.
- `repair table-pages` writes only pages whose new tables pass the judge. It
  prints `numbers in the text layer N/M` per page: on a born-digital paper a
  low share means the vision read changed numbers, so look at the page.
- **A page that still fails** is held back and listed. Look at the page image
  (`corpus page image --key K --page N`) and the judge's reason: the judge
  sees one table and its page, so a line printed just above a table, or a
  table continued from the previous page, can read as "missing". If the read
  is right, `--apply --accept N "what the page image shows"`, one page at a
  time and never in a loop; it takes only a page an earlier run held back. If
  one cell is wrong, correct it in the cached read
  (`.runtime/cache/vision/KEY/table-pages/`) and do the dry run again. A page
  held back because text or a table would be lost cannot be accepted: move the
  text it names, or edit the markdown by hand. If it cannot be made right, leave it: the manifest keeps the page in
  `conversion.table_pages_unresolved`, `corpus extract run` (which refuses a
  paper whose damaged pages nobody has tried to repair) names those pages
  in every result for the paper, and you list them, with the judge's reason,
  in the commit message and the final summary.
- A translated paper is judged in its original; repair before translating.
- Cost: nothing for a paper without tables; typically $0.10-0.30 and one to
  three minutes for a paper with tables; a table-heavy scan a few dollars.

## 8. Translate non-English bodies

For language-audit hits that are real non-English content (not CID garbage):

```bash
./.runtime/venv/bin/python scripts/convert_translate.py --key {key}
```

Backs up to `markdown/{key}.original.md` and refuses if result is `<50%` original size. Both the translated and `.original.md` files get committed. For a bilingual paper whose English abstract makes language detection return English and skip the file, force the source language with `--src-lang` (e.g. `zh-cn`, `de`), one key per run.

**Then audit every translation of the batch, before indexing** (free, no API
calls; `partial=0` from the translator does not mean the text is clean):

```bash
./.runtime/venv/bin/corpus qc translations --key KEY1 --key KEY2
```

Read each flagged page against the same page of `{key}.original.md`:

- `note(p. N)`: the model's working notes are in the text ("→ need to
  translate", "Translation:"). `artifact`, `repeat` and `source-para` are the
  other marks of a false start. Delete the note and the discarded attempt, or
  translate the page again:
  `corpus convert retranslate --key KEY --pages N --fresh --apply`.
- `short-chunk`, `truncated`: a passage may be missing. Compare, then
  retranslate the page.
- `source-script`, `long-page`: often harmless (a reference list or masthead
  kept in its own script, page markers out of step). Look before acting.

A flag you have read and judged harmless can stay; say so in the summary. The
audit does not check meaning: also compare formation and stage names, numbers
and specimen numbers page by page with the original (`docs/notes/conversion.md`,
"Formation names in Russian translations").

## 8b. Supplementary data (`supplementary/` → `markdown/supplementary/`)

Supplementary files are auxiliary data from a paper already in `pdfs/` —
character matrices, appendices, plate sets, data tables. They live in
`supplementary/{parent}-{name}.pdf`, where `{parent}` is an existing citation
key and `{name}` is a short descriptive label. A hyphenated `{name}` (e.g.
`appendix-3`) is fine — the parent is resolved by **longest-prefix match**
against real manifest keys, so hyphenated parent keys and hyphenated names
both resolve unambiguously.

They are **not** manifest keys. Conversion records onto the PARENT entry:
`manifest[parent]["supplementary"][name] = {pdf_path, markdown_path, tool,
page_count, converted_at, notes}`. This keeps the manifest bib-keyed — no
orphan-list churn at `/refresh-bib`.

**Flow:**

1. **Discover** — `intake_discover.py` lists them under `=== N supplementary
   pending ===` with the parent auto-resolved. Confirm no `⚠ NO PARENT KEY` rows
   (a bad `{parent}-` prefix → fix the filename before converting).
2. **Classify** — same era/text-layer rules as §2. Most supplementary data is
   born-digital (tables/matrices) → **marker**. Image-only scans and
   line-numbered supplements → vision (4b).
3. **No acquire step.** Supplementary files aren't "acquired" (no fetch
   tier, no `acquisition` block) — they're dropped in `supplementary/`
   by hand. Skip §3.
4a. **Convert (marker)** — pass the `{parent}-{name}` stems + `--supplementary`:
    ```bash
    printf '%s\n' '{parent}-{name}' > /tmp/supp_keys.txt
    ./.runtime/venv/bin/python scripts/convert_marker.py \
      --workers 1 --force --supplementary --keys-file /tmp/supp_keys.txt
    ```
    Output lands in `markdown/supplementary/`; the parent sub-record is written.
4b. **Convert (vision)** — `convert_vision.py` has no `--supplementary`
    flag, so run a short inline script: render each page of
    `supplementary/{stem}.pdf` with `corpus.pdf.render.render_jpeg` (DPI 150),
    OCR it with `corpus.vision.ocr.ocr_one_page` using the prompt from
    `select_prompt` (`PROMPT_VERBATIM`, prompt_id `verbatim-v1`; add the gutter
    context from Path V for a line-numbered supplement) and a cache directory
    such as `.runtime/cache/vision/{stem}/`, join the pages with
    `"\n\n---\n\n"`, write `markdown/supplementary/{stem}.md`, and record the
    result on `manifest[parent]["supplementary"][name]` (`tool="claude-vision"`)
    through `corpus.manifest.update`, not a top-level conversion block.
4c. **Convert (spreadsheet, Word)** — a `.xls`/`.xlsx` supplement:
    `corpus convert sheet --stem {parent}-{name}` (dry run: lists the sheets,
    which it takes for charts, and the page images a chart needs), then
    `--apply`. A chart sheet is also drawn into `supplementary/{stem}-chart.pdf`;
    look at one page (`corpus page image --key {stem}-chart --page 1`) before
    committing, and pass `--header-rows N` when the heading rows do not repeat.
    A `.doc`/`.docx` supplement goes through `convert_doc.doc_to_markdown`
    into `markdown/supplementary/{stem}.md`, recorded with
    `tool="textutil-markdownify"`; check numbered lists (see the conversion
    notes, "Word files"). If the dry run reports Word table cells textutil did
    not recognise, read the rows and rebuild them with `--cell-width W`
    (conversion notes, "tables textutil does not recognise"). A `.txt`/`.csv`
    supplement is converted by hand: a table as `tool="tsv-table"`, a tree or
    NEXUS file unchanged in a code block as `tool="text-verbatim"`. The
    original file stays in `supplementary/`.
5. **QC** — `intake_qc.py`/`qc_scan.py`/`qc_languages.py`
   iterate manifest keys, so they won't see supplementary stems — **eyeball the
   markdown by hand**. `clean_frontmatter.py --key {stem}` still works on the
   file if a cover slipped in (usually a no-op for supplementary).
6. **Index** — `index.py` walks `markdown/supplementary/` automatically and
   indexes each under `{parent}-{name}`, inheriting the parent's
   title/year/genera with a `[suppl: {name}]` title prefix. Supplementary never
   counts as missing (`corpus status`).
7. **Extract pages** — to scope-limit a large supplementary PDF first, use
   `/extract-pages {parent}-{name} "SPEC" --supplementary` (see that skill).
8. **Commit** — stage `supplementary/{stem}.pdf` (LFS),
   `markdown/supplementary/{stem}.md`, and `manifest.json`.
9. **Not worth converting** (map sheets, fold-out plates): mark the record
   `skipped: true` instead of converting; discovery then stops listing it. See
   `docs/notes/intake-manifest-keys.md`, "Citation-only keys".

## 9. Strip front-matter, then index + missing report

First strip journal/aggregator cover boilerplate from the batch's markdown.
Both marker **and** vision output can carry it — a full BioOne/JSTOR cover
page OCRs as body text, not a header — so run this after all conversion
paths (§4/§5/§7) and any translation (§8) have finished, on the batch keys:

```bash
# dry-run on just this batch's keys (prints the blocks it would cut)
./.runtime/venv/bin/python scripts/clean_frontmatter.py --key key1 --key key2
# apply
./.runtime/venv/bin/python scripts/clean_frontmatter.py --apply --key key1 --key key2
```

`clean_frontmatter.py` is a paragraph-level denylist bounded to the first
4,000 characters of each file. It removes:

- the T&F download stamp ("This article was downloaded by…", the
  Informa/Mortimer registration and terms blocks) and the T&F masthead prefix
  (journal-name heading + subtitle + "ISSN … Journal homepage: tandfonline.com/loi");
- the BioOne "…is a nonprofit…" cover;
- the JSTOR cover, including its fake "## REFERENCES" heading and
  `[%3B2](…)` URL fragments;
- the Elsevier accepted-manuscript cover (`# Accepted Manuscript`, `PII:`,
  `Reference:`, `To appear in:`, Received/Revised/Accepted Date), and the
  "ACCEPTED MANUSCRIPT" diagonal page watermark that marker glues to the start
  of every page's first body line, removed throughout the document, list items
  included;
- the BHL (Biodiversity Heritage Library) attribution page ("# Biodiversity
  Heritage Library" / "View This Item Online" / "Holding Institution" /
  "Copyright & Reuse" / closing blurb) that BHL exports prepend or append, as a
  head- or tail-anchored run gated on a strong marker, so a reference that
  merely cites a biodiversitylibrary.org URL is untouched;
- the Royal Society (royalsocietypublishing.org) cover sheet (scrambled title +
  authors + "Proc. R. Soc. B … first published online" + Supplementary data /
  References / Subject collections / Email alerting nav), as a head prefix cut
  through the "sign up in the box" block;
- the GSA (gsapubs.org) HighWire cover ("Email alerting services / Subscribe /
  Permission request / Notes") at the head or the tail (Geology and Memoirs
  downloads put it last), keeping the citation and doi lines before it; GSA
  "Downloaded from … gsapubs.org on DATE" page stamps and the AAPG Datapages
  "prepared for the exclusive use of NAME" stamp, throughout;
- the HAL deposit cover (HAL Id / "Submitted on" / the English and French
  archive blurbs), keeping the title, authors and "To cite this version" block;
- the New Mexico Geological Society (nmgs.nmt.edu) guidebook download cover
  ("Annual NMGS Fall Field Conference Guidebooks" / "Free Downloads" /
  "Copyright Information"), keeping the society link, title, authors, DOI and
  "in: <guidebook>" citation lines.

It **preserves** the real title, authors and citation lines (`Author(s):` /
`Source:` / `To cite this article:` / `Please cite this article as:`). It does
not handle the sibling HighWire covers from lyellcollection.org / QJGS. It's a
no-op on files with no boilerplate, and a safety guard skips any file that
would strip below 30% / 200 chars — inspect those by hand (a cover-page-only
stub belongs in vision-OCR/`tf_cover_stub` territory, §6, not here). Omit
`--key` to sweep the whole corpus.

### 9a. Text-layer repairs (one pass over the batch)

Marker passes through whatever the PDF's own text layer holds, and several
faults recur in fresh batches that no QC script flags: Elsevier's dash font
extracts en/em dashes as "e"/"d" (`CampanianePaleocene`, `1813e1836`), umlauts
arrive as "€" (`M€uller`), marker moves letters into reference-call links
(`flora[s14](...)`), superscript calls fuse onto words (`Rhaetian6`), some
fonts drop symbol glyphs, and symbol fonts hand back a wrong character
(`MSWD ¼ 0.2` for =, `N40 Ma` for >40). `corpus repair all` runs every repair on each paper
in one pass (PDF opened once, markdown written once). Each repair keys on the
PDF, never on a regex over the markdown, and is idempotent:

```bash
# dry run: per-edit lines, then totals per repair; read them
./.runtime/venv/bin/corpus repair all --keys-file /tmp/intake_keys.txt
# apply
./.runtime/venv/bin/corpus repair all --keys-file /tmp/intake_keys.txt --apply
```

Read the dry run before applying. For the dash repair, ignore the
"bibliography page range" and "too short to match safely" counts and check
the "running prose (WORTH CHASING)" lines by eye; for fused calls, look at any
edit whose "call" is not a plausible reference number. Details: the
conversion notes, "Elsevier font AdvPS44A44B" and "PDF libraries".
`--only dash` (repeatable) runs a subset, `--quiet` prints totals only, and
each repair also runs on its own as
`corpus repair dash|symbols|symbol_letters|accents|diaeresis|ref_links|fused_calls`.

**Then check the symbol fonts (required, free, no model).** The repair knows
only the font characters in its table; a new font passes it silently ("69.1
+/20.3 Ma" for 69.1 +/− 0.3 Ma). This compares what each symbol font draws
with the character its text layer gives:

```bash
./.runtime/venv/bin/corpus qc font-glyphs --keys-file /tmp/intake_keys.txt --crops /tmp/glyphs
```

It exits 1 while any pair is SUSPECT. Look at each crop, then settle the pair
in `src/corpus/repair/symbol_letters.py`: add it to `TABLE` with the symbol
the page prints (and run `repair all` again), or to `REVIEWED` when the
character is right as it is. The shape alone does not settle a reading: a
minus, a range dash and a hyphen are one drawing, and ∂ was once nearest to δ.
Suspects that are only a publisher's logo or a map marker go to `REVIEWED`.
A conversion read wholly by vision does not need this. Do not index or
commit a paper while a suspect that touches a number is unsettled.

Marker also files a paragraph that crosses a page break under the page it
ends on. Split those at the printed break (marker keys only):

```bash
./.runtime/venv/bin/corpus repair page-breaks --keys-file /tmp/intake_keys.txt            # dry run
./.runtime/venv/bin/corpus repair page-breaks --keys-file /tmp/intake_keys.txt --apply
```

Then the dropped-ligature repair, for born-digital papers whose markdown shows
the tell (`frst`, `diferent`, `identifed`, `lef`, sentence-initial `Te`):

```bash
grep -lE '\b(frst|signifcant|identifed|diferent|defned|Tis|Tey)\b' markdown/{key}.md   # per batch key
./.runtime/venv/bin/corpus clean ligatures --key {key}            # dry run: read the list
./.runtime/venv/bin/corpus clean ligatures --key {key} --apply    # keeps {key}.md.ligature.bak
rm markdown/{key}.md.ligature.bak                                 # once the result reads right
```

It takes its word frequencies from the corpus once it has 500 clean papers and
from the `wordfreq` package before that (`--lexicon` picks one). Read the
dry-run list: a name or a foreign word "repaired" into English is the failure
to look for.

Then look for the losses that leave a real word or a name, which that repair
cannot see (`fat` for flat, `infection` for inflection, `Teropoda`,
`Hofmann`). This one measures the glyphs in the PDF, so run it on every batch,
whether or not the tell shows:

```bash
./.runtime/venv/bin/corpus qc ligatures --keys-file /tmp/intake_keys.txt --list /tmp/lost_letters.tsv
# read the rows; look at the page for "?" and doubtful ones, and fill in or delete them
./.runtime/venv/bin/corpus qc ligatures --apply /tmp/lost_letters.tsv
```

A word the PDF prints both ways ("Tree analysis", and "Tree vertebrae" for
Three) is listed as a comment: correct those places by hand. Do this before
the paper is indexed or read, since a later correction makes its extractions
stale.

Then index, and check the counts:

```bash
./.runtime/venv/bin/python scripts/index.py
./.runtime/venv/bin/corpus status        # held / converted / indexed / missing
```

Indexer is mtime-based (incremental). `corpus status` should show the batch as converted and indexed, with nothing under "PDF, no markdown".

## 10. Commit + push

Only where the content folders are tracked. A fresh clone of the public corpus repository keeps `pdfs/`, `markdown/` and the other content folders out of git (each holds a `.gitignore` of `*`), and that is deliberate: papers are never committed there. In such a checkout there is nothing to commit; skip this step. A private archive that commits its content removes those `.gitignore` files once.

One commit covering the batch.

Stage `manifest.json` plus all changed/new `markdown/*.md` and `pdfs/*.pdf` (LFS) of the batch, by explicit path. `pdf_images/` and `.runtime/` are gitignored. Don't bundle unrelated working-tree changes: surface them separately and ask before staging.

If the batch included orphan keys (`in_bib=False`), call them out in the commit message body (e.g. "Stub-orphans pending bib propagation: {key1}, {key2}") and in the final user-facing summary. They're processed and indexed; the only follow-up is upstream bib entries.

Push to the archive's own remote, never to the public repository.

## Quick decision tree

```
PDF in pdfs/ but not in manifest acquired set, OR modified/untracked in git status
├── Not in manifest at all → STUB-ORPHAN INTAKE
│   ├── Create stub entry: in_bib=False, blank citation
│   ├── Classify by year/page count same as below (Path A/B/C/V)
│   └── Flag in final summary so user lands bib entry upstream
├── In manifest, no PDF previously → NEW INTAKE
│   ├── year < 1900     → Path B (vision direct)
│   ├── 1900 ≤ year     → Path A (marker)
│   ├── text layer has a line-number gutter → Path V (vision + gutter context; never marker)
│   └── PDF pages ≫ cited pages → Path C (ask user for scope; convert_vision.py --pages)
└── In manifest, prior conversion exists (or PDF modified in git) → REPLACEMENT
    └── Path D (marker --force; for vision keys
        convert_vision.py --key {key} --force)

After conversion (Path A/D):
├── no text besides page markers, or <200 B/page over >10 pages → set vision_ocr_needed; rerun via §7
├── Body is cover-page boilerplate (T&F pattern) → set vision_ocr_needed; rerun via §7
├── intake_qc `dropped_pages`, or a table judged damaged (§7b) → repair table-pages, or vision OCR the whole paper
├── qc_languages flag on English journal → marker CID-garbage; vision OCR
└── qc_languages flag on actual non-English → translate via §8, then `corpus qc translations`
```

## Cost reference

- Marker (text-layer): free, ~30-100 s/PDF.
- Vision OCR (Sonnet 5.5, $2/$10 per MTok): ~$0.01-0.02/page. The script prints each run's cost.
- Table check (§7b): Sonnet judge ~$0.012 a table; a repaired table page $0.05-0.08.
- `corpus convert recover` (convert_recover.py): ~$0.05-0.15 per blocked page, from the number of pieces it takes.
- `convert_translate.py` (Sonnet 5.5): ~$0.10-0.20 per typical paper (a 13-page German paper is about $0.16).

When the batch includes large vision OCR (>50 pages) or expensive recovery, surface a cost estimate to the user before kicking off.
