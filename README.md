# Open Paleo corpus

Tools for building your own local, searchable archive of the papers that the
[Open Paleo data repository](https://github.com/open-paleo/data) cites:
fetch open-access PDFs, add the ones you obtain yourself, convert them to
Markdown, repair the text, and search it with SQLite full-text search.

This repository holds **no papers**. It ships the pipeline and empty
content folders. Every PDF, every converted paper and the `manifest.json`
recording what you hold stay on your own machine: git ignores them.

## What you need

- macOS or Linux, Python 3.11 or newer, git.
- For text-layer conversion: [marker](https://github.com/datalab-to/marker)
  (installed by the setup; it pulls in PyTorch, several GB).
- For scanned or non-English papers: an [Anthropic API key](https://console.anthropic.com/).
  Vision OCR costs roughly $0.01–0.02 per page with the default model, and the
  scripts print the cost of every run.
- Optional: an email address for the [Unpaywall](https://unpaywall.org/products/api)
  API, which finds legal open-access copies by DOI.

## Setup

Clone this repository beside the data repository. The data repository looks
for the corpus in a sibling folder named `corpus` (or wherever
`OPEN_PALEO_CORPUS` points):

```bash
mkdir open-paleo && cd open-paleo
git clone https://github.com/open-paleo/data.git                    # optional, see below
git clone https://github.com/open-paleo/corpus.git
cd corpus
./scripts/bootstrap.sh --hooks --link   # venv, .env from .env.example, search index,
                                        # git hooks, and a `corpus` command on your PATH
$EDITOR .env                            # UNPAYWALL_EMAIL, ANTHROPIC_API_KEY
corpus manifest refresh                 # one manifest entry per bib key
corpus status
```

`--link` writes a small `corpus` script into `~/.local/bin` (or `$CORPUS_BIN`),
and tells you if that folder is not on your PATH. Run inside a corpus
checkout, it runs that checkout's commands; anywhere else, the checkout that
installed it. It never replaces a `corpus` file it did not write. Without
`--link`, run `./.runtime/venv/bin/corpus` from the checkout, or
`source .runtime/venv/bin/activate` to have `corpus` in that shell.

The bibliography comes from `CORPUS_BIB_SOURCE` in `.env`:

| Value | Reads |
|---|---|
| `auto` (default) | `../data` if it is there, else `bib/references.bib` if present, else the download |
| `sibling` | `../data/dist/references.bib` (or `$OPEN_PALEO_DATA`) |
| `bundled` | `bib/references.bib` in this repository, kept current by the `update-bib` workflow, which the data repository triggers when a build changes its bib |
| `remote` | the data repository's `dist/references.bib` on GitHub, cached in `.runtime/cache/bib/` |

So the data repository clone is optional: without it, the bib comes from
`bib/references.bib` and the genus/clade labels are downloaded.

## Building the corpus

1. **See what is missing.** `corpus status --missing` lists the bib entries
   you don't hold yet; `--genus Iguanodon`, `--clade Ornithopoda` and
   `--has-doi` narrow it. To keep notes on the hunt, tag papers with
   `corpus annotate KEY "Closed access"`, or keep the list as a file you
   edit: `corpus annotate --sync MISSING.md` writes it, and the same command,
   run after you add or remove `(tags)` in front of keys, saves them to the
   manifest and writes the file again.
2. **Fetch what is open access.** `corpus fetch unpaywall` tries every
   missing key with a DOI; `corpus fetch pmc` then tries the PMC Open Access
   subset (many open-access journals whose own sites refuse scripted
   downloads, PeerJ among them, deposit there); `corpus fetch oa-direct`
   tries the publisher's landing page. All are resume-safe, and fetched
   papers show up in `/intake` as "unconverted".

   For old papers, the optional **Biodiversity Heritage Library** tier finds
   public-domain scans: `corpus bhl setup` and `corpus bhl index` (a 92 MB
   download, a 0.55 GB local index, under a minute), then `corpus bhl match`,
   which prints a table of candidate matches to check, and
   `corpus bhl fetch --key K` for each one you accept (DOI matches are
   accepted already). A free [BHL API key](https://www.biodiversitylibrary.org/getapikey.aspx)
   in `.env` helps it find an article's pages inside a scanned volume.
3. **Add your own PDFs.** Save a paper you have obtained as
   `pdfs/{citation key}.pdf` (the key from `corpus status --missing`).
4. **Run intake.** In [Claude Code](https://claude.com/claude-code), `/intake`
   discovers the new PDFs, picks a conversion path for each (marker for
   born-digital PDFs, vision OCR for scans and pre-1900 papers), runs the
   quality checks and repairs, and indexes the result. Without Claude Code,
   run the same steps yourself: `CLAUDE.md` lists them.
5. **Search and read.** `corpus search 'Hylaeosaurus'`, `corpus search --genera Iguanodon`,
   `corpus search 'NEAR("tail club" ankylosaur, 10)'`. `corpus web --open` opens
   the same search in your browser (on 127.0.0.1 only, with no login), shows a
   paper's text beside its PDF on the same page, and switches between a
   translation and its original. It needs the `web` extra, which
   `bootstrap.sh` installs.

## Commands

`corpus` with no arguments prints this list; every command takes `--help`
for its options. Each command is a script in `scripts/`, and
`corpus run SCRIPT` runs any script by its file name.

<!-- commands: written by `corpus help --markdown`; change a summary in its script -->

### Manifest and status

| Command | What it does |
|---|---|
| `corpus manifest refresh` | merge the bib (and genus/clade labels) into the manifest |
| `corpus manifest refresh-dois` | update only the DOIs from the bib, nothing else |
| `corpus status` | held / converted / indexed / missing counts (--missing lists, --markdown as a file) |
| `corpus annotate` | tag manifest entries (Closed access, In book, ...), by key or from the missing list |

### Fetch papers

| Command | What it does |
|---|---|
| `corpus fetch oa-direct` | PDFs by DOI from the publisher's landing page (its citation_pdf_url) |
| `corpus fetch pmc` | PMC Open Access subset (NCBI dataset) by DOI |
| `corpus fetch retry-unpaywall` | retry Unpaywall download failures, keeping what the URL served |
| `corpus fetch unpaywall` | open-access PDFs by DOI via Unpaywall |
| `corpus fetch unpaywall-by-doi` | Unpaywall for a list of keys and DOIs not yet in the manifest |
| `corpus bhl fetch` | page images of accepted BHL matches -> pdfs/{key}.pdf |
| `corpus bhl index` | build the BHL SQLite index |
| `corpus bhl item-match` | retry BHL volume matching on its own |
| `corpus bhl match` | match missing keys to BHL articles or volumes (prints a review table) |
| `corpus bhl setup` | download the BHL data dumps |
| `corpus bhl stitch` | stitch BHL page images into PDFs |

### Intake

| Command | What it does |
|---|---|
| `corpus intake acquire` | record dropped PDFs as acquired |
| `corpus intake discover` | what is pending in pdfs/, with path hints |
| `corpus intake qc` | flag stubs, image-only and dropped pages in a converted batch, by text per page |

### Prepare PDFs

| Command | What it does |
|---|---|
| `corpus pdf append-pages` | append pages from a source PDF |
| `corpus pdf compress` | re-render an oversized scan to JPEG (drops text) |
| `corpus pdf extract-pages` | cut a PDF down to a page range, in place |
| `corpus pdf images` | embedded figures of --key K -> pdf_images/K/ |
| `corpus pdf photocopier` | stitch phone photos of a volume |
| `corpus pdf reencode-jpx` | re-encode a PDF's JPEG 2000 images as JPEG, keeping text and everything else; checked page by page |
| `corpus pdf stitch` | source_images/{key}/ -> pdfs/{key}.pdf |

### Convert to Markdown

| Command | What it does |
|---|---|
| `corpus convert doc` | .doc/.docx -> markdown |
| `corpus convert marker` | PDF -> markdown via marker (text layer) |
| `corpus convert poster` | vision OCR of a single-canvas poster |
| `corpus convert recover` | re-OCR content-filter-blocked pages, cut only on whitespace |
| `corpus convert retranslate` | translate again only the pages of a translated paper whose original changed |
| `corpus convert sheet` | spreadsheet supplement (.xls/.xlsx) -> markdown, chart sheets also as page images |
| `corpus convert spread` | vision OCR of two-page spreads |
| `corpus convert translate` | translate non-English markdown |
| `corpus convert vision` | PDF -> markdown via Claude vision OCR |

### Repair from the PDF's text layer

| Command | What it does |
|---|---|
| `corpus repair all` | the repairs dash to fused_calls below, in one pass per paper |
| `corpus repair dash` | en and em dashes that Elsevier's dash subset decodes as letters |
| `corpus repair symbols` | glyphs a PDF's text layer drops as control characters |
| `corpus repair symbol_letters` | symbols a font's text layer extracts as an ordinary character |
| `corpus repair accents` | accents Elsevier's companion font separates from their letter |
| `corpus repair diaeresis` | umlauts a PDF font extracts as "€" (the diaeresis glyph) |
| `corpus repair ref_links` | letters marker's reference links took off the preceding word |
| `corpus repair fused_calls` | reference-call digits marker fused onto the preceding word |
| `corpus repair control_glyphs` | glyphs a broken ToUnicode map turned into control characters (needs a map per paper) |
| `corpus repair cjk` | correct CJK vision misreads from a born-digital text layer |
| `corpus repair gutter-numbers` | remove a manuscript's line numbers, matched to the PDF's |
| `corpus repair matrix-rows` | correct character-matrix rows of a page from the PDF's born-digital text layer |
| `corpus repair page-breaks` | split paragraphs marker filed wholly under the page they end on |
| `corpus repair page-markers` | add page markers to a conversion that has none |
| `corpus repair table-pages` | replace pages whose tables are wrongly converted with a vision read |
| `corpus repair tables-batch` | judge every table of a list of papers and repair the damaged pages, within a budget |

### Clean the Markdown

| Command | What it does |
|---|---|
| `corpus clean cjk-spaces` | remove spaces marker left at line breaks inside Chinese/Japanese text |
| `corpus clean coordinates` | apply verified °/′/″ repairs to locality coordinates; --audit finds suspects |
| `corpus clean despace` | rejoin words a scan's OCR split in two (numerou s -> numerous) |
| `corpus clean diacritics` | fold stray spacing accents into their letters (Osmo´lska -> Osmólska) |
| `corpus clean frontmatter` | remove publisher and aggregator cover pages (T&F, BioOne, JSTOR, ...) before the paper |
| `corpus clean gesperrt` | rejoin letterspaced (gesperrt) emphasis: H o l o t y p e -> Holotype |
| `corpus clean glued-words` | re-insert spaces a text layer never emitted ("KaiparowitsFormation") |
| `corpus clean gutter-tables` | unwrap line-number gutter tables in accepted manuscripts |
| `corpus clean ligature-codes` | fi/fl ligatures and en dashes a text layer reads as ®, ¯ and ± |
| `corpus clean ligature-spaces` | rejoin words a text layer splits after an fi/fl ligature ("defi ned") |
| `corpus clean ligatures` | restore f- and Th-ligatures a text layer dropped |
| `corpus clean padded-tables` | trim whitespace-padded table cells |
| `corpus clean running-heads` | remove running heads and feet repeated on every page (review the list it prints) |
| `corpus clean spillover` | cut neighbouring articles out of a Nature/Science reprint's markdown |
| `corpus clean transposed-accents` | accents a text layer carries as a separate mark beside the letter (Neuque´n, Mus´eum) |

### Check quality

| Command | What it does |
|---|---|
| `corpus qc control-glyphs` | find what glyph a broken font's control codes draw (for repair control_glyphs) |
| `corpus qc garbage` | score markdown for ASCII-looking OCR garbage (Ankylo8aurus, Ornlthlschia) |
| `corpus qc gutter` | marker conversions of line-numbered manuscripts that lost lines |
| `corpus qc languages` | find papers whose text is not in English (writes TRANSLATION_AUDIT.md) |
| `corpus qc quotes` | check quotations in a findings write-up against the markdown they cite |
| `corpus qc scan` | flag conversions that need vision OCR: private-use garbage, CJK text, image-only stubs |
| `corpus qc specimen-ids` | read accession numbers inked on specimens in figure photos (vision) |
| `corpus qc spillover` | flag markdown that holds neighbouring articles as well as the paper |
| `corpus qc symbol-glyphs` | find coordinate symbols a text layer hands back as the wrong character |
| `corpus qc tables` | signs that a markdown table is not the table on the page |
| `corpus qc textlayer` | compare a vision conversion with the PDF's own text layer: dropped passages, misreads |
| `corpus qc translations` | translations that lost content (short or cut-off chunks, model artefacts) |
| `corpus report outstanding` | conversion work still owed: unchecked tables, unresolved pages, held and scan-layer papers |

### Search and read

| Command | What it does |
|---|---|
| `corpus index` | build/refresh the FTS5 search index |
| `corpus search` | query the search index |
| `corpus web` | search, read and check papers in a browser (127.0.0.1) |
| `corpus find` | reading list: which papers print the given names, with passages and pages |
| `corpus lookup` | which paper is this: by DOI, or by a reference-list entry |
| `corpus page image` | render PDF page --page N of --key K to an image, print its path |
| `corpus page printed` | the page number a paper prints on PDF page --page N of --key K |
| `corpus quote check` | are these quotes verbatim in paper --key K, and on which page |
| `corpus supplements` | which papers mention supplementary material, and which supplements are held for them |

### Whole-paper reading

| Command | What it does |
|---|---|
| `corpus extract cited-by` | stored extractions whose statements cite a given paper |
| `corpus extract evict` | mark an extraction as evicted: its statements are never returned again |
| `corpus extract find` | every current extraction for a question and subject, across all papers |
| `corpus extract recheck` | check stored extractions' quotes and reference entries again, with no model call |
| `corpus extract run` | read a paper whole for one question and subject; store the extraction |
| `corpus extract show` | print one stored extraction of --key K, or list the paper's extractions |
| `corpus extract strike` | mark one statement of an extraction as struck, and remember its quote |

### Other

| Command | What it does |
|---|---|
| `corpus run SCRIPT` | any script in scripts/ by file name (.py optional): `corpus run SCRIPT [args]` |

<!-- /commands -->

## How the data repository uses it

The data repository's agents read `markdown/{key}.md`, the search index and
`manifest.json` to check citations against the papers themselves.
[CORPUS_INTERFACE.md](CORPUS_INTERFACE.md) lists what they may rely on.

## Contributing

Pull requests that improve the tools are welcome. **Never submit papers,
PDFs, page images, converted text or anything else taken from a
publication**: a required check rejects pull requests that add files under
the content folders, and every commit needs a `Signed-off-by:` line
certifying you have the right to submit it. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT; see [LICENSE](LICENSE). marker, which conversion runs as a separate
program, is GPL-3.0 and is installed separately by the setup.
