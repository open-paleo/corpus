# Open Paleo corpus: Claude operating notes

This checkout is a **local archive** of the papers cited by the Open Paleo
data repository (https://github.com/open-paleo/data): PDFs in `pdfs/`, their
Markdown in `markdown/`, and an SQLite full-text index over the Markdown.
The repository itself ships no papers; whatever is in the content folders
was put there by this machine's user and stays here.

## Orientation

- **Source of truth for what's done:** `manifest.json`, one entry per bib
  key. Each entry tracks `acquisition` (where the PDF came from) and
  `conversion` (Markdown status). `corpus status` summarises it from the
  files on disk; `corpus status --missing` lists what is not held yet.
- **Scope:** every key in the bib. Which genera and clades cite a key
  (`genera[]`, `clades[]`) is a label for searching and filtering, not a filter.
- **The bib** comes from `CORPUS_BIB_SOURCE` (`corpus.bib`): `sibling`
  (`../data/dist/references.bib`, or `$OPEN_PALEO_DATA`), `bundled`
  (`bib/references.bib`, updated from the data repository after each build that changes it, by the
  `update-bib` workflow's pull requests), `remote` (downloaded from the data
  repository on GitHub), or `auto` (the first of those that exists, else
  remote).
- **Credentials:** `.env` holds `UNPAYWALL_EMAIL`, `ANTHROPIC_API_KEY` and,
  for the BHL tier, the optional `BHL_API_KEY`.
  Mode 0600. Never commit, never log, never print it.
- **Never commit content.** `manifest.json` is gitignored, and the content
  folders each hold a `.gitignore` of `*`. Don't remove those files, don't `git add -f` anything under them, and
  never push papers, page images or converted text to the public repository.
- **What other repositories rely on** is in `CORPUS_INTERFACE.md`. Treat a
  change to anything listed there as breaking.

## Project notes (`docs/notes/`)

Lessons and settled answers about the pipeline. Start with
`docs/notes/README.md`, which says which file to read for which task. Always
read `working-agreements.md`. Before converting or repairing a paper, read
`conversion.md`. Before changing code, read `code.md`. When a session learns
something durable (a gotcha, a decision), add it to the matching file.

## Setup

```bash
./scripts/bootstrap.sh --hooks      # venv in .runtime/venv, .env from .env.example, index, hooks
                                    # (--link also puts a `corpus` command on your PATH)
./.runtime/venv/bin/corpus manifest refresh    # fill manifest.json from the bib (safe to re-run)
```

The venv lives at `.runtime/venv/`; run scripts as
`./.runtime/venv/bin/python scripts/...` from the repository root.
`./.runtime/venv/bin/corpus` is the single entry point: `corpus` alone lists
the commands, and arguments pass through to the script unchanged.

The shared code is the `corpus` package (`src/corpus/`: config, io, keys,
manifest, bib, status, pdf, vision, fetch, repair, md, words); `scripts/` are
the command-line entry points.

## Storage layout

```
pdfs/{key}.pdf                      PDFs (fetched, or dropped in by the user)
supplementary/{key}-{name}.pdf      supplementary files of a paper in pdfs/
markdown/{key}.md                   Markdown (marker / claude-vision)
markdown/{key}.original.md          original language, when {key}.md is a translation
markdown/supplementary/{key}-{name}.md
source_images/{key}/                page photos or scans to stitch into a PDF
index/papers.db                     FTS5 index (scripts/index.py)
manifest.json                       citation_key -> metadata (locked, atomic writes)
.runtime/                           venv, caches (vision OCR per page), logs
```

Supplementary files are not manifest keys: they are recorded on the parent's
entry as `manifest[key]["supplementary"][name]`, the parent found by
longest-prefix match of the stem against manifest keys.

`manifest.json` writes are atomic and locked (`corpus.manifest.commit` /
`update` re-read the file under an flock and apply only the fields the
caller changed), so scripts can run at the same time. Inline edits go
through `corpus.manifest.update()`. Scripts are resume-safe.

## Pipeline

| Command | Script | Step |
|---|---|---|
| `corpus manifest refresh` | `manifest_refresh.py` | Merge the bib into the manifest; preserves acquisition and conversion |
| `corpus manifest refresh-dois` | `manifest_refresh_dois.py` | DOI-only refresh |
| | `bootstrap.py` | Rebuild the manifest from scratch (**clobbers state**: refuses a non-empty manifest without `--force`) |
| `corpus status` | | Held / converted / indexed / missing counts; `--missing` lists keys, `--missing --markdown` as a Markdown list with each key's tags |
| `corpus annotate` | `annotate.py` | Tag manifest entries (`Closed access`, `In book`, ...) and set a note on where a copy is: `KEY TAG ...`, `--remove`, `--note`, `--list`; `--sync FILE` saves the tags edited in a missing list and writes it again |
| `corpus fetch unpaywall` | `fetch_unpaywall.py` | Tier 1: open-access PDFs by DOI via Unpaywall |
| `corpus fetch unpaywall-by-doi` | `fetch_unpaywall_by_doi.py` | Same, for key/DOI lists not yet in the manifest |
| `corpus fetch pmc` | `fetch_pmc.py` | Tier 2: PMC Open Access subset by DOI (Europe PMC lookup, NCBI's public bucket) |
| `corpus fetch oa-direct` | `fetch_oa_direct.py` | Tier 3: DOI landing page → `citation_pdf_url` (`--browser-ua` opt-in) |
| `corpus fetch retry-unpaywall` | `fetch_retry_unpaywall.py` | Retry Unpaywall download failures, saving any HTML the URL serves (`--browser-ua` opt-in) |
| `corpus bhl setup`, `corpus bhl index` | `bhl_setup.py`, `bhl_index.py` | BHL tier, once: 92 MB of dumps from BHL's S3 bucket → `.runtime/bhl_dumps/bhl.db` (0.55 GB) |
| `corpus bhl match` | `bhl_match.py` (+ `bhl_item_match.py`) | Match missing keys to a BHL article, else a unique volume; prints a review table |
| `corpus bhl fetch` | `bhl_fetch.py` (+ `bhl_stitch.py`) | Page images of accepted matches → `pdfs/{key}.pdf`, flagged for vision OCR |
| `corpus intake discover` | `intake_discover.py` | What is pending in `pdfs/`, with a path hint per key |
| `corpus intake acquire` | `intake_acquire.py` | Record dropped PDFs as acquired (`--vision-ocr REASON` to skip marker) |
| `corpus intake qc` | `intake_qc.py` | Triage of a converted batch: text per page, unreadable characters, lost signs, tables on sideways pages |
| `corpus pdf extract-pages` | `pdf_extract_pages.py` | Cut a whole-volume PDF down to the article, in place |
| `corpus pdf append-pages` | `pdf_append_pages.py` | Append pages from a source PDF |
| `corpus pdf compress` | `pdf_compress.py` | Shrink an oversized scan (**drops the text layer**) |
| `corpus pdf reencode-jpx` | `pdf_reencode_jpx.py` | Replace JPEG 2000 images with JPEG, keeping the text layer (dry run unless `--apply`; `--no-size-cap` to convert files that grow over 2x) |
| `corpus pdf stitch` | `pdf_stitch.py` | `source_images/{key}/` → `pdfs/{key}.pdf` |
| `corpus pdf photocopier` | `pdf_photocopier.py` | Same, flat-field-normalising phone photos of a volume |
| `corpus pdf images` | `pdf_images.py` | Embedded figures of `--key K` → `pdf_images/K/` (on demand, gitignored; `/extract-images`) |
| `corpus convert marker` | `convert_marker.py` | PDF → Markdown from the text layer (`--workers 1`) |
| `corpus convert vision` | `convert_vision.py` | PDF → Markdown via Claude vision OCR (per-page cache) |
| `corpus convert recover` | `convert_recover.py` | Re-OCR pages the content filter blocked, cut only on whitespace (candidate first, `--apply` to write) |
| `corpus convert spread` | `convert_spread.py` | Vision OCR of scans whose pages are two-page book spreads, split at the gutter |
| `corpus convert poster` | `convert_poster.py` | Vision OCR of a single-canvas conference poster, in tiles |
| `corpus convert translate` | `convert_translate.py` | Translate non-English markdown (keeps `.original.md`) |
| `corpus convert retranslate` | `convert_retranslate.py` | Translate again only the named pages of a translated paper from `K.original.md` into `K.md` (about $0.02 a page); `--fresh` for a page whose translation is itself faulty; without `--pages`, lists pages whose present text has no cached translation |
| `corpus convert doc` | `convert_doc.py` | Word files (.doc/.docx) → Markdown via macOS `textutil` (Word for Macintosh 3-5 via libmwaw's `mwaw2html`); `--stem {parent}-{name}` converts a Word supplement with headings and page markers. macOS only |
| `corpus convert sheet` | `convert_sheet.py` | Spreadsheet supplements (.xls/.xlsx) → Markdown, a page marker per sheet, displayed values, merged ranges and hidden parts marked; a chart sheet is drawn as page images into its own supplement (`--stem {parent}-{name}`, dry run unless `--apply`) |
| | `repair_cjk.py` | Correct vision-OCR'd Chinese/Japanese from a born-digital text layer |
| `corpus repair all` | `corpus.repair` | All text-layer repairs in one pass (dry run unless `--apply`) |
| `corpus repair page-markers` | `repair_page_markers.py` | Add `<!-- page N -->` markers to a conversion made before markers were written, each page placed by its own text (cached vision read, else the text layer); free, dry run unless `--apply` |
| `corpus clean frontmatter` | `clean_frontmatter.py` | Publisher cover boilerplate |
| `corpus clean running-heads` | `clean_running_heads.py` | Repeated page heads and feet (**review the list**) |
| `corpus clean despace` | `clean_despace.py` | Rejoin OCR word splits (removes spaces only) |
| `corpus clean ligature-codes` | `clean_ligature_codes.py` | fi/fl ligatures and en dashes a text layer reads as ®, ¯, ± (Nature Adv* fonts) |
| `corpus clean transposed-accents` | `clean_transposed_accents.py` | Accents carried as a separate mark beside their letter (`Neuque´n`, `Mus´eum`) |
| `corpus clean diacritics` | `clean_diacritics.py` | Spacing accents after their letter (`Osmo´lska`); refuses rough scans |
| `corpus clean glued-words` | `clean_glued_words.py` | Spaces a text layer never emitted (`KaiparowitsFormation`) |
| `corpus clean gesperrt` | `clean_gesperrt.py` | German letterspaced emphasis (`H o l o t y p e`) |
| `corpus clean coordinates` | `clean_coordinates.py` | Verified °/′/″ repairs from `repairs/coordinate_glyphs.json`; `--audit` finds suspects |
| `corpus clean ligatures` | `clean_ligatures.py` | Restore f-/Th-ligatures the text layer dropped (`diferent`, `Te`); word frequencies from the corpus once it has 500 clean papers, from `wordfreq` before that |
| | `clean_gutter_tables.py`, `repair_gutter_numbers.py` | Accepted-manuscript line-number gutters |
| | `clean_padded_tables.py` | Whitespace-padded table cells |
| `corpus repair unreadable` | `repair_unreadable.py` | Symbols the text layer could not name (`�`; flagged by `intake qc`): read one of each glyph on a contact sheet, then fill in every place |
| `corpus qc ligatures` | `qc_ligatures.py` | Letters lost with a ligature where a real word or a name is left (`fat` for flat, `Teropoda`), by glyph width in the PDF; `--list`, then `--apply` the reviewed list |
| `corpus qc scan` | `qc_scan.py` | PUA garbage, CJK, image-only stubs; `--apply` flags vision OCR |
| `corpus qc languages` | `qc_languages.py` | Non-English bodies (`TRANSLATION_AUDIT.md`) |
| `corpus qc spillover` | `qc_spillover.py` | Markdown holding a neighbouring article |
| `corpus clean spillover` | `clean_spillover.py` | Cut neighbouring articles out of a Nature-style reprint (dry run unless `--apply`) |
| `corpus qc translations` | `qc_translations.py` | Translations that lost or doubled content: short or cut-off chunks, model false starts, and per page a translation far longer than its source predicts (also the sign of page markers out of step), a long passage printed twice, a paragraph left untranslated |
| `corpus qc control-glyphs` | `qc_control_glyphs.py` | What glyph each broken font's control codes draw; builds the map for `repair control_glyphs` |
| `corpus qc symbol-glyphs` | `qc_symbol_glyphs.py` | Coordinate symbols a text layer hands back as the wrong character, with crops |
| `corpus qc garbage` | `qc_garbage.py` | ASCII-looking OCR garbage the quality scan misses (`Ankylo8aurus`; `--near-miss` for `Ornlthlschia`) |
| `corpus qc gutter` | `qc_gutter.py` | Marker conversions of line-numbered manuscripts that lost lines, measured against the text layer |
| `corpus qc quotes` | `qc_quotes.py` | Quotations in a findings write-up checked against the markdown they cite |
| `corpus qc specimen-ids` | `qc_specimen_ids.py` | Accession numbers inked on specimens in figure photos (vision; `/specimen-id-scan`) |
| `corpus qc textlayer` | `qc_textlayer.py` | Vision output against the PDF's own text layer |
| `corpus qc tables` | `qc_tables.py` | Tables whose structure suggests a wrong conversion; `--judge` asks a model whether each flagged table matches its page image, `--judge-all` every table (use this at intake: structure alone misses about a quarter of damaged tables) |
| `corpus repair table-pages` | `repair_table_pages.py` | Replace whole pages of a marker conversion with a vision read (about $0.02-0.05 a page), re-judge the new tables; pages still judged damaged are held back unless `--accept`; a translated paper is repaired in its original and those pages translated again |
| `corpus repair matrix-rows` | `repair_matrix_rows.py` | Rewrite character-matrix rows from a born-digital text layer, matched by taxon label (free); run after any vision read of a matrix page |
| `corpus repair tables-batch` | `repair_tables_batch.py` | Clean-up of papers already held: judge every table, add pages marker dropped, replace damaged pages or convert the paper whole by vision; stops at `--budget` |
| `corpus report outstanding` | `report_outstanding.py` | Conversion work still open, from the manifest: unresolved table pages, papers held for a decision, charts not transcribed, scan-OCR text layers, tables not yet checked |
| `corpus index` | `index.py` | Build/refresh `index/papers.db` (incremental) |
| `corpus search` | `search.py` | Query the index |
| `corpus web` | `web.py` | Search, read and check papers in a browser: the text beside its PDF, kept on the same page (127.0.0.1:8765; `--open`) |
| `corpus find` | `find.py` | Reading list for a set of names: which papers print them, how often, and the passages with their PDF page (passage index `index/passages.db`, refreshed on every query) |
| `corpus quote check` | `quote_check.py` | Are the quotes on standard input verbatim in a paper, and on which page; a quote that leaves out a few of the paper's words (a citation, a figure reference) comes back `found_with_gaps` with the words skipped; `--context` adds the paragraph around each |
| `corpus page image` | `page_image.py` | Render one whole PDF page to a cached JPEG and print its path |
| `corpus supplements` | `supplements.py` | Per paper: the supplements held under it, and the sentences (with page) where it mentions supplementary material; files it names matched to held supplements; leads for supplements not held. No model call |
| `corpus page printed` | `page_printed.py` | The page number a paper prints on a PDF page (printed there, counted from neighbouring pages, or not known); `quote check` gives it as `printed_page` |
| `corpus lookup` | `lookup.py` | Which paper is this: by DOI, or every manifest candidate for a reference-list entry, with its test and score |
| `corpus extract run` | `extract_run.py` | Read a paper whole (one `claude -p` call per read on the subscription sign-in, no tools) for a question and subject; combine the reads, check every quote, store under `extractions/{key}/{id}/`. `--pages N,M` adds a read with those page images (it is given the paper's text too); `--pages N --image-only` a read given the images and no text, stored apart as an independent reading. A paper too long for one read is read in parts cut at page markers and stored as one extraction. Exit 0 all stored, 1 nothing stored, 4 some papers failed and the rest are stored, 3 usage limit |
| `corpus extract show` / `find` | `extract_show.py`, `extract_find.py` | A paper's extractions, or every current one for a subject; stale, evicted and incomplete ones are never returned as current; `find --with-replaced` adds, beside each current one, the statements of the read it replaced |
| `corpus extract evict` / `strike` | `extract_evict.py`, `extract_strike.py` | Retire an extraction, or one statement (a struck quote arrives struck in later reads) |
| `corpus extract cited-by` | `extract_cited_by.py` | The stored extractions whose statements cite a paper, by subject; matched when asked, so a newly added paper is found in earlier extractions |
| `corpus extract recheck` | `extract_recheck.py` | Run today's quote and reference-entry checks over stored extractions and write what changed, with no model call |

## "I just added a PDF — now what?"

**Run `/intake`.** It discovers the new PDFs, classifies each (marker for
born-digital PDFs from 1900 on, vision OCR for scans and pre-1900 papers,
scope-limited vision for a whole volume, vision with gutter context for
line-numbered manuscripts), converts, runs QC and the repairs, and indexes.
The skill encodes the heuristics; the steps below are what it runs.

```bash
# 1. Save the file under its exact citation key (from `corpus status --missing`).
cp ~/Downloads/paper.pdf pdfs/KEY.pdf
# 2. Record it (creates a stub entry, in_bib=False, if the key is not in the bib yet).
./.runtime/venv/bin/corpus intake acquire KEY
#    A scan with no usable text layer: skip marker.
./.runtime/venv/bin/corpus intake acquire KEY --vision-ocr "1800s scan; skip marker"
# 3. Convert.
./.runtime/venv/bin/corpus convert marker --workers 1 --key KEY
./.runtime/venv/bin/corpus convert vision --key KEY    # for flagged keys
# 4. QC, repairs, cleanup.
./.runtime/venv/bin/corpus intake qc KEY
./.runtime/venv/bin/corpus qc scan
./.runtime/venv/bin/corpus repair all --key KEY            # read, then --apply
./.runtime/venv/bin/corpus clean ligatures --key KEY       # read, then --apply
./.runtime/venv/bin/corpus clean frontmatter --key KEY     # read, then --apply
# 5. Index and check.
./.runtime/venv/bin/corpus index
./.runtime/venv/bin/corpus status
```

For a batch, put the keys in a file and pass `--keys-file` (marker then
loads its models once). `--workers 1` is required for marker on Apple
silicon: two workers contend for the GPU and corrupt each other's output.

Vision OCR costs money (about $0.01–0.02 a page). **Quote the cost before
any run over about $5** and wait for the user. Responses are cached per page
in `.runtime/cache/vision/`, so a re-run is free.

## Conversion failure modes → which tool

Marker passes through whatever is in the PDF's **own text layer**, so check
the layer before blaming marker:

```bash
./.runtime/venv/bin/python -c "
import pypdfium2 as p; d=p.PdfDocument('pdfs/KEY.pdf')
print(''.join(d[i].get_textpage().get_text_bounded() for i in range(len(d)))[:600])"
```

| Symptom in the markdown | Cause | Fix |
|---|---|---|
| `numerou s`, `th e` | scan OCR word splits | `clean_despace.py` |
| `Cr~tac~ Inf~rieur`, no accents at all in a French paper | scan OCR flattened accents | vision re-OCR |
| `Ornlthlschia`, `Ho~otype` | scan OCR letter misreads | vision re-OCR |
| `CampanianePaleocene`, `M€uller`, `Rhaetian6` | font faults in the text layer | `corpus repair all` |
| `diferent`, `frst`, `lef`, `Te fossil` | dropped f-/Th-ligatures (Springer Nature, Elsevier) | `corpus clean ligatures --key K` |
| `AnewprosauropoddinosaurfromLowerJurassic` | fullwidth Latin in a Chinese PDF | vision re-OCR |
| Whole pages as `\| 24 \| text \|` tables | accepted-manuscript line numbers | `clean_gutter_tables.py`, or vision with gutter context |
| Journal line repeating once per page | running head | `clean_running_heads.py` (review the list) |
| Body starts mid-article | marker dropped image-only pages | vision re-OCR |
| `[VISION OCR FAILED FOR PAGE N: ...]` | content filter blocked a page | `corpus convert recover --key K --page N`; read the measurements, never print the page; then `--apply` |

**Always verify vision output against the rendered page** for taxon names,
specimen numbers and systematic headings. On degraded scans the model can
write plausible text rather than `[ILLEGIBLE]`, and that passes every
automated check.

## Search

```bash
./.runtime/venv/bin/corpus search 'Hylaeosaurus'
./.runtime/venv/bin/corpus search 'title:hadrosaur'
./.runtime/venv/bin/corpus search 'NEAR("tail club" ankylosaur, 10)'   # function syntax
./.runtime/venv/bin/corpus search --genera Pteropelyx
./.runtime/venv/bin/corpus search 'titanosaur' --year '202*'
./.runtime/venv/bin/corpus search --key KEY --full-body
./.runtime/venv/bin/corpus web --open      # the same search in a browser, each paper beside its PDF
```

The tokenizer is `porter unicode61 remove_diacritics 2` ("México" matches
"Mexico"). `year` is unindexed: use `--year`. A zero-hit search is often an
OCR miss, not an absence; try a stem or a neighbouring phrase before
reporting that no paper says something.

## Things to remember

- **Atomic writes**: `corpus.io.atomic_write_text/json`; manifest edits
  through `corpus.manifest.update()`.
- **The data repository is read-only from here.** Report proposed changes
  to its maintainers; never edit its files (`working-agreements.md`).
- **Fetchers run over every missing key** unless given `--key` or
  `--keys-file`, and record failed attempts in `acquisition.source`.
- **Respect access controls.** Fetch only open-access copies; never work
  around logins, paywalls, CAPTCHAs or bot checks.
- **Rate limits**: Unpaywall allows about 5 requests a second; the fetchers
  pace themselves.

## The BHL tier (old, public-domain papers)

The Biodiversity Heritage Library holds scans of most pre-1930 literature.
biodiversitylibrary.org itself is behind Cloudflare, so everything goes
through BHL's open S3 bucket (data dumps, OCR, JP2 page images) and its API.

1. `corpus bhl setup && corpus bhl index`, once (and again to pick up new
   BHL content).
2. `corpus bhl match` matches every bib key without a PDF to a BHL *Part*
   (an article: by DOI, else by title, first author and year), else to the
   only *Item* (volume) of the cited journal and year. **Read the review
   table it prints**: a fuzzy match can be a different paper by the same
   author (a 1990 paper for a 1985 one), and a volume match is the whole
   volume. DOI matches are accepted automatically; nothing else is fetched
   until accepted.
3. `corpus bhl fetch --key K` accepts K's match, downloads its page images
   and stitches `pdfs/K.pdf`. For a volume match the article is located from
   the cited pages using BHL's printed page numbers (needs `BHL_API_KEY`) or
   its OCR; when that fails it says so, and
   `corpus bhl fetch --key K --item-seqs FIRST-LAST` takes the volume's own
   page sequence (read it off the volume at biodiversitylibrary.org).
   Plates bound at the end of a volume, numbered separately, are not
   included: check the plate references against the PDF.
4. `/intake`: the papers show as "unconverted" and are flagged for vision
   OCR. BHL's own OCR is not used as the text (it is too rough).
