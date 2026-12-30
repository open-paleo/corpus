# Conversion notes: marker, vision, translation, text repair

Gotchas in converting PDFs to markdown. Read alongside the "Conversion failure modes" table in the repo `CLAUDE.md`, which this file does not repeat.

## Before converting: probe the PDF

### Classify a PDF by its pages, not its filename
A file named like a supplement (Elsevier's `mmc2.pdf`) can hold the whole paper: a cover with graphical abstract, the article, then the supplement. The first few hundred characters of a few pages are not enough to tell. Before calling a file a supplement, a cover or a wrong paper, find where each part starts (`Introduction`, `Supplemental`, `References`) on every page.

### Probe the text layer before running marker on any scan
Marker with `--disable_ocr` passes through whatever embedded OCR the PDF has, and substitution garbage ("lhe lin;[ aJeguately known", "L'niver~ity", "Trrassic") evades `intake_qc.py` (high B/page), `qc_scan.py` (ASCII, not PUA) and the language audit (still English-ish). A file can pass at over 5,000 B/page fully garbled, and a clean title line does not mean a clean body.
Year is not a reliable guide: post-1900 letterpress scans (a 1940s USGS paper reading `CHARLES W. GILMOEE`, `SHOETEE CONTEIBUTIONS`) are as bad as older ones. For any scanned reprint, pre-2000 paper, or "Reproduced by ... Gateway" watermark, run the text-layer probe from CLAUDE.md first; if garbled, `scripts/intake_acquire.py KEY --vision-ocr "<reason>"` directly. After marker, read a real prose paragraph (`sed -n '5,15p'`) before declaring the file ok.

### Front-loaded text layer: probe a middle page, and read the tail on a stub flag
A non-zero text layer does not mean marker will work. A download cover can supply all of a PDF's text while the body is image-only (marker output under 100 B/page), or only page 1 can have a text layer, so marker stops mid-sentence and loses later tables.
Print a per-page character count (pypdfium2 loop over `get_text_bounded()`) rather than a total. When `intake_qc.py` flags `likely_stub`, run `tail -c 300 markdown/KEY.md`: the head is the part with a text layer, so it always looks fine; truncation shows at the tail (a sentence ending in a colon).

### Before cutting a cover page, look at it: a stamp can be a page's whole text layer
In a Taylor & Francis download of a scanned article, the page after the cover carries "Published online DD Mon YYYY" in its margin, and that stamp is the page's only text: the scan beneath has no layer. A per-page character count (28 characters) makes it look like a stamp-only page, but it is the article's first page (title, authors, abstract). Giffin et al. 1987 lost p. 398 this way at intake and got it back the same day. Render every page you mean to cut (`corpus page image`, or pypdfium2 at a small scale) and cut only what the image shows is a cover; a text-layer count decides nothing on a scan. After a re-cut that shifts pages, run `convert vision --force`: the cache is keyed by page number, not content.

### 1900-1919 papers: decide by text-layer quality, not year
BAMNH, RSC Transactions, Comptes Rendus and JSTOR-scanned plate-heavy monographs of this era usually need vision: small-caps misreads (`BarRnuM Brown`, `Pirate XLII` for Plate XLII, `Wdmonton`, `LawrencE`), rotated plate captions extracted as CID garbage, and plate-diluted B/page that trips `likely_stub`. Pre-flag them with `intake_acquire.py --vision-ocr`.
US Government Printing Office products of the same era (USGS, Smithsonian) often have clean text layers, and marker handles them with almost no prose damage; vision there wastes money.
Probe interior pages, not page 1 (title pages misread even in clean scans).

### Page markers: every page's text starts with `<!-- page N -->`
The converters write one marker per PDF page (N counts pages in the PDF file from 1, not printed page numbers), so the web reader can put each text page beside its PDF page. Marker-converted files have markers alone on pages with no text layer, so a scan's markdown is not empty: test with `corpus.pages.is_empty()`. Rewriters save through `corpus.pages.write_markdown()`, which refuses a rewrite that loses, adds or reorders markers; if a repair is refused, the repair is what needs fixing. Translation never sends markers to the model: it cuts the text at its markers, translates the pieces and puts the markers back.

### Stub markdown: wrong PDF or image-only body?
A 1-3 KB stub has two causes with different fixes. Wrong PDF (splash/landing page from a fetcher): small file, page count far below the article length; replace the PDF, because vision would OCR the splash page perfectly. Real PDF with image-only body: plausible page count, ~150-300 B/page, cover boilerplate ("This article was downloaded by", "Informa Ltd"); set `vision_ocr_needed`. Both occur in the same batch. Check PDF size and page count against the citation before choosing.

### A partial PDF passes every QC gate; check the section flow
A "first pages + references" excerpt (title, abstract, introduction, one figure caption, acknowledgments, a long reference list, and no systematic section, diagnosis or holotype) passes B/page, the image-only probe and the language audit. For any taxonomic description paper, `grep -iE 'systematic|diagnosis|holotype|description|referred' markdown/{key}.md`; zero hits on a paper whose abstract describes a taxon means re-source the full PDF. A page count short for the journal is a secondary sign.

### Scope-limited vision OCR for whole-volume PDFs
When the PDF is a whole volume but the cited article is a few pages, run `scripts/convert_vision.py --key K --pages "48-49"` rather than the whole file, and leave the PDF intact. Cache entries stay keyed on the true page index, so a later unscoped run cache-hits these pages, and the manifest notes record the scope. The cited page number is rarely the PDF page (cited pp. 39-40 can be PDF pp. 48-49); ask the user for the physical pages.

### Two-page spread scans: convert_spread.py, and check them without qc_textlayer
A scan photographed or copied two facing pages at a time arrives as landscape PDF pages. Marker and `convert_vision.py` read each spread as one page and run the two pages' columns together; use `scripts/convert_spread.py --key KEY`, which splits each landscape page at the gutter and OCRs one book page per image. Portrait pages (a full-page plate scanned on its own) pass through whole without `--no-split`; that flag is only for a landscape page that is one wide plate. Run `--dry-run` first and compare its book-page count with the cited page range: a spread with a blank half (the verso before the first page, the page after the last) adds one, and the OCR marks it as a blank page or `[ILLEGIBLE]`, which should be relabelled blank after checking the image. The `<!-- page N -->` markers count PDF pages, so each marker holds two book pages.
**`ocr_spread_pdf.py` conversions placed marker N at book page N (found 2026-12-19).** In zherikhin1978a (103 PDF pages, 205 book pages) the markers "added from the vision cache" stood at book pages 1-103, so every page after p. 1 was cited wrong and the second half of the book sat under "page 103"; the translation had no markers. Fixed in fa6625f5: each book page located in the markdown by its cached text (`quotes.fold`), marker k put at book page 2k-2 (PDF p. 1 being a single page), and the translation's markers placed by aligning paragraphs. The same placement was in leanza1999a and wagstaff1989a (their last marker sat about halfway through the text) and young1941z had no markers; all three fixed the same way on 2026-12-19, with the book pages per PDF page given from the page shapes (portrait one page, landscape two, a wide plate one). Check: the last marker of a spread paper should sit near the end of the file.

### Born-digital two-page spreads: marker reads them in order; check, then record the page mapping
A born-digital PDF exported as spreads (landscape pages holding two printed pages, often with a portrait first page) needs neither `convert_spread.py` nor a split: marker read every spread of one such paper left page first, columns in order. Check it per spread with the text layer: take the left and right halves (`get_text_bounded(left=, right=)`), sample 6-word probes from each, and confirm every left-half probe sits before every right-half probe in that page's markdown; probes taken from quarter-width column strips mislead, since a caption spanning both columns lands in either. Marker's tables on such pages still fail like any other (a specimen table's rows shifted between species), and the vision re-read of a whole spread passes the table judge with every number of the layer. The `<!-- page N -->` markers count PDF pages, so write the printed-page mapping into `conversion.page_markers`.

`qc_textlayer.py` reports a spread's text layer as UNUSABLE (about 4% agreement) whatever its quality, because the layer's reading order runs across both halves. Check instead with an order-free test: per PDF page, the share of the layer's words of six letters or more that occur in that page's markdown, then list the words missing from the whole file. On a scanner-OCR layer these are the layer's own misreads and the halves of hyphenated words; anything else is a real drop. Worked example: `galton1998b` (17 spreads and one plate page; only the first page's journal header and publisher footer were missing).

### Compressing oversized scans
`scripts/pdf_compress.py KEY` re-renders pages to JPEG and steps `max_dim` down until under `--target-mb` (default 90, the LFS soft cap); after the dimension floor it lowers JPEG quality to a floor of 58. Always pass `--keep-source` with a path outside the repository, in the folder where you keep full sources and named so you can find the paper again (`"{Author} {year} - {short title}.pdf"`), because the source is uncommitted at intake. Not the folder above the repository: originals left there go unnoticed. If a run fails, restore the source backup before re-running; never re-compress an already-compressed output.
Resolution loss costs vision OCR nothing as long as the long edge stays near 1568 px, because `convert_vision.py` caps pages there anyway.
Order: compress, then `intake_acquire.py`, then convert. `intake_acquire.py` rebuilds the acquisition block and drops any `pdf_compression` annotation, so record the compression in the commit message.
A compressed PDF has no text layer: route it to vision, not marker, regardless of year.

### Image-heavy text-layer PDFs: downsample in place, marker the text-identical copy
For an oversized PDF that has a good text layer and many large images (a long thesis with figures at ~1000 dpi over many pages, so splitting out a few big figures does not help), two routes damage it:
- `pdf_compress.py` re-renders pages and destroys the text layer.
- Ghostscript `pdfwrite` with image downsampling keeps a text layer but can break the "Th" ligature ("The" -> "Te", "Thrombolites" -> "Trombolites"). Bag-of-words compare before trusting it; a raw string diff hides this behind harmless `fi` -> `ﬁ` changes.
Downsampling the images in place leaves every page's text byte-identical. PyMuPDF does it (`Document.rewrite_images(dpi_threshold=210, dpi_target=200, quality=82)`, then `save(garbage=1, deflate=True)`; some images nested in form XObjects are skipped). Use `garbage=1`: `garbage=3` merges duplicate font objects, and on a LaTeX PDF that broke the text of 10 of 69 pages (fi/fl ligatures to control codes, en dashes to `\x85`, accents lost); `garbage=0` keeps the old images and grows the file. Compare each page's text with the original's, under both PyMuPDF and pdfium, before keeping the copy, but it is an optional, AGPL-licensed install (`pip install pymupdf`) that the setup does not include. Run marker on that copy, commit the Ghostscript copy for viewing, and say in `acquisition.note` that the committed PDF's own text layer has the ligature fault.

### Marker memory: `convert_marker.py` sizes, splits and watches its runs
Since 2026-12-27 the script does by itself what the paragraphs below describe by hand. It converts a PDF over 60 pages in parts, each in its own process with the `--low-memory` settings, and joins them; it lowers the DPI for pages stored larger than a printed page (median long side over 1.5 letter pages); and it stops a run whose footprint passes the machine's RAM (`--memory-limit GB`) or that uses under 2% of a processor for 10 minutes. A stopped batch keeps its finished papers and goes on one at a time; a stopped part is halved and tried again. The watching is `corpus.memguard`, which other long runs can use.
**Check page dimensions, not only page count and file size.** `bodenbender1911a` (237 pages, 15 MB, a clean text layer) stores its pages at 2000 × 3500 points, over four letter pages long. Marker draws pages at a fixed DPI, so each image was about 20 times the usual area, and the run swapped for 40 minutes with 6 seconds of processor time; `--low-memory` alone took swap to 39 GB.
An alarm that has never fired has not been shown to work: three earlier hand-written watchdogs compared RSS, matched only "GB", or watched free swap (next section), and none stopped a run. `tests/test_memguard.py` runs real processes over the limits.

### Marker can drop the paragraph that starts a page below a figure
On p. 49 of a born-digital-quality U.S. Geological Survey scan (bohannon1984z) marker left out the first 120 words under a photograph, mid-sentence, with no sign in any QC script: the page still had 260 words.
`corpus qc dropped-text` (`corpus.dropped_text`, 2026-12-28) finds this from the PDF's text layer, and `intake qc` flags it for marker papers. In 300 of them 8 lacked something real; it finds 372 of 395 paragraphs deleted on purpose.
- **Our own repairs do it too.** calvert1912z p. 108 lost its first two paragraphs to the vision read that mended its table. Run the check after `repair table-pages`; to read such a page again, first remove its file in `.runtime/cache/vision/KEY/table-pages/`, or the same read comes back. Read the result too: the second read had the lost paragraphs, but under the headings that follow them on the page.
- **A page can hold the start of the next one.** On ramírez-velasco2022a p. 9 a new read would have removed the lines of p. 10 filed there: add the missing passage by hand instead.
- **Compare a new read with the old page both ways before writing it.** Of 133 pages read again (2026-12-29), one read skipped a sentence the old page had (hatcher1907a p. 109), one changed a character matrix (tortosa2014a p. 23), and two pages held notes written by hand. For a matrix page, add the missing passage and keep the matrix.
- **A text layer can be a page behind its images.** molnar1996a's (a BHL download) is: marker filed every page's text one page late, and a vision read of "p. 3" shares no words with the layer of p. 3. Read such a paper whole by vision. Then set `conversion.text_layer.pages_behind` to 1 in its manifest entry, or `corpus page printed` and `quote check` give a printed page one too low (they read it from the layer). jacobs1996z, from the same volume, is the only other case among 43 BHL downloads tested by OCR of two page images each (2026-12-29); PDFs from other sources were not tested. The repairs and checks that read the text layer do not know about the shift: don't run them on these two.
- **It does not see numbers.** Marker left 16 of 33 matrix pages of godefroit2013b's supplement empty and the check said nothing: compare matrix rows with the text layer.
- **`repair matrix-rows` needs row labels that occur once.** royo-torres2012a prints the same three labels in every block of its matrices; the command would have written the wrong block over 35 right rows. Compare such a matrix block by block, in order.
- **A caption can be in the text layer and not in the image** (meso2024a p. 9): take it from the layer.
- **When writing such a check, test a hit against the markdown with grep.** The first version removed everything between a printed "<190 Ma" and the next ">" as a tag, and reported whole columns as lost.

### Marker memory by hand: --low-memory, kill the workers by PID, split long PDFs
Default batch sizes can take a marker worker to ~20 GB RSS on a 500-page thesis and thrash swap. `convert_marker.py --low-memory` passes small layout/detection/recognition/table batch sizes and `--highres_image_dpi 120`, keeping a worker at ~6-8 GB on ordinary papers. Before any batch, check for a PDF over ~100 pages or an embedded image over ~20 MP; if there is one, use `--low-memory` for the whole batch and give the big PDF its own run.
`pkill -f convert_marker.py` and `pkill -f bin/marker` do not stop marker's workers: they run as `Python -c from multiprocessing...`, get reparented to PID 1 and keep their memory. Find them with `top -o mem` or `ps -axo pid,ppid,etime,command | grep multiprocessing` and kill them by PID. `ps -o rss` can show 0 for a worker; `top -l 1 -o mem` shows the real figure.
`--low-memory` is not always enough, and big pages are not the only cause: born-digital PDFs with many tables (accepted manuscripts, bioRxiv preprints of 50-70 pages) can take a worker past 10 GB within seconds, even with every image removed. Run such keys under a memory watchdog (~9 GB).
Marker's memory grows with the document, so a long PDF that fails whole usually goes through split: cut it into parts of ~60 pages in separate directories, run `marker DIR --output_dir ...` on each in its own process with the usual flags, concatenate in page order, and write the manifest `conversion` block by hand (tool `marker`, notes saying it was chunked). Word recall against the text layer of a joined 470-page dissertation was 0.998. This is free, where vision costs ~$10 per 470 pages; send to vision only what still fails.
`convert_marker.py` copies outputs into `markdown/` only when the whole batch ends, so killing a batch for one bad PDF throws away every paper it had finished. When a batch might be stopped, run one key per process. A PDF that fails when run alone is the cause, not memory built up across the batch.
The finished papers of a killed batch can be kept: their outputs are still in `.runtime/tmp/marker_outputs_*/{key}/` (a directory with `{key}.md` and `{key}_meta.json`; an empty one is the paper in progress). Load `scripts/convert_marker.py` with `importlib` and call `post_process_outputs([keys], output_dir, manifest, False)` inside `corpus.manifest.update`, then re-run only the rest.

### Two-column text around a full-width figure can be joined in the wrong order
Marker and the vision read both took the text above the figure across both columns and then the text below it, so a sentence of a vertebra's description ran into one from the other column; no QC script notices. On a born-digital paper the text layer has the right order: compare the word sequence of each page with it (difflib over words of three letters or more). A page whose words are all present but whose matching blocks cover under about 85% is out of order; put the paragraphs in order by hand. The same comparison finds nothing when the text layer itself is scrambled, as in the reference list of one thesis ("llen, J.R.L.", "Bakk n Wyoming"): read a few lines of the references too.

### Typescript theses: "in" for "m"
The text layer of a typed thesis can read metres as "in" throughout ("100 in" for 100 m: 28 places in carpenter1989a), which looks like inches to a reader and to every check. In a metric paper, list each number followed by "in", confirm a few on the page image, and correct those only: "SP 1121) in the" and "1977) in relation" are the real word.

### A journal page can hold the map and tables as separate PDFs
The download link on an article page may be the text alone: Boletín de Geología (UIS) serves the 1965 fold-out map, figures and ammonite table of etayo-serna1965a as three more files. When a paper cites a map, plate or table that its PDF lacks, list every PDF link on the article page before calling it missing, and file them as supplements.

### Map sheets: read each text column as its own crop, twice
A whole map sheet is scaled down before the model sees it, and it then invents the legend. Crop each printed text column, cut long columns only at blank rows between lines (a cut through a line loses it or repeats it), and keep crops under about 1,560 px. Read twice with different cuts and compare the two reads word by word: on five U.S. Geological Survey sheets that left 82 differences in 14,000 words, most of them unit symbols, and one real error in an age-bearing entry's thickness (300 ft for 500 ft). Settle the numbers on the image, or against another edition of the map (feet against metres). Write the correlation-of-map-units chart by hand; both reads got its brackets wrong. ngmdb.usgs.gov serves many MF- and I-series maps only as a preview image: say so in the file, and leave out text too small to read.

### Measuring marker's memory: read the worker's footprint, with its unit
Two sessions misreported a marker worker as small while Activity Monitor showed 8-11 GB, and the user caught both. The figure that matters is the worker's footprint (resident plus compressed), which is what Activity Monitor shows.
- `ps` RSS leaves out compressed and GPU memory: it showed 2.3 GB for a worker whose footprint was 11 GB. Don't quote it.
- `footprint -p PID` is right, but it prints large values in MB ("Footprint: 7732 MB"), switching to GB only past about 10 GB. A watchdog that matched only "GB" read every worker as 0 and never enforced its limit. Parse the number with its unit (KB, MB or GB). `top -l 1 -o mem -stats pid,command,mem,cmprs` gives the same figure in a table.
- The worker is a grandchild of `convert_marker.py`. Take the largest footprint in the run's process tree (walk it with `pgrep -P`), not the top process on the machine.
- Free swap is not a sign of current pressure: swap stays allocated after pressure passes, and a watchdog keyed on it stopped a run while 71% of memory was free. Use the worker's footprint and `memory_pressure`'s free percentage.
- A watchdog kills only that run's process tree. A pattern like `grep multiprocessing` can match other sessions' Python processes.
- When reporting a worker's memory, say which number it is and how it was read, and check it against Activity Monitor if it looks low.

### A dropped table leaves its caption: `intake qc` flags it since 2026-12-27
Marker kept the captions of all four correlation charts of `chiesa2019a` and dropped the charts; `qc tables --judge-all` found no tables and so nothing wrong, and the paper was committed and read. `corpus.tables.without_table` lists captions with no table on their page or the pages beside it. Across the archive it flags 104 of 4,428 papers (64 of them marker conversions): some have lost tables, others print the table as a plain list, so look at the page. Only new papers go through `intake qc`; the older ones have not been gone through.
**`repair table-pages` replaces the whole page, and marker often files the end of one page under the next one's marker** (or the start of the next under this one). Until 2026-12-27 that text was deleted with the old page: 22 of 883 repaired papers lost some (all put back), from a footnote to four paragraphs with ages in `li2018a`. The tool now compares the old page with the PDF's text layers and refuses such a page, printing the sentences: move them to the end (or start) of the page that prints them, in the translation too, and run it again. It cannot see this on a scan with no text layer; there, read the first and last lines of the old page against the image. Neither this check nor the older one (a page that lost its table or half its letters) can be overridden; `--accept PAGE "REASON"` answers only the table judge, for one page an earlier run held back. When only the table is wanted, insert it under its caption in the old page: a translation's wording, and quotations from it, then stay as they were.
**The formation and stage brackets of a biostratigraphic table are lines, and a read moves them.** In a 1968 table of 30 ammonite faunas printed sideways the vision read copied every name correctly, but put two faunas in the stage next door and left a member outside its formation, which moved the formation's base up a stage; the judge passed it. Enlarge the bracket columns alone and compare each line with the row it falls between. A born-digital paper's columns and zone charts are often dropped with only their caption left (marker) or described in a sentence (vision), and no check reports it: list the captions with "column", "zonation", "correlation" or "succession" and look at each.
**A survey with one correlation chart per period: look at every one.** In a 1958 survey eight of nine tables were charts or chart-like, and neither check saw them all: the caption check missed charts whose garbled words marker had kept as a heading, and one page left empty but for its title; the table judge passed a read that put units under single stages where the chart draws them across two. List the captions (Table I to IX), open each page image, and write the chart as a list of units with the extent drawn.
In a correlation chart the row a unit stands in is the information. The vision read of Table 3 got a boundary wrong and the judge passed it. Read such charts by eye; where boxes end inside an epoch, cut the epoch into slices, repeat the unit in each slice it fills, and say so in a note under the table.

### PDF compression does not reduce vision tokens; DPI does
Image tokens depend on rendered pixel dimensions (about w×h/750), and `scripts/convert_vision.py` renders at a fixed `--dpi`, so a 0.4 MB and a 25 MB PDF cost the same per page. Compression only blurs the image and, via `pdf_compress.py`, destroys the text layer. 150 dpi is about 2,800 tokens/page, 120 about 1,800 (−36%), 100 about 1,250 (−55%). Keep 150 as default (specimen numbers and diacritics are small text); use `--dpi 120` for plain-prose bulk jobs.

### Local Surya OCR is not a cheaper middle tier
Marker without OCR runs at ~7 s/page; marker `--ocr` (Surya) at over 45 s/page; Sonnet vision at ~9 s/page with concurrency 3. The saving (~$0.018/page) is not worth days of compute on a large backlog, and Surya is worse on old letterpress. Tesseract is lower quality still. The cost levers are DPI and which pages are sent.

## Marker failure modes

### A marker output folder exists from the start of a document, not its end
While `convert_marker.py` runs, `.runtime/tmp/marker_outputs_*/{key}/` is created when marker starts a document; `{key}.md` appears only when it finishes. Count documents as done by the `.md` file, never by the folder.

### Marker can drop a BHL partpdf article page and keep only the attribution page
BHL partpdf exports are article page(s) plus a trailing BHL attribution page. When the article pages have a word-broken text layer (one word per line, common in BZN), marker can drop them and keep only the boilerplate; `intake_qc.py` flags it `likely_stub`. Diagnose by comparing the markdown against per-page pypdfium2 text; fix with `vision_ocr_needed=True` and `scripts/convert_vision.py`.

### Marker can drop the title of an accepted manuscript
When the title sits directly under a bare page number, marker treats it as a running head and the markdown begins at the author line. Every QC gate passes. For a stub-orphan with a blank manifest citation, the markdown title is the only text identifying the paper. After marker on any accepted-manuscript or preprint layout, compare `head -c 200 markdown/{key}.md` with page 1 of the text layer. If the title is missing, prepend it as an H1 copied verbatim from the text layer; re-running marker gives the same result.

### Marker MPS out-of-memory usually means one oversized foldout page
`RuntimeError: MPS backend out of memory ... Tried to allocate 2.72 GiB` in surya's layout encoder is caused by a single oversized page (the layout model still runs under `--disable_ocr`), not cumulative memory. Tell: the same allocation numbers when the key is re-run alone. Probe page sizes (`d[i].get_width()/get_height()` for every page) and look for outliers, such as foldouts three or four times the width of the text pages.
Fix: `TORCH_DEVICE=cpu ./.runtime/venv/bin/python scripts/convert_marker.py --workers 1 --force --key {key}` (a 272-page volume took 8 min). If the OS kills the CPU run for memory (a plate at several times the median page area), copy the full PDF to scratch, `scripts/pdf_extract_pages.py {key} "<ranges without foldouts>" --no-manifest`, convert, then restore the full PDF; record the exclusion in `conversion.notes` and set `page_count` to the converted count. Foldouts are often the correlation chart or locality map, so offer to vision-OCR just those pages afterwards. Do not set `PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0`.

### Marker reference links swallow the end of the preceding word
Marker opens superscript reference-call links too early: `Zhiluo Formatio[n50,](#page-13-20)`, `Guangdong Provinc[e18.](#page-13-8)`, `Carballido et al[.2](#page-10-0)`. The word becomes unsearchable. `corpus repair ref_links` repairs them, verified against the PDF text layer, which keeps word and call fused as `Province18.`. Run `scripts/clean_ligatures.py` first, since some proposals fail on `ossifcatio`-type words. The author-affiliation form (`Oter[oa]`) is ambiguous and sits behind `--affiliations`, off by default.
Two worse defects are not auto-repairable and need a human reading the page: brackets interleaved through a word (`arya](#page-72-0)n[ska, 1977]` = "Maryanska, 1977") and prose swallowed into link text (`the follo[wing combination o](#page-6-0)`). `--audit` counts both.

### Hundreds of single-letter `<sup>X</sup>` tags mean a broken text layer
Chinese DTP pipelines set Latin text in SimSun fullwidth glyphs and flag every glyph as superscript; marker wraps each letter in `<sup>`, often with degraded spacing underneath. Count with `re.compile(r"<sup>[A-Za-z]</sup>")`:
- over 1000: vision re-OCR (`intake_acquire.py --vision-ocr` + `convert_vision.py --key`).
- 30–500: sporadic font hiccups with correct text underneath; strip `<sup>([A-Za-z])</sup>` → `\1` (digits and multi-character superscripts are untouched).
If the letters under `<sup>` follow English frequency (e t a o i n...), it is full-body pollution.

### Marker can blow one table up into a block of duplicated cells
A ~3 KB table can become 100+ KB, most of the file, with every row the same length and one column replicated into every row with `<br>`. It passes every QC gate (the file is large, not small). Detect with the largest paragraph and its line lengths:
`paras=[p for p in md.split('\n\n') if p.strip()]; big=max(paras,key=len); print(len(big), len(big)/len(md), {len(l) for l in big.split('\n')})`. Identical row lengths are conclusive. Fix by vision re-OCR of the whole key, not by splicing a repaired table into marker output (that leaves `conversion.tool` wrong).
The padding variant (a table that is ~99% whitespace, nothing lost) is handled by `scripts/clean_padded_tables.py`; check the real-character share first. A table that has swallowed prose (a two-column page beside a measured section) loses reading order; splice a vision read of that page.

### Marker can stack two table rows into one and pair values with the wrong specimen
On multi-page tables marker can put two or more rows into each cell with `<br>` ("Centrosaurus<br>Centrosaurus | MP 67.20.29<br>MP 91.18.23<br>RT<br>RT"), split prefixes ("RT" + "MP" for RTMP), and leave the stacked value cells out of line with the stacked specimens. Every specimen number is still somewhere in the file, so a presence check passes; word recall around 0.9 is the only hint. Detector: table cells holding `<br>` in more than one column of the same row. Fix: transcribe the table from the page images one page at a time with a fixed column list, compare per page the multiset of numbers and of words with the text layer (only headers, running heads and page numbers should differ), and splice it over marker's blocks. Marker may also emit the continuation pages' blocks out of order, so locate them by the "Table N. (Continued)" captions rather than assuming one block.

### Character matrices: marker can drop whole taxon rows
Marker can silently drop taxa from a plain-text data matrix in a supplement (including the paper's own new species) while word recall stays near 1.0, because the names survive elsewhere in the file. It can also treat a gap `-` that ends a coding line at a page break as a hyphen and join the lines without it (rows one short), and place a taxon label a line late, moving its codings to the previous taxon.
For any supplement with a matrix, parse the matrix from the text layer (taxon line followed by coding lines; codings may contain `(0&1)`-style polymorphisms and labels need not be binomials, e.g. "EK troodontid (IGM 100/44)"). Check that every taxon is present and every row width matches the declared size (TNT `xread`) or the character count. Fix from the PDF text order: a coding string from the layer that is missing from the whitespace-stripped markdown points at the break. Rows that are short in the PDF too are the source's. If marker's version falls short, replace the section with the text-layer rows (one backticked coding line per taxon) and say so in the file.

### Marker can keep the tables of a bilingual Chinese paper and drop all the Chinese prose
When the Chinese body font has a broken CID map, marker skips those runs while Latin/numeric tables survive. Signs: `likely_stub` at 300–800 B/page, body opens with a table, zero CJK characters, Chinese publisher (DOI 10.3969/j.issn...). There is nothing to translate; route to vision OCR.

### Marker can drop the abstract on a PLOS first page
The abstract sits beside a sidebar (OPEN ACCESS, citation, licence); marker kept the sidebar and lost the abstract, leaving "## Abstract" followed directly by "### OPEN ACCESS". `intake_qc.py` says `ok`, and a word-recall check barely moves, because the paper repeats the abstract's vocabulary. Read the first page of each new PLOS paper; restore the abstract from the text layer, which is clean.

### Gutter-numbered accepted manuscripts: marker deletes whole lines
Beyond tabling text (fixed by `clean_gutter_tables.py`), marker runs paragraphs together, hoists headings above their first lines, and deletes whole lines (reference entries, table rows, caption lines). All QC passes, and word counts can exceed the source because surviving tables inflate the file.
Tell: a gap in heading numbering. Measure against the born-digital text layer: strip the page number and the leading gutter number from each line, fingerprint the middle six words, and look for it in the markdown; `corpus qc gutter` does this for every marker-converted manuscript (about 1% of lines is the noise floor). Delete markdown `*` rather than replacing it with a space; verify by hand lines where a gutter number is glued mid-word (`three187`).
Fix: vision re-OCR with `--extra-context` naming the gutter, and `--pages` to skip back plates. `intake_discover.py` detects a line-number gutter in the text layer and hints vision with that context. Against marker's output, what marker has that vision lacks is noise (link fragments, words split at hyphens or glued together).
Manuscript-style supplements have the same gutter, so check every supplement for line numbers before running marker. On one, marker kept every word but shifted the reference column of a table by one row for three taxa and turned 72.1 into "72."; word recall cannot see this, so compare table rows against the text layer and check column placement on the page image. `convert_vision.py` has no `--supplementary` flag; set `V.PDF_DIR`/`V.MD_DIR` to the supplementary dirs and call `ocr_one_pdf(..., {stem: {}}, stem, log, extra_context)`.
`corpus convert recover` (`convert_recover.py`) takes no extra context, so pages it recovers transcribe the line numbers; strip them afterwards.

### Science/Nature reprints carry neighbouring articles
Single-article reprint PDFs bundle the tail of the preceding and the head of the following article, and marker interleaves them. It is fluent English, so `intake_qc.py` and `qc_languages.py` pass it. `scripts/qc_spillover.py` reports such files (default scope Nature/Science plus orphan keys; `--chapters` adds book chapters, where section headings and translated titles make it noisy). The tell is a title-like heading that is not the paper's own; one "Received … accepted" line per Nature letter and one reference heading per paper are the supporting counts. Nature prints a "Correspondence and requests … addressed to" line only from about 1997, and Science never, so that line cannot be relied on as the end marker. Shared-page book entries (encyclopedia `*see*` stubs, items printed between the halves of a reference list joined by "Continued on p. N") and journal title or contents pages in front of a paper are the same fault.
Trimming: `corpus clean spillover --key K` (dry run; `--apply` writes) trims a Nature letter whose Correspondence line is addressed to one of its authors, and refuses anything else; page markers stay. Otherwise trim by hand: target = own title heading to the next article's title heading (or EOF). Check by counting the paper's genera plus "dinosaur"/"theropod" outside the span (0, or 1 where a cover sheet repeats the title) and by reading the 90 characters each side of both cuts; slice with asserts; record the kept offsets and what was cut in `conversion.notes`. Science PDFs from the publisher site carry a download cover sheet for the same paper before the title (occasionally after); it holds no body text and goes with the trim. Vision-converted files keep the neighbours in `.runtime/cache/vision/{key}/`, so a vision re-run brings them back.
Before trimming a cited key, check that no dataset quotation sits in the text being removed. Not spillover: two reference headings caused by a bad blocked-page recovery (see "Content-filter recovery" below), and a symposium abstracts page kept as the abstract's bibliographic context.

### Detached diacritics corrupt two words, and accent-insensitive search fixes only one
Marker sometimes strips a combining mark and re-emits it a few words later: "the La Pena, ... and Quebrada ˜ de la Sal members", where `La Peña` lost its tilde and `Quebrada de la Sal` gained one. NFKD accent folding finds `La Pena` but still misses `Quebrada ˜ de la Sal`, because the fault there is an extra character. Other examples: `Pal ¨ aontolo- gie`, `Pos-Graduaç ao em ˜`, `Cern ˇ ý`. It occurs hundreds of times across dozens of files in a large corpus.
When a name with a diacritic returns zero hits, search the stripped form, a form with a stray mark spliced in, and a wildcard across the phrase.

### Dense occurrence tables: read the markdown, never the text layer, and check odd rows
Marker (1.10.2) separates the columns of dense occurrence tables (*Dinosauria* 2nd ed.) far better than `get_text()`, which interleaves them line by line and invents strings like "Clarens Formation (Free Pliensbachian". Marker isn't perfect and can splice a row ("Kalazha Formation (Xinjiang Tithonian<br>Uygur Zizhiqu)"). Detector: `[A-Z][a-z]+\s+\([A-Z][a-z]*\s*(Hettangian|...|Rhaetian)`; across ~900 pages of such tables it gives about one true hit and one false positive. On the text layer, phrases like "Bushveld Sandstone" are split by newlines, so search a whitespace-collapsed view.

### Stay on marker-pdf 1.10.2; test any upgrade on occurrence tables
marker 2.0.0 is 8-14× faster and fixes the MPS worker bug (workers=2 output byte-identical), but it corrupts dense occurrence tables: it re-interleaves columns and joins ages onto place names, giving several times as many splices as 1.10.2 under the detector above. `--mode balanced` is worse. It fixes neither the stolen reference-link letters nor the dropped spaces. Use the occurrence-table splice detector as the acceptance test for any upgrade; the bar is 1.10.2's result, not zero. Measurement traps: raw byte counts mislead because 1.10.2 pads table cells heavily, so compare non-whitespace content; a rising distinct-word count can mean spaces have collapsed, so count 22+ letter tokens separately.

## Text-layer font defects: repair mechanically, not by re-OCR

### Elsevier font AdvPS44A44B: en dash extracts as "e", em dash as "d"
This dash-only subset font has no `/Encoding /Differences`, so dashes come out as letters: `BarremianeEarly Aptian` (en dash), `CheloniadPodocnemidoidea` (em dash). The em-dash form is the dangerous one because it yields a plausible single word. The fault is in the PDF's text layer, so neither marker nor re-OCR fixes it. `corpus repair dash` repairs it; it runs on every intake batch as part of `corpus repair all` (step 9a of `/intake`). Never fix this with a regex on the markdown: `[a-z]e[A-Z]` matches `ScienceDirect`, and no regex can see the `d` form. The repair keys on the font, replaces whole whitespace-delimited tokens, and has a second pass for bibliography ranges marker turned into links (`25 e[125]`); the dry run prints those edits marked "split by markup". Occurrences at other codes are left for review (`$` = ×, `!` = ~, `C`/`D` = ° and δ). Sibling fonts: `AdvPS3FDD77` (`(` = °, `#` = ′) and `AdvP4C4E74` (`¼` = =, `þ` = +).

### "€" for the umlaut: T&F/Wiley/Elsevier fonts extract the diaeresis as the euro sign
Some publisher fonts map the diaeresis glyph to "€", and marker passes it through, either before its vowel ("M€uller", "f€ur", "pro€otic") or detached ("Lu, J. €", "Eotv € os", "Follmi, € 2012", "Pal € €aontologie"). `corpus repair diaeresis --all [--apply]` reads the fix from the PDF by glyph position: each "€" is drawn over its vowel, the vowel is the letter under the mark's centre, and the word is read off that line by x, a word ending where the gap exceeds 0.15 × font size. That gives the map entry (Hubner -> Hübner); in the markdown it removes a "€" only when the word it sits in, the word it splits ("Eotv € os"), or a mapped word within 12 characters can be umlauted, and touches only the repair site. Dry-run invariant: strip diacritics, "€" and whitespace, and old == new.
Left for review: "€" that marker wrote for an acute accent, which the PDF encodes as a control character ("Lor\x01and" = Loránd, markdown "Lor € and"), and marks inside Elsevier reference-link markup where marker broke the word across link brackets. Real euro signs are untouched (no vowel under them). "€" in `GlyphLessFont` (the invisible OCR layer on scans) is skipped: it is OCR noise, and mapping it umlauts scans at random ("thë", "Äfter", "THRÖUGH"). Some umlauts are faithful to print, including a journal's own misprint ("Sänchez") and "troödont".
The same PDFs encode other accents as control characters before the vowel (\x01 acute in most fonts; \x02, \x03, \x13 vary by font: "Sebasti\x01an", "Mus\x02ee", "M\x13arquez"); marker usually drops these, so the markdown shows the bare letter.
It runs on each intake batch as part of `corpus repair all`, like the dash repair.

### Dropped f- and Th-ligatures: scripts/clean_ligatures.py, gated on word frequencies
Some born-digital PDFs decode every f-ligature as a bare "f" ("frst", "signifcant", "shaf", "lef"); the capital Th ligature becomes "T" ("Te Bauru Basin", "Teropoda"). The fault is in the PDF, so a marker re-run does nothing. The script only inserts letters after an existing f. Usage: `--scan` (census), `--audit` (corpus-wide dry run; read it before any bulk apply), `--key`/`--path`, `--apply` (writes `.ligature.bak`). `--all --apply` skips `*.original.md`. Verify a sweep with `git diff --numstat`: added and removed line counts must match. Re-index after applying.
Lexicon: `--lexicon corpus|wordfreq|auto`. Corpus mode uses word counts from clean corpus files (cached at `.runtime/cache/ligature_lexicon.json`) and requires a repair to win by 10× where both spellings occur. A small corpus has too few clean files for that, so below 500 clean files `auto` uses `wordfreq` frequencies in the paper's language and English, plus a domain vocabulary from the data repo's public data (bib authors and titles, taxon names and descriptions). On a large corpus the two modes agree on almost every repair, and wordfreq mode also makes real repairs corpus mode refuses (fattened→flattened, refect→reflect, Tanks→Thanks).
Real words neither mode repairs: a lost letter can leave another English word or a name, so a paper the script reports clean may still print `fat` (flat), `faring` (flaring), `defection` (deflection), `infection` (inflection), `food` (flood), `Teropoda`, `Türing`, or `Tree` for Three. `corpus qc ligatures` finds them from the PDF: a ligature is drawn as one wide glyph, so the box of its one character is wider than the font's plain letter (about 1.35 times a plain f for fl and fi, 1.5 for ft, 1.75 for ff; more than 1.5 times a plain T for Th). Run it after `clean ligatures`; it takes about a second a paper, 100 s for the whole archive. Then `--list FILE`, read the rows, look at the page for `?` and doubtful ones, and `--apply FILE`.
The width decides, not the sense: `Hofmann` in ansorge2025a was a printed Hoffmann and `Cuf` in barker2021a is Cuff, but `Cuf` in desouza2021a is an abbreviation as printed, `fattened` in wilson2019a and jones2026c is the papers' own misprint, and in gallina2019a one `fat` of eleven is fat ("acting as fat reservoir"). A word printed both ways is listed as a comment, for a hand edit at each place. A repair by word list can also do harm: an earlier `clean ligatures` run had made the epithet *afer* into "after" (*Spicomellus after*) in five papers and two books, and Te Guo into "The Guo" (corrected 2026-12-25; `afer` in a species name is now left alone).
Rules for any such gate, each learned from a wrong repair:
- `/usr/share/dict/words` can't be the gate: it lacks "feet" and "floodplain", and a dictionary gate rewrites feet→fleet throughout.
- No entry in a "break signature" list may be a real word in any corpus language ("diferente" is Spanish, "Tese" Portuguese).
- The data repo's descriptions contain broken forms themselves ("lef", "afer", "difcult"), so domain words may vouch for a repair but never protect a token as written. Genus and clade names may protect: `Fona herzogae` is not Fiona.
- A capitalised word mid-sentence is protected by any language (Eifel is German, Flament French) and repaired only to a bib name (Bufetaut→Buffetaut) or a very common word (Lef tibia→Left); otherwise Defant→Defiant. A sentence-initial capital is an ordinary word, but not after an initial ("E. Markgraf").
- No "i" appended at a word's end: that makes Latin epithets (Markgraf→markgrafi).
- In the Th path, count lowercase tokens only: the fault is capital-only, and broken "Tis" can outvote "this".
- An ASCII fragment beside a non-ASCII letter or a spacing accent is judged as the whole word: "geográfca"→"geográfica", but never Lefèvre→"Leftèvre" or "Pa´lfy"→"Pa´lffy".
- Missing spaces (`KaiparowitsFormation`, `theAguja`) are the mirror defect: `corpus clean glued-words` (`clean_glued_words.py`, `--scan` for a census) adds spaces only, by the same document frequencies. `corpus.lexicon.document_frequencies` builds such a lexicon for any repair.
  Read the dry run before `--apply`, and not only the splits that produce rare words: on a LaTeX PDF whose whole text layer lacked spaces it also split names into ordinary English words (`Moopen` to `Moo pen`, `Bulletin de` to `Bul let inde`, `discretionary` to `disc ret ion ary`) and cut genus names at a common prefix (`Plate osaurus`, `Mus saurus`). After applying, list adjacent pairs that the PDF's text layer prints joined and check each.
- For any repair that uses the corpus as its lexicon: build the lexicon excluding files that show the defect (else the defect protects itself), ban one-letter right halves (Latin endings), supply weights for "a"/"I", and add a document-level gate as well as per-token gates.

### A table printed sideways: turn the page upright and read it again
Vision reads a sideways page fluently and slips rows: the numbers are all there, against the wrong rows. In gilmore1936z 17 of 456 caudal measurements were wrong, and the table judge, which saw the same sideways image, said "matches".

Pages are now turned upright by themselves (2026-12-25). `corpus.pdf.orientation.page_turn` decides from the page image whether print is stacked rather than side by side, and `render_jpeg` turns the page, so `convert vision`, `repair table-pages`, the table judge and `corpus page image` all see it upright. A read or verdict cached from the sideways page is not reused. `corpus intake qc` flags `sideways_tables` when a table page is sideways and is not in `conversion.turned_pages`: this is how a marker conversion is caught, and `corpus repair table-pages --key K --pages N` reads the page upright. Converting a paper from before that date again by vision turns its pages too.

- Checked on 1,500 upright table pages and 17 upright character matrices: none turned. On 600 pages turned on purpose, 99.7% were found (an earlier, slightly looser threshold).
- Which way to turn comes from the text layer's character angles, else a quarter turn clockwise. The print itself overrules only when very clear: capitals, figures, Cyrillic and Chinese do not show which way is up. A page turned the wrong way arrives upside down, and the read does not come back as nonsense: in godfrey1995z (p. 13, a table of figures with asterisks, no text layer) it was a tidy table with 935 as 335 and columns swapped, and only the table judge's "unclear" gave it away.
- Of 187 pages turned without help from a text layer and then looked at (2026-12-30), 10 were wrong: 5 upright pages whose print was too small for the first look, 3 upside down, 2 led astray by figures or chart lettering. The page is now looked at twice, the second time closer, and the print overrules the clockwise turn only when clear both times; 181 of the 187 come out right. `convert vision` and `repair table-pages` print "CHECK which way up" for a page where nothing but the binding speaks for the turn: open it (`corpus page image --key K --page N` shows it as it was read). A wrong one is read again by hand with `render_jpeg(doc, index, turn=DEGREES)`.
- A new read is not better because it is the right way up: of six such pages read again, the old text, checked by hand in earlier sessions, was right wherever a table differed.
- Trial, 32 sideways pages of vision-converted papers cited by a genus, compared with the page wherever the two reads differed: 12 had wrong text, 9 of them values or taxa in the wrong place. They ranged from one value a row out (colbert1970a) to a character matrix that was mostly invented (sereno2000a) and taxa under the wrong age (hennig1915b, zhang1996a). The upright reads were right about placement every time but still misread letters (italic *v* as *r* in huene1929a) and flattened a chart with merged cells (zhang1996a, transcribed by eye).
- Marker's own sideways tables, 12 sampled: 4 unusable or with rows run together (words within a cell in reverse order, so that a clade definition no longer says what it excludes: fonseca2024a), 5 with split headings or swapped words, 3 right. Pages of marker papers that `repair table-pages` had already replaced were right in all 17 sampled but for one symbol, though read sideways.
- Then 260 more pages, every one compared with the old text by script and the disputed ones looked at: the upright read was right on placement and on digits wherever the two disagreed, down to single figures in zircon tables (li2010e, zhang2005a). Checklists of fossils by locality were the worst in the old text, with marks under the wrong localities in most rows (stott1963a pp. 59, 117, 128; russell1940a p. 205).
- Do not replace a page wholesale because the new read exists. First find pages corrected by hand (`conversion.notes`, and bracketed or italic notes on the page itself); keep the old text where only spelling or layout differs, because on a poor scan the new read misspells names the old one had right; and check digits on faint pages (young1941y: .77 read as .27).
- The upright read keeps the paper's own misspellings (*Kaateodocus*, "physcially"); a different spelling in the old text is not evidence that the new one is wrong. Check the PDF's text layer.
- `repair table-pages` holds back a read that has lost the table or more than half of the page's text (dalsasso2011a p. 2, print too small to read, came back as `[ILLEGIBLE]`).
- A matrix can overrun the 16,000-token cap upright as well (sadleir2008a pp. 71, 74).
- Small printed fractions (⅝, ½, 1/16) are misread on upright pages too, six in hatcher1902z: compare them with the millimetres.
- For papers converted before this, `corpus intake qc KEY` lists the table pages not yet read upright.

### A lost minus sign leaves a clean number: `lost_symbols`
In suarez2017z the PDF's text layer gave every minus as `\x03` and ‰ as "%". Marker dropped the code, so 273 isotope values read positive, and the paper passed `intake qc` as ok; only the table judge objected. `repair symbols` proposed 30 repairs, all in running text: a table cell gives it no words to place a sign by. `corpus intake qc` now counts, page by page, the numbers with a code beside them in the PDF and no sign beside them in the markdown (`corpus.lost_symbols`). In a sample of 150 marker papers from 1995 on it flagged 10, among them exponents (10⁻¹⁶ as 1016, he2006a) and coordinates (52°26′ as 5226, hornung2012a). It does not see a symbol given as an ordinary character (‰ as "%"), nor a sign lost between a letter and a number (yr⁻¹). An accent, © or line-end hyphen is not reported.

`corpus repair number-signs` puts such signs back by the numbers: two numbers side by side that the PDF prints with a sign between them, or a number that has the same sign every time the page prints it. Applied with `repair symbols` to 154 papers on 2026-12-26 (about 2,300 signs). What the dry runs taught: a dash set apart from the next number is an empty table cell, never a minus (tykoski2016a, "183 – 470"); a number on the page more often than the PDF prints it is two numbers run together ("1–33" as 133); a sign already there can be hidden from the check (an asterisk is written `\*`, and σ or δ counts as a letter), and is then doubled: after `--apply`, look for two signs side by side. A `TTA...o00` font name belongs to one PDF, so its glyphs cannot go in GLYPHS (yan2003a: read that paper by vision).

### An unreadable character (U+FFFD, �) in the markdown is a symbol the PDF still draws
In recent PLOS and Elsevier papers it is the asterisk that marks autapomorphies in a diagnosis or estimates in a measurement table, and elsewhere a degree sign, `~`, `×`, a `ft` or `ti` ligature, or an accent. `corpus intake qc` flags a paper with even one (`unreadable`; `qc scan` rates garbage by share and does not see so few), and `corpus repair unreadable --key K` restores them: it draws one of each glyph on a contact sheet, you write down what each is, and it fills in every place, matched by the text on both sides. It leaves and lists what it cannot tell apart. Resolve accents by the word, not the glyph (acute, grave and caron look alike at that size), and keep the paper's own spelling (`Tucamán` in averianov2025b). In Elsevier reference lists the mark lands after the word it belongs to: `Gonzalez � Riga` is González Riga. A page where the PDF has more of them than the markdown has lost some in conversion (a table read again by vision has them already). Look around a restored symbol too: in miall2008a the same font gave `o13` for <13 and flattened the exponents. 26 papers restored on 2026-12-25; what is left is scan noise and single words in sinitsa1993a.original, foxstrangways1892y and huene1925z.original.

### Ligature repair: read the dry run for abbreviations, names and other languages
Forms the dry run proposes that must stay as written:
- figure-legend abbreviations: `fco` fibular condyle, `frm` foramen, `sof` suborbital flange, `afn`, `fna`, `Classif.`;
- place names and other languages: the Moroccan `Rif` (not Rift), German `Fach`, `Feld` ("Im Neuenheimer Feld"), the facies code `Fle`, Spanish split by a space or OCR (`ofre ció`, `mam- ´fero`, `í feros`);
- authors and quoted misspellings: `Foresi et al.`, `*Phytosaurus kapfi* [*sic*]`;
- garbled text where no repair is right: `3-5 flm` (µm), `昀椀fth`, `sh<br>rif<br>he`.
Run it twice: the lexicon changes as papers become clean.

### Nature Adv* fonts read fi/fl/en dash as ®/¯/±
Late-1990s/2000s Nature PDFs (e.g. `AdvPS81DB`) have an empty /Differences encoding, so `signi®cant`, `¯ow` and `north±south` come straight from the text layer; `corpus repair symbols` can't fix this, `corpus clean ligature-codes` (`clean_ligature_codes.py`, `--report` to classify first) does. A repair must require at least three ligature glyphs next to letters in the file, because a spacing macron looks identical (`Ky¯ory¯ugaku`); don't lower that threshold without adding a dictionary gate. A real ± has a space on both sides. Files with mostly free-standing ®/¯ have a different defect. Another font family (GSA, Revista Mexicana de Ciencias Geológicas, some Spanish journals) extracts the ligature followed by a space: `defi ned`, `estratigráfi cos`, `Jeff rey`. `corpus clean ligature-spaces` (`clean_ligature_spaces.py`) removes that space where the joined word is one the corpus uses (at least 3 undamaged files) and the first part is not a commoner word on its own; 3,078 joins in 18 files on 2026-11-25.

### Dropped symbol glyphs: restore by (font family, glyph name), never glyph name alone
Subsetted symbol fonts (Elsevier `AdvP4C4E*`, `Universal-*Pi`, `MathematicalPi-*`, `Symbol`) extract °, ′, ″, ±, ×, ≤, ≥, ~, en dashes and accents as C0 control characters; marker drops them: `(79°32′, 19°15′)` -> `(7932, 1915)`, `~200 Ma` -> `200 Ma`. No QC detects it.
`corpus repair symbols --all --apply` reads each font's `/Encoding /Differences`. For control characters it cannot place, `corpus qc control-glyphs --scan` lists every (font, code) pair in the corpus, `--sheet` renders a crop of each, and `--expand READINGS` turns one reading per font into the per-paper map that `corpus repair control_glyphs --map-file` takes. `C##` names are subset-internal: `C21` is a breve in `AdvP4C4E59` and `≥` in `AdvP4C4E74`, and keying on the name alone writes `Rusca Montan≥` throughout a paper. Verify every new mapping against a ~400 dpi crop.
Accents: `corpus repair accents` identifies the base letter by geometry (the mark's box overlaps its own letter by at least half the mark's width, and its neighbours by about nothing). Marker renders a dropped accent three ways (absent, a space, or a wrong stray mark like `Universit ~ aria`), and the code-to-accent mapping is per subset, so each key needs its codes read off crops. It edits each accented word only at the one place where the letters around it on the PDF line match the markdown, never every copy of the word: a paper can print the same word both ways (ramírez-velasco2022a prints 'México' 22 times and 'Mexico' 36), and an earlier version that replaced every occurrence turned 52 'Mexico' into 'México'. To check a paper, MuPDF's text (`fitz`) keeps these accents next to their letter where pdfium moves them, so it gives the accent of each occurrence.
Some fonts also extract a hyphen as "2" (Vertebrata PalAsiatica) or as 鄄 (some Chinese journals); these look like OCR damage but come from the text layer.
Vision OCR and translation both silently correct printed typos ("verterbrés" to "vertébrés" in colin1990a; "2 kg" to "2 km" in yan2005a's translation). The corpus keeps text as printed, so restore the printed form and say so in `conversion.notes`.

### A text layer that is a letter shift: give the fonts their maps, no OCR needed
A text layer such as `,QWUDVSHFLILF YDULDWLRQ` ("Intraspecific variation") is not lost. The fonts are Type0, `/Identity-H`, with no `/ToUnicode`, so extraction returns glyph numbers. Times New Roman and Arial number their glyphs in the Macintosh order: numbers 3 to 97 are the character code minus 29, and accents and symbols follow from 98 (98 Ä, 112 é, 129 ü, 147 ±, 177 en dash). Calibri, Symbol and Wingdings number differently, but such files use only a few codes of each.

Add a `/ToUnicode` map to each such font in a copy (pikepdf: a `beginbfchar` line per glyph number), read every code above 97 off a page crop, and run marker on the copy. A 308-page thesis set down for full vision OCR converted this way in 14 minutes, accents included. Fonts with `/WinAnsiEncoding` in the same file are already right and must be left alone, which is why shifting the extracted text does not work.

Tables printed sideways still come out scrambled. Vision reads of the sparse ones shifted values across blank cells and swapped two headings, and a 20 by 42 character matrix that the judge passed had 79 wrong symbols. With a good text layer, place each value by its printed position instead: sort characters along the row, split where the gap exceeds a character's advance, and assign each value to the nearest column of a full row.

### Dropped asterisks: what they mark, and how they are put back
`AdvP4C4E74` glyph `C3` is the asterisk in Taylor & Francis, Royal Society and Nature papers. It marks autapomorphies in a diagnosis, estimated or incomplete measurements in a table, and corresponding authors. Until 2026-12-24 `corpus repair symbols` listed it as an ORCID logo to skip, so 55 papers read normally with those marks gone ("two autapomorphies (denoted by an asterisk)" and no asterisk). A glyph on a skip list needs a page crop from more than one publisher before it goes there.

The repair writes `\*`, attached to the word the PDF's spacing attaches it to. Where the prose anchors do not meet (table cells, linked references), it compares letters and digits only, on the asterisk's own page, and needs exactly one match. It leaves a cell that already holds a bare `*` alone. It misses a value at the end of a page's last table (the running head follows it in the text layer), several values that marker put in one cell with `<br>`, and the "Corresponding author" footnote when marker moved it: check those against the page. Quote folding ignores `*` and backslashes, so stored extractions do not go stale.

### Dropped symbols that marker wrote as a hyphen: `corpus repair symbols`
`corpus repair symbols` restores glyphs a text layer drops as control characters, matching the text around each one. Marker does not always drop them: in 140 papers it wrote a hyphen in the glyph's place ("77 - 2 Ma" for 77 ± 2, "Copyright: - 2012" for ©, "104–116-" for °, "-3-m-thick" for ~3-m-thick, "36-1 mm" for 36·1), so the two anchors never met and the glyph counted as unmatched. The repair now replaces a hyphen that sits exactly between the anchors, matched once at a width of 20, 14 or 10 characters (2026-11-30: 428 restored corpus-wide, each kind sampled and read). Bullets are left alone, because marker writes "•" as the "- " of a markdown list item, and so are en dashes set as hyphens.

A volume stitched from several articles can hold several subsets of one symbol font, and each subset numbers its glyphs in its own /Differences array. GTS 2012 (`gradstein2012a`) has four subsets of `AdvP4C4E74`: code 2 is C14 (°) in one and C6 (±) in another. Text extraction names a span's font without its subset tag, so the repair used to take the first subset that had the code and turned 130 ± signs into ° ("66.0 Ma (° 0.1)"). It now considers only the subsets on the glyph's own page (`page_font_bases`), and leaves a glyph unnamed when two subsets on one page disagree (2026-12-01). A survey of every marker conversion found no other paper with conflicting subsets of a mapped font.

### Symbols that extract as letters: `corpus repair symbol_letters`
Publisher symbol ("Pi") fonts often claim WinAnsiEncoding with no /Differences or ToUnicode, and their embedded glyph names are the keyboard slots ("N", "asterisk", "eight"), so the text layer hands back a plausible wrong character and nothing looks dropped: ">" as "N" (muir2020a: "N40 Ma"), "~" as "\*" (fanti2009a: "\*1300 m"), "°" as "8" ("N758E"), "±" as an en dash (wainman2018b: "168.07 – 0.07 Ma"), "=" as "¼" (Elsevier `AdvP4C4E74`, 139 papers: "MSWD ¼ 0.2"), "+" as "þ", "′" as "0", "µ" as "m", "×" as "3" or "´". Found by checking quotations against page images, 2026-11-25.
Glyph names cannot identify these, so the census compared shapes: for every font that sets no word in a paper, each character's rendered glyph was matched against reference symbols (ink trimmed to 32×32, plus ink height, width and baseline offset relative to the font size), and a pair was kept where the glyph matched a symbol better than itself in every sampled instance. Each kept (font family, character) pair was then read off a rendered crop in context; that table is `TABLE` in `src/corpus/repair/symbol_letters.py`. The repair replaces a character only where the markdown holds it between the same neighbours as the PDF, compared without whitespace, table pipes, emphasis or escapes (marker puts numbers in table cells and escapes "*"), and only in a font that sets no word in that PDF. It runs in `corpus repair all`, so new intakes get it. Glyphs that read as an en dash are the dash repair's, and the census's other big hits were curly quotes against straight ones and en dashes against "_": not faults. A pair added from one paper must be dry-run over every marker conversion before it is kept, because the table has no context: the University of Chicago Press fonts in richmond2020a gave Φ, δ, °, −, <, + and 2Θ's Θ, all confirmed on crops, but the same paper's decimal point (`AdvP4C4E51` ":") is the author separator in Springer bylines ("Canale · Scanferla"), so that one is left unmapped (2026-11-28; yan2007a's and vanitterbeeck2004a's decimals still read ":").
Not in the table, so check by eye: a new hashed font name (`AdvTT…`, `AdvOT…`, `AdvPS…` are per typeset job) and any glyph whose crop was ambiguous at thumbnail size (`AdvPS480274` "B" is an open circle). `AdvP4C4E74`'s "0" doubled is a double prime, and the repair folds two into "″". Its `C24` tilde, which `corpus repair symbols` knows, can reach the markdown as a hyphen ("between -116 and 96 Ma", roberts2010a), where neither repair sees anything to fix.

**The census is now a command: `corpus qc font-glyphs`** (2026-12-26). The November result was kept only as a table, so any pair outside it passed unseen: `AdvP7DA6` had "5" for = in the table but not "2" for −, "," for < or "." for >, and "69.1 +/− 0.3 Ma" read "69.1+/20.3 Ma". The command measures the ink in each character's own box (shape, height, width, place on the line) for every font that sets no word, and reports a pair whose drawing is a symbol's and not the claimed character's, unless it is in `TABLE` or `REVIEWED`. Run blind on 2,659 marker papers it found 1,176 of the 1,206 pairs already in the table (98%); most of the misses are ©. Limits: a wrong character inside a font that also sets words is not looked at; turned text and fonts that are not embedded are listed as "no shape to compare"; it cannot see a glyph the text layer dropped.
- A glyph drawn as a minus is also a range dash ("350–400 m") and a hyphen ("mud-trapped"); `dash_in_context` decides from the neighbours and their size.
- Characters are placed in the page's MediaBox, rendering starts at its CropBox: on a trimmed page a crop taken without subtracting the CropBox origin shows the wrong spot (hill2003a, zhu2010a). `corpus.pdf.text`'s `render_png` still has this offset.

Greek letters in isotope notation go the same way, and the census missed them because a "d" before "13C" is a plausible letter: `AdvP3F4C13` (the font whose "m" is µ) sets δ as "d" and Δ as "D", so a stable-isotope paper reads "d13C" and "d18O" throughout (Ludvigson et al. 2015: 212 of them, plus 17 Δ; 2026-12-14). Both pairs are now in the table. Marker can split the glyph from its digits (`<sup>d</sup>18O`), and those the repair cannot place; fix them by hand on the pages the font is used, and leave the reference list alone, where a cited title's "d13C" is set in the text font and printed as a d. After a stable-isotope paper's intake, grep for `d13C`/`d18O` and render one.

### Early-2000s fonts can read ± as a digit: "155 6 1 Ma", "124.670.25 Ma"
In a 2001 GSA Bulletin PDF ± extracts as "6" (155 ± 1 as "155 6 1"), and in a 2003 Blackwell PDF as "7" with no spaces (125.2 ± 0.9 as "125.270.9"), where fi, ff and the en dash are wrong too ("¢", "¡", "^"). The result can look like a clean number. Before running marker on a dating paper of that age, look at the characters around "Ma" in the text layer; if they are wrong, use vision OCR and check its dates against the layer, reading the digit as ±.

### Marker files a paragraph that crosses a page break under the page it ends on
A paragraph that starts at the foot of page N-1 and runs onto page N sits wholly under page N's marker in marker's output, so its opening lines cite one page too late (kacemi2026a: the El Bayadh paragraph, printed on p. 18, under 19). A census on 2026-11-25 found it in about 1,600 of 2,310 marker papers; vremir2014a happened to have none, which made it look like a one-off. Vision OCR reads one page at a time and already splits such paragraphs at the break. `corpus repair page-breaks` (`scripts/repair_page_breaks.py`) does the same for marker output, from the PDF's text layer: it splits after the longest run of whole words page N-1 holds, if the rest opens page N, and leaves anything else (headings, tables, openings found on several pages) alone. A translated paper is split in `.original.md` and the translation follows by sentence count. Run it after marker on every intake; `--report` writes each change (key, page, the text moved to the page before) for auditing citations by page. Not handled: captions, footnotes and affiliations marker reads out of order further down a page (about 1,000 paragraphs in the census), and floats placed several pages away.

### Locality coordinates lose °/′/″ three ways; only the rendered page tells which
No QC catches a damaged coordinate, because it reads as a clean number.
1. Substitution: subsetted symbol fonts reuse digit glyph names for °/′/″, and `/Differences` corroborates the lie (`AdvP7DA6` prime = `/nine`, `AdvPi1` degree = `/eight`). `25°28′15″N` becomes `258 28<sup>0</sup> 15<sup>00</sup> N`. Recurring: `AdvP4C4E74 '0'` = ′ (doubled = ″), `AdvPi1 '8'` = °, `ESSTIX-Four '(' '#'` = ° ′.
2. Dropped primes: marker keeps ° (as `◦`) but drops ′ and ″ from maths fonts (`MTSY`). The PDF text layer still has them; diff against it instead of re-OCRing.
3. Scan OCR reading ° as `0`, `'`, `"`, `?`, `•` or the word `go`.
To find candidates, look for a character in a coordinate whose font differs from the run's dominant font, and render a 400-dpi crop: `corpus qc symbol-glyphs --key K --crops DIR` does both. To find coordinates, require a latitude and a longitude token together (one hemisphere letter alone gives about ten times the hits). Some papers print no degree sign at all: the markdown is faithful, leave it. `corpus clean coordinates --audit` lists suspect coordinates; record each verified reading as a before/after pair in `repairs/coordinate_glyphs.json` (`{key: [[before, after]]}`) and apply them with `corpus clean coordinates --apply`, which skips a pair that does not match exactly once.

### Elsevier transposed/spacing accents: fix mechanically, never by vision
Older Elsevier text layers encode accents as base + spacing glyph (`Neuque´n`, `Rı´o`, `Man˜ero`), sometimes with no composed accent in the whole file. The mark can precede or follow its base (`Mus´eum`, `S˜ao`), so a repair must decide by which letter can legally carry the mark, then by the file's own majority: `corpus clean transposed-accents` (`clean_transposed_accents.py`; `--audit` lists the word changes corpus-wide, `--fix-miscomposed` repairs `Rodŕıguez`-style damage from treating every mark as following its letter). For marks that only ever follow their letter (`Osmo´lska`, `Lu¨`), `corpus clean diacritics` (`clean_diacritics.py`) folds them and refuses a whole file where `~` and `^` are misread letters of a rough scan (`--list-flagged`). Guards: ASCII `~`/`^` are prose ("~150 km"), backticks are code fences, coordinate minutes (`38°55´S`) need no letter before. Fixing accents can push langdetect over the translation threshold on English papers: check function-word counts and record `translate_skip` with a note.

### ASCII-looking OCR garbage: `corpus qc garbage`
Bad scan OCR emits plausible ASCII (`agili8`, `Ankylo8aurus`, `'1'he` for The), which the PUA/U+FFFD scan cannot see. `corpus qc garbage` scores digits fused into words and 19th-century scan signatures per 1000 tokens (flag: 3 and 1.5), and with `--near-miss` letter misreads with no digit (`Ornlthlschia`). It only nominates: anatomical labels such as `Cv1` and proper names score too, so read the printed tokens before re-OCRing.

### CID-garbage detector: short letter runs >45% AND letter fraction <55%
Broken font CID mapping replaces body text with plausible ASCII gibberish. `qc_scan.py` (fires on PUA/U+FFFD only) and `intake_qc.py` (bytes/page) both miss it. Detector: strip `<br>` and URLs; short-run fraction = runs of `[A-Za-z]` with length ≤2 over all runs, flag if >45%; letter fraction = letters/chars, flag if <55%; skip files >2% CJK. Token density is the wrong metric (most of its hits are tables and reference lists). For scale: a garbled file scored 72.8% / 8.8%, the same file after vision 24.9% / 74.4%, against a corpus median of 21.6% / 73.8%.
Triage a hit with word recall: take every 8+-letter word in the PDF text layer and count how many appear in the markdown. Recall near 4% means the prose is destroyed (re-convert); near 96% means the prose is intact and only tables are shredded (leave it). Table explosion shreds tables but keeps sentences; CID garbage destroys prose. Check recall before telling anyone a file blocks work.
Recall checks prose only. If the answer lives in a figure or chart on an image-only page, the PDF is the source regardless of the markdown score.
A zero count for a word in the paper's own title is the human-visible tell.

### Spaces marker leaves at line breaks in Chinese and Japanese text
Marker joins a CJK paragraph's lines with a space, so a born-digital Chinese paper reads "上白垩统分为 左云组", "鲜 被关注" (xi2021a: about 1,000 in one file). `corpus clean cjk-spaces` (`clean_cjk_spaces.py`) removes a space only where the PDF's text layer has the same six CJK characters either side, once, with nothing or a line break between them; a space the PDF prints (between two names, after an affiliation) stays. 3,747 removed in 23 files on 2026-11-26; about as many kept, mostly where the layer's characters differ from the markdown's.

### Fullwidth Latin in Chinese journals: finding affected files
CLAUDE.md covers the cause and fix (vision re-OCR). To find cases corpus-wide, a "long space-free run" scan gives hundreds of false positives (`infrapostzygapophyseal`, `Naturwissenschaftliche`). Require ≥50 co-occurring CJK characters and runs ≥30 characters (real long words cap near 22). To check a text layer, NFKC-normalise first or count characters in U+FF01-FF5E. After repair, only fullwidth punctuation should remain. Re-OCR can newly surface a translation candidate.

## Reading PDFs with pypdfium2 (`corpus.pdf.text`)

Scripts read PDFs through `corpus.pdf.text` (`PDF_BACKEND=pdfium`, the default; `pymupdf` is selectable for comparison), write image-only PDFs through `corpus.pdf.build` (img2pdf + pikepdf), and copy pages with pypdfium2's `import_pages`. What a script author needs to know about pdfium:

- **Character boxes and sizes.** Use the *loose* box (`FPDFText_GetLooseCharBox`: font ascent to descent, advance width); the default `GetCharBox` hugs the ink. `FPDFText_GetFontSize` is the size before the text matrix (often 1.0): multiply by the matrix scale. Type 3 glyphs have a near-zero loose box; the helper falls back to the ink box.
- **Reading order around accents.** pdfium does not keep separately drawn accent glyphs next to their letter: it collects them elsewhere (another line, with generated spaces around them) and starts a new line at the font change ("Prieto-M\x01" / "arquez"). Anything that reads the mark from text order breaks. The helper moves spacing marks back over their letter and drops generated line breaks between glyphs that touch on one visual line; find a mark's letter by geometry (overlap at least half the mark's width).
- **Spaces.** pdfium's spaces are generated (inferred from gaps) and take the font of the text before them; they can sit between two touching letters where a foreign glyph was in text order. Font tallies and word building should ignore spaces.
- **Font names.** pdfium gives them in full (`Universal-GreekwithMathPi`), and none for Type 3 fonts. `FPDFFont_GetFontName` returns the substituted system font (Arial for Helvetica): use per-character `FPDFText_GetFontInfo`.
- **Ligatures.** pdfium expands ﬁ/ﬂ into separate letters.
- **Unmapped characters.** pdfium returns code 0; the helper reports U+FFFD.
- **Page lines.** pdfium keeps a page number and running head on the same visual line together.
- **Font /Differences tables** are read with pikepdf (`corpus.pdf.text.font_differences`). Pages inherit `/Resources` from the page tree (`Page.resources` follows it); never de-duplicate direct pikepdf objects by `id()`, which repeats. `/Differences` can be stored as a separate indirect object, which a regex over the raw PDF misses.
- **Stitched page size.** `corpus.pdf.build` uses an image's DPI, else 96; it uses 72 DPI for every JP2 and for declared DPI below 10. JPEG and JP2 data go in byte for byte.
- **Image extraction.** pdfium decodes 1-bit fax scans to RGB; `pdf_images.py` writes them back at the source depth (1-bit PNG). Files are named `p{page}-i{n}`, since pdfium has no object numbers.

### Superscript reference calls: what `corpus repair fused_calls` refuses
Raised digits that are not calls must stay as written. The script measures "raised" on horizontal lines only (rotated table headers make subscripts look raised), compares the call's baseline with the last glyph of the word before it (a span can open on a raised character, "Z. FOREMAN2"; a lower glyph elsewhere on the line, such as a symbol-font "=", must not count), requires the call to start past the word's middle (a kerned hair space can overlap "Hattori1,2"), merges a call split over touching small spans, and refuses:
- chemical formulas and ions (CO2, SiO2, Ca2+, a charge sign after the digits);
- exponents (no call starts with 0 or precedes a decimal point: "body mass<sup>0</sup>.75");
- isotope mass numbers ("Ar40/Ar39", "87Sr/86Sr", "Nd143": an element symbol with a number in its mass range, 1.8–2.7 × Z);
- anything next to a slash or hyphened to a word (specimen "BENC32/2–0001", land-survey "SE1/4").
A PDF word must match a whole markdown token that ends the call, so "deinonychosaurs6,11" is never cut to "<sup>6</sup>,11". Matching has fallbacks for how pdfium's text differs from marker's: two or three letter runs joined (kerned capitals), accent marks removed ("Ro´gers"), missing word spaces ("andFernandoEscaso"), and the call with the markdown's spaces or only its first group. Applied edits only add `<sup>` tags, so stripping them must give the old text exactly. Known misses: units whose minus extracts as "2" ("km3 yr21"), superior-figure glyphs set on the body baseline, and author names in rotated text.

## Scan OCR damage

### Two OCRs disagree on a digit: render the page, don't vote
Both can be wrong on the same glyph, and overall text-layer quality says nothing about a given token. Vision can read 330 and an archive text layer 550 where the page reads 350 (old faces cut 5 with a flat top bar and 3 with a rounded bowl; on soft scans they converge); an otherwise-garbage text layer can be right where vision is wrong.
Render the number at 14-16× on a tight clip beside an undisputed digit from the same page, stacking all disputed crops into one strip; for a quick look, `d[PAGE-1].render(scale=4).to_pil().crop(...)` and Read the PNG. Narrow the question first ("is the fourth tooth V235?") so one page can answer it, and leave room for an answer outside your hypotheses. Record the repair where a re-conversion will not lose it; for a translated key, write the rule to match both source-language and translated wording (the chain is convert -> repair -> translate).

### One letter pair can fail 100% on an otherwise clean scan; repair it in place
A scan can read cleanly except for one capital pair: "Turney Ranch Formation" wrong every time in many different misreads (`Tlirney`, `Turaey`, `T\irney`, `TVirney`, `Tbrney`), so the name is invisible to search.
Test: count how often the proper noun is right in the same file. Zero correct plus several different spellings means one glyph pair failed. Check the same pair elsewhere in the file, confirm the damage is in the PDF text layer, then repair the enumerated variants with a context-gated regex (`\S+(?=\s+Ranch)`) rather than re-OCRing (vision on a clean scan risks fabrication). Do not sweep the corpus on the misread strings: "irney" also matches the surname "Birney".

### Scan OCR reads lowercase l as "/"
Some scans (paleoarchive.com Uppsala Bulletin) give `Euhe/opus`, `Te/eosaurus`, `Pa/aeontol.`, `Vertebrata Pa/Asiatica` dozens of times in a file. This passes every QC gate but breaks FTS. Detect per key: `grep -oE '[A-Za-z][A-Za-z.]*/[A-Za-z][A-Za-z.]*' | sort | uniq -c`; read the token list, allowlist real slashes (`and/or`, `kg/day`, `Jinlingshen/Yewangzhuang`, specimen numbers like `MPC-D 100/764`), replace the rest, and loop (two faults per word need two passes). Not `scripts/clean_despace.py` (it only removes spaces, and false-positives on German: `und am`→`undam`). Sibling misreads in the same scans: `MA TEER`, `Mclntosh`, `Vol. Il`→`Vol. 11`, accession stamps over the title line (restore the title from the citation).

### Old USGS Professional Paper scans misread capital R as E, K or B
In mid-century USGS Professional Paper scans 11–25% of "Ripley" can read as Eipley/Kipley/Bipley (plus Eiver, Eidge, Kecent). Lowercase r is fine and the prose is otherwise clean, so marker plus a whole-word repair beats vision. Find candidates by listing E/K/B-initial non-dictionary words that become words with R; read them in context first (Keownville and "Key and Biddle" are real). Check the unit name's count before and after.

### Foreign scan with clean prose but garbled structure: hand-clean, then translate
On rough pre-WWII foreign scans (e.g. German Palaeontographica) marker can give clean running prose with thousands of umlauts while the contents, captions and notation are garbled: ° read as trailing `0` (`45-500` for 45-50°), ½ as `l/,`, specimen numbers split (`dd 11 1`), captions interleaved into prose.
Such a paper can evade `qc_languages.py` (langdetect returns unknown), so "no language flag" does not mean English: count diacritics directly (`re.findall(r'[äöüßÄÖÜ]', md)`).
Fix: conservative cleanup of named artifact classes only (rebuild the contents, ° in angle contexts, fractions, specimen-number spacing, de-interleave captions; never touch prose, leave ambiguous cases), then `convert_translate.py`. This is cheaper than vision re-OCR of prose that is already clean. The user prefers a QC checkpoint before translating rough scans.

### German *gesperrt*: two different failures
German journals (Neues Jahrbuch, Palaeontographica, ZDGG) letterspace the systematic labels (`H o l o t y p e :`). (1) Bad scan OCR garbles letters and spacing (`Hoi 0 t y p e`, `o`->`0`): vision re-OCR fixes the letters. (2) The spacing is real typography, which vision reproduces faithfully: rejoin it afterwards with `corpus clean gesperrt --key K` (`clean_gesperrt.py`: space-deleting, all-or-nothing, dictionary-segmented), then normalise `^Label\s+:` to `^Label:`. `clean_despace.py` cannot help, since every token is a single letter.
A dictionary-gated rejoin mis-segments letterspaced species epithets into common words: `p r o r i g e r` -> `pro rig er` (should be *proriger*). Letterspacing is how 19th-century journals set new names, so the damage lands on the most important words and nothing flags it. Read the dry-run list; a rejoin into 2-3 short common words is the tell. Fix taxon names by hand, and check first whether vision already de-letterspaced the text.
Vision also writes a letterspaced phrase with one space everywhere, so the gaps between its words are lost (`D i e s e r F u n d p u n k t i s t`), and the cleaner then skips the run or splits it wrongly ("Be merk un gen" for Bemerkungen; Lange 1914: 34 proposed, all to be refused, 120 skipped). In a monograph the runs are a short list (section labels, a few names, a dozen sentences): collapse each run, count the distinct results, and supply the word gaps for the multi-word ones by hand.
Better, ask for the gaps up front: with "write letterspaced words with their letters spaced and keep a double space between letterspaced words" in `--extra-context`, Dietrich 1914 came back with 248 of 253 runs separable (collapse single spaces, turn the double ones into word gaps, then fold the leftover double spaces). The same context line "transcribe exactly as printed, including misprints; do not modernise or correct" did not stop the read correcting the print's misprints ("Genetivendigung", "besetzes"); only the comparison with another OCR caught them.

### clean_despace.py guard details
Beyond the CLAUDE.md description: `--apply` writes a `.despace.bak` before the atomic write. Guards block false merges across abbreviations ("see p."), units ("5 m in"), initials, split proper nouns ("the N odosauridae"), and three-token ambiguity ("for th e" → "for the", not "forth e"). A deny set plus a length gate of ≥5 characters (or a safe-short list) stops short words left over from line breaks. Splits where both halves are real words ("for amen" for "foramen") are left alone.

### Italic z with a descender reads as x
In the italic of early-1900s German antiqua (Gustav Fischer, Jena), z has a descending tail and looks like x at normal resolution. Vision and the scan's own OCR can both read *polyzelus* as "polyxelus", so agreement between the two proves nothing here. Settle it by cropping every occurrence at scale 6-10 using the text layer's character boxes and comparing the glyphs side by side; then fix the vision cache and the markdown together, before translating. Expect it in italic species names containing z (*polyzelus*, *zitteli*, *franzi*).

## Vision OCR

### A Chinese or Japanese paper is transcribed first, then translated: never OCR'd into English
`convert_vision.py` has two prompts, `verbatim-v1` (the default) and `translate-v1` (`--translate`), named in `conversion.notes` of every vision conversion. The second leaves no original to check against, and names suffer: one batch spelled 辛格庄组 (Xingezhuang Formation) four ways in English, twice as a different place. Until 2026-12-26 any flag reason containing "CJK" chose it silently, including the one `qc_scan.py --apply` writes. A key whose notes say `prompt=translate-v1` has English only: don't cite a unit or place name from it without the page image. To redo one, run `convert_vision.py --key K` (the prompt is part of the cache key, so the pages are read afresh), check, then `convert_translate.py --key K`.

### Vision fabricates plausible tokens and normalises spellings
On poor scans Sonnet sometimes writes a name carried over from nearby context instead of `[ILLEGIBLE]` (a heading for one species came out as a different, related binomial). Clean scans also misread epithets while specimen numbers are right. Checks: verify headings, the genus each page describes, and specimen numbers against a render at scale ≥5; grep a new binomial against the corpus (`grep -rho 'sinojap[ao]norum' markdown/*.md | sort | uniq -c`). Fix both `markdown/{key}.md` and the page's cache JSON, or the next cache hit restores the error. When a translated key has a wrong name, diff `.original.md` against the vision cache before blaming the translator.
Vision also "corrects" historical spellings to modern forms (Trionycididae → Trionygidae, Cheloniadae → Cheloniidae in an 1850 work) and normalises wording ("dinosaurian" → "dinosaur"). Where original spellings matter (nomenclature, synonymy lists, pre-1900 works), compare the set of capitalised names in the vision text with the set in the text layer and read every mismatch on the image.

### A vision read can start at a title halfway down the page
zan2005a p. 10 prints the end of the Chinese text, then the title of the English summary. The read of April 2026 began at the title: the comparison, conclusion and acknowledgments were gone, and nothing showed it, since a scan has no text layer to compare with and the page looked whole. The prompt asks only for running heads and page numbers to be left out. `intake qc` flags such joins as `skipped_top` (`corpus.page_joins`, 2026-12-28): the page before stops mid-sentence and this one opens with a heading. Over 1,717 vision papers it named 56 pages in 48. The tops of all were looked at: three had lost text (suarez-gonzalez2013a p. 7 and wu2013a p. 3, since repaired, and johnston1859a p. 7, not part of its paper), one had its heading set above the text it follows (hattin1982a p. 68), and nearly all the rest open with a figure, a table, a list or a new chapter, or keep the running head as a heading. It cannot see text lost from the middle or the foot of a page.

### A born-digital CJK text layer is a full control for vision OCR
Where marker keeps only the tables of a Chinese paper, vision is the conversion, but the born-digital text layer is still correct. `scripts/qc_textlayer.py` aligns them; on CJK pages it finds substitutions that change the anatomy (锄骨 vomer→颧骨 jugal, 肱骨 humerus→胫骨 tibia, 粗短 stout→细短 slender), formation names and author surnames, and eye-skips between repeated phrases that drop a sentence and print another twice. `scripts/repair_cjk.py` proposes the corrections, including a dash printed between two characters (中—晚期) read as 一 'one'. Apply small edits only where the context matches exactly, fix table cells by hand (cell order differs between the two), then re-translate. Reject layer typos (广范), variant forms (緑, 內), running heads, broken-font glyphs (鄄; 方方土 for 坤); 足庶 for 蹠, metatarsal, where vision reads 趾 'digit' instead and turns metatarsal tables into phalanx tables, so write 蹠 by hand and pairs aligned against different sentences or table cells. Some layers are no control at all: ciphered fonts (digits come out as `$"%`) mean checking on the image.
`qc_textlayer.py` does not report one- or two-character drops or lost signs. Nor does it report changed citation numbers: vision altered four on two pages of wang2016c ([15] to [19], [22] to [23], [2] to [3], [7-8] to [7-9]), so compare the bracketed numbers of each page with the layer. Vision read ">140 Ma" as "140 Ma" where a CNKI watermark crossed the line (wu2010b p. 4), and the translation made it "about 140 Ma". On a paper with dates, also compare the `<`, `>`, `±` and `~` signs of each page with the NFKC-normalised layer before translating. Nor does it report a passage put in the wrong place: on a two-column page with a heading partway down (xu2010f p. 2) vision set the top of the right column before the heading, cutting a sentence in two. Read each such page in order beside its image.
With no text layer at all (an image-only Chinese scan), count the two-character bone terms ending in 骨 across the file and read the rare ones on the image. A misread is usually a rarer variant of a term the same file prints many times: Zhang 1988 had 颞骨 'temporal' for 颧骨 jugal (printed 12 times elsewhere) in the abbreviation list, and 上颞骨 for 上隅骨 surangular. A rare form used the same way on several pages (腭骨 beside 颚骨, 蹠骨 beside 跖骨, 颊板骨) is usually the printer's own usage; check one instance on the image and keep it.
The same audit finds pages vision returned empty or cut short in any language: look for cache pages with `output_tokens` under ~50 on a page whose text layer is long. Correlation-chart pages get only a description from the general prompt; transcribe those in vertical strips at high resolution with a chart prompt and label the result.

### Verify vision OCR against the garbled text layer's number multiset
Bad OCR mangles letters far more than digits, so the text layer you are replacing is still a control. Extract the catalogue-number pattern (tune the regex to the series) from the raw text layer and from the vision markdown and diff the Counters: text-layer-only = dropped content; vision-only = fabrication or a caption the layer shredded (look at the page).

### Short eye-skips fall under `qc_textlayer.py`'s 8-word drop threshold: look for the join
On a scan whose OCR layer is noisy, `qc_textlayer.py` only reports runs of 8 or more layer words missing from the vision page, and a shorter skip between two repeated phrases passes. Zils et al. 1995, p. 26 (2026-12-15): the print has "Sedimentmaterial aus den Mittleren und Oberen Saurierschichten, welche noch aus den Beständen der Grabung 1909-1913 stammt"; the read jumped from the first "aus den" to the second and lost the beds the material came from. Looser n-gram checks drown in the layer's own hyphen splits and misspellings (hundreds of hits on 14 papers). What finds a skip is its join: for each pair of positions a < b in the layer's word list (per page, line-end hyphens joined), flag where the vision page has the four words L[a-1] L[a] L[b] L[b+1] in a row while no three consecutive words of the stretch between them occur in the vision page. On 576 pages this gave about 150 hits, nearly all table cells read in another order, maps, running heads and download stamps, and the one real skip. Read the prose hits on the page.

### Image-only scan with no text layer: diff vision against tesseract word counts to find eye-skips
When there is no text layer to use as a control, make one: render each page at scale 3, run `tesseract page.png - --psm 1`, and diff `Counter`s of `[A-Za-zÀ-ÿ]{5,}|\b\d{2,5}\b` per page (join `-\n` first). Tesseract-only words that are real words, not its own misreads, mark text vision dropped; vision-only words are mostly its `[FIGURE: …]` descriptions and restored diacritics. A spot-check of the taxon pages can pass while vision has skipped between repeated strings: one citation attached to the wrong genus, a 40-word passage with a measurement lost between two identical "et al., this volume" references. A vision-only specimen number is not proof of fabrication (it may be printed two lines below tesseract's nearby sentence); read the page before deleting.

### A second model's reading is a cheap check, not an answer
Re-reading pages with a newer model and diffing the two readings page by page finds misreads: the newer one can fix systematic i/l errors in taxon names (*Lufengla*, *Yunnanla*, *Dinnetherlum*, *Bienotheroldes*) and introduce errors of its own that only the page image and tesseract settle ("Sues, 1986a" read as "Sues, 1985"; "Olson" pulled to "Olsen" by a misprint in the heading above it). Where the two disagree, the newer reading is not automatically right.

### Content-filter recovery: `corpus convert recover`, cut only on whitespace
`corpus convert recover --key K --page N` (`scripts/convert_recover.py`), then the same with `--apply`. It tries the intact page, then cuts only where there is no text: a two-column page at its gutter (a band is full-width only where ink crosses the gutter), and any region that still blocks at the blank row nearest its middle, to depth 5. Pieces never overlap, so nothing is stitched or duplicated. It accepts a page that is still a `[VISION OCR FAILED ...]` line, so it is the first and only recovery step. The first run saves a candidate and prints measurements only, never page text; `--apply` writes the page and a cache entry so a later `convert vision` run reuses it.
- Blocks are reproducible per page and on every model tried; adding "this is a peer-reviewed scientific paper" to the prompt does not help. The pieces pass.
- Single-column pages: pass `--columns 1`; it reads them from pieces cut on blank rows, and word counts come within 1-2% of the text layer.
- A strip holding only a running head or white space comes back as a remark about the image ("No body text is visible in this fragment…"), or as the model's reasoning (`<think>The image is essentially blank…</think>`). The script drops both; grep any hand-run piece for "fragment".
- A cut between pieces can leave a sentence split across two paragraphs when the second piece starts with a capital or a bracket ("in the Middle" / "Jurassic of China"); join those when you see them.
- Known limit: ink that crosses the gutter partway down (a figure edge, a stray mark) starts a full-width band there, which cuts both columns and yields left-top, right-top, left-bottom, right-bottom, so a right-column block can land inside the left column. Fix those by hand. The order score below catches a large swap; a swap of a few lines can fall inside its 0.03 tolerance. A rule keeping a band full-width only if its ink reaches well into both columns would also split full-width figure captions whose word gaps stop the reach.
- If recovering by hand instead, save a synthetic cache entry at `.runtime/cache/vision/{key}/page-NNNN.json`, or the next `convert_vision.py` run re-blocks and overwrites the recovered text with a FAILED marker.
- It also re-reads pages that are not blocked: any page with a cache entry, such as one recovered earlier by overlapping bands or stitched halves, whose left-column lines end in the right column's first letters ("Be-h", "o", "sh") and whose passages and headings come twice. A page of the Paul 2024 field guide lost "new group labels were found necessary and are coined and" that way, and its 18 such pages came back whole when read again (2026-12-18). Compare the old and new reads before `--apply`: what the old one has and the new lacks should be stray letters, doubled passages, running heads and descriptions of blank bands, nothing else.
- Until 2026-12-18 `--apply` printed "applied" and rewrote the cache entry even when the markdown write was refused, leaving the cache and the markdown disagreeing; it refused when an old read started with blank lines, which the new read replaced and so joined the page's text to its marker. It now keeps the old read's surrounding white space and writes the cache only after the markdown.

Score a candidate against the PDF text layer, or tesseract where there is none, with two numbers on 4+-letter words: recall (multiset overlap / reference words) and in-order coverage (`SequenceMatcher` matching blocks / reference words). A correctly ordered page has in-order equal to recall; pages with paragraphs out of order score 0.54–0.82 in-order against 0.85–1.00 recall. Word count over reference above about 1.1 means duplication. A repeated-substring test alone misses out-of-order text, and two acknowledgements or reference headings are not a defect by themselves (a page can hold both); check their order.

### Map recovered pages by the cache string, not by splitting on `---`
Page text can contain its own `---` rule, so splitting `markdown/{key}.md` on `"\n\n---\n\n"` gives more segments than pages and shifts every index; a check then runs on the wrong text and reports clean. Locate each page by its cache JSON `markdown` value, `assert md.count(t) == 1`, splice back by value with `md.replace(t, cleaned)`, and rewrite the cache entry. Sanity-check first: segment count against PDF page count.

### convert_vision.py silently skips already-vision keys
Without `--key`, `select_backlog()` excludes keys whose `conversion.tool` is already `claude-vision` even when `vision_ocr_needed=True`. For a replacement re-OCR (new PDF, or after `/extract-pages`), pass `--key K` explicitly, and check the "Vision-OCR candidates: N" count against the keys you expected. Clear `.runtime/cache/vision/{key}/` first (or pass `--force`), since the cache key does not include page content.

### Appending pages to an already-converted key: append at the END
If the existing pages are cached and the new pages are appended at the end of the PDF, merge the PDFs (`scripts/pdf_append_pages.py`) and run plain `convert_vision.py --key {key}`: pages 1..N cache-hit and only the new ones cost anything. Inserting pages in the middle shifts every later index and invalidates the cache.
Do not use `--pages` for this: the script builds the markdown from only the selected pages and atomically overwrites `markdown/{key}.md`, so `--pages 85-89` would replace an 84-page conversion with 5 pages. Read a script's write site before trusting a scoping flag to be additive.
For a translated key, the new chunk must also be appended to `{key}.original.md` and translated separately into `{key}.md`. Update `acquisition.pdf_extract_pages` to the combined range (e.g. `"58-92, 145-147"`).

### Rebuilding markdown from the page cache reverts cleanup
Regenerating markdown from the raw per-page cache reverts `clean_frontmatter.py` and `clean_running_heads.py`. Run those last, after the final rebuild, and check for `markdown/{key}.original.md` before rebuilding a translated key. `clean_running_heads.py` is unusable on index-heavy books (it wants to cut thousands of index lines); remove real running heads by hand there.

### Conference posters: hand-repair after `scripts/convert_poster.py`
Always `--dry-run` first to check the tiling plan and DOWNSCALED flags. If only the two outer margins are detected as gutters, the title banner is masking them (`--top-frac`, default 0.08). Two artifacts always need hand repair: the title fragments across title tiles and must be reassembled from the pieces, and a heading in a row-overlap band is transcribed twice (`sort file | uniq -d` finds it). Verify against the rendered image. Key posters as `{author}{year}z`.

### Vision adds series digits to Chinese unit symbols
Chinese stratigraphy papers print formation symbols as K or J with a subscript letter only, e.g. 茅店组(K<sub>m</sub>), 周田组(K<sub>z</sub>). Vision OCR "normalises" them to series-digit forms (K₂m, K₁l) and reads a subscript z as 2 (K₂), which turns a lithostratigraphic symbol into an age claim the paper doesn't make. In these papers, check every unit symbol against the page and write subscript letters as `<sub>`, since Unicode has no subscript z. Genus names in the same papers can lose a syllable (Pseudococypris read as Pseudocypris).

### Model choice: Sonnet for OCR and all translation; Haiku is not used
Every vision and translation script defaults to Sonnet via `corpus.models`. Haiku fabricates far more in vision OCR (Liassico → "Giassico", which the translator then turned into "Upper Jurassic"; one binomial spelled eight ways in one paper). Haiku 5.5 misreads less but still misreads genus names and collection prefixes (*Beishanlong* as "Beishanglong", JLUM as "ILUM") and "corrects" printed spellings (*Brachyosaurus* → *Brachiosaurus*, "correllation" → "correlation"). In European translation Haiku 5.5 can return a chunk mostly untranslated with `end_turn` and a length ratio near 1, so no guard fires; detect that with a function-word count per paragraph (`und|der|die|das|wurde|von|nicht|mit|ein`, five or more), not the length ratio. In CJK translation it renders Chinese genus names wrongly (大地龙 as "*Dilong* (?)" where Sonnet gives *Tatisaurus*), even with `CJK_TAXON_RULE`.
**Both models substitute well-known taxa for less familiar printed ones** ("(?*Abrictosaurus* sp.)" translated as *Lycorhinus*). After any translation, list the italicized names in the output that don't occur in `.original.md` and check each against the rendered page. Text-layer misreads ("Gaumia lincisa", "Termatosaurus albertif") show up in the same list and are legitimately corrected.
Haiku 5.5 thinks by default, and the thinking counts toward `max_tokens`; `models.request_extras()` turns it off. Sonnet 5.5 rejects `{"type": "disabled"}` with a 400, so the helper sends it only to Haiku. The SDK is pinned at `anthropic==0.46.0`, which predates the `thinking` parameter, so it goes through `extra_body`. Both models can stop with `stop_reason: "refusal"`; `convert_translate.py` treats that as a failed chunk and doesn't cache it.

### Changing the pipeline's models
`corpus.models` (`src/corpus/models.py`) holds `SONNET`, `HAIKU`, `CACHE_COMPATIBLE`, `PRICES` and `request_extras()`. Every cache (vision, translation, tile, specimen) reuses an entry only if its model is in the same `CACHE_COMPATIBLE` group, so a bare constant swap makes any rebuild re-OCR every page. Haiku translation caches are not compatible with Sonnet, so re-running a key first translated on Haiku re-translates every chunk on Sonnet; to keep the old chunks, pass `--model claude-haiku-5-5`. For a model change: confirm the ID on GET /v1/models, change `SONNET`, add the new ID to the same `CACHE_COMPATIBLE` group and to `PRICES`, then test that `cached_page_response` hits on an existing key's page. Check `PRICES` against the pricing page whenever a model changes; Sonnet 5 and 5.5 cost $2/$10 per MTok, and older cost logs at $3/$15 overstate spend by about 1.5×.

### What an eye check of the judge's leftovers found (2026-12-10)

After the table clean-up, 70 pages were still judged damaged after a repair
read. Each was compared with its page image by a person-equivalent review:

- 18 of 70 were correct as stored. The judge faults cover sheets, title
  lines, a split header, a table that continues from the page before. A
  "still damaged" verdict is a reason to look, not a finding.
- About 20 were best fixed from the newer read with a few cells corrected,
  about 20 by correcting the stored page, 4 needed a different kind of read
  (a sideways table too dense for one page read).
- A vision read can hold a discarded first table and a remark to itself
  ("Let me give the table cleanly:"), then the real table. The same happens
  in translations where a page opens mid-sentence. `convert_translate.py`
  now drops such a false start (`drop_false_start`) and
  `corpus qc translations` flags the remarks, and since 2026-12-10 three
  page-level signs that need no wording: `source-para` (the page's opening
  fragment echoed, or a lone prose paragraph left in the source language),
  `repeat` (the same 150 folded characters twice on a page when the source
  page has none) and `long-page` (1.6 times the file's median ratio; as
  often page markers out of step between K.md and K.original.md as a
  doubled page). The wording pattern alone found 12 pages, then 66, and
  still missed whole doubled pages; on the versions before the clean-up the
  page signs found nearly all the known cases. First run over 350
  translated papers: 81 `source-para`, 54 `repeat`, 110 `long-page` flags.
  In vision reads grep for
  `Let me |I'll (transcribe|render)|Wait — ` after a batch.
- Reads silently correct the author's spelling (Korvcany, Polycrstalline,
  Nacimiente). Restore the printed form.
- For a sideways table in a born-digital paper, rebuilding the table from
  the text layer (words with positions) beat every vision read
  (khaffou2023a p. 6, holwerda2021a p. 7, hattori2021a p. 78).

### A page with no marker loses its text when the page before is replaced

Marker sometimes files several pages under one marker. Replacing "page 76"
of hattori2021a with a read of page 76 deleted pages 77-83. The same
happens in the translation when only the original gains a marker
(villanueva-amadoz2014a p. 25). `repair_table_pages.py` now refuses a page
whose following marker is missing while later pages have text; add the
markers (to both files of a translated paper) or reconvert first.

### A whole vision conversion can lose a page without any flag

dias-brito2001a p. 29 came back as one heading (with a remark to itself)
out of a full page; chatterjee1986a still held two content-filter FAILED
lines. Neither was reported. After a whole conversion, compare each page's
length with its text layer (under 15% with a layer over 1,500 characters:
45 pages in the archive, 8 real losses, the rest figures, trimmed
neighbouring articles and blank guard sheets) and
`grep -l 'VISION OCR FAILED' markdown/*.md`.

### Vision reads each page alone: words split at a page break, and duplicated scan pages
Vision transcribes the hyphen at the foot of a page as printed, so a word
broken over a page break stays broken across the page marker ("(Mar-" /
"TINSON *et al.*", 2026-12-19, in four papers). Find them with a page whose
text ends in a letter and a hyphen, and join the word at the end of the page
where it starts, in the markdown and in both pages' cache entries. A figure
description can sit between the two halves (carpenter2011a pp. 28-29).
The same per-page reading cannot see that a scan repeats a page.
carpenter2011a's PDF has printed p. 12 twice (PDF pp. 13 and 14). It showed
up only as a paragraph that occurred twice. Count the pages first: a 61-page
article with an issue cover made 63, one too many. To find one, compare each
pair of pages' vision text (`difflib` `quick_ratio` over 0.8). Plate
explanations of the same species also score high, so read the pair. Keep the
PDF as it is, so page numbers already cited stay valid, and replace the
second copy's markdown and cache entry with a `[DUPLICATE PAGE: ...]` pointer
to the first.

### Conversions without page markers

47 papers had none on 2026-12-10 (conversions older than the markers), so
their quotes had no page and no page could be repaired. `corpus repair
page-markers` placed them in 17: by each page's own text where a vision
cache or a text layer exists, at the `---` page separators for a vision
conversion whose cache is gone. A marker can sit a line or two late (a
running head above the anchor stays with the page before), never early.
Two faults to check after placing: when a page starts inside a table row
(the anchor found partway along a pipe-table line), the row is split
around the marker, leaving a `| ` fragment on the page before; rejoin it
and put the marker above the row. In a character matrix the taxon heading
printed at the top of a page stays on the page before, and a matrix row
holds no words, so check those pages by their taxon names against the
layer, not by word overlap. Placing markers also assumes the PDF is the
one the markdown came from: check the page count against
`conversion.page_count` first.
Left: image-only PDFs converted by marker with no cache (barta2021a,
brusatte2012b, ibrahim2020a, ...), scope-limited conversions of a larger
PDF, and translations whose original has markers but which were translated
as one block (fraas1908a, hu2023a, nopcsa1915a, powell1979a, reig1963a):
those need translating again.

## Translation

### The language audit over-reports foreign content; re-measure per paragraph
`scripts/qc_languages.py` runs langdetect over the whole document and flags at ≥25% non-English, which is unreliable on mixed-language papers: English papers with a French *Version abrégée*, Spanish affiliations or long foreign abstracts can score 35-50% foreign. Re-measure by splitting on blank lines, detecting each paragraph over 120 characters, and summing characters per language. Translate only when the foreign language is the majority of body paragraphs; otherwise confirm the English text carries the type specimen, locality and diagnosis and leave it.
Expect this from Comptes Rendus (English + *Version abrégée*), Geobios, Ameghiniana, Revista Brasileira, Cretaceous Research with Iberian authors, and the ICZN Bulletin.
Order of checks: CID garbage → OCR fix → language verdict. A body font that shifts every character by a constant and drops spaces (`7KHPDWHULDOV...` = "The materials..."; leading digits stand in for capitals: `7KH` = The, `03&` = MPC) gives random language verdicts and passes `intake_qc.py` and `qc_scan.py`, because the garbage is plain ASCII. Do not try to decode the shift: italic and bold runs come from a working font, so a blanket shift corrupts them. Vision re-OCR fixes it.

### `qc_languages.py --key` rewrites the whole TRANSLATION_AUDIT.md
`--key` narrows the scan, not the report write: the report comes out containing only that key, deleting every other entry. Run it without `--key`, or run it with `--key` and then `git checkout -- TRANSLATION_AUDIT.md` before staging. Always `git status` after the QC block.

### Bilingual papers: force the source language, then count what is left
Papers with a CJK/Russian/French body and English title, abstract, captions and references defeat the 15% language gate in `convert_translate.py` (a paper 31% CJK can detect as `en`), and a book printed in Chinese and English is skipped with "no non-English language detected". After eyeballing the body, run `--key K --src-lang zh-cn`, one key per run (the flag applies to every key). `scripts/qc_scan.py` counts CJK characters and is the more reliable detector for these.
Even with `--src-lang`, paragraphs in chunks dominated by the English half or by tables can come back still in the source language, with `partial=0` and no warning. Afterwards, count the CJK characters per line outside the reference list and the bilingual figure captions, and translate leftover lines one by one with `convert_translate._translate_once` (same model and prompt). Bilingual captions (`图1 …` + `Fig. 1 …`) and reference entries legitimately survive translation; leave them.

### Translation can leave one chunk untranslated while reporting ok
`scripts/convert_translate.py` can return one chunk that echoes the source while reporting `ok=1, partial=0`. Count residual source-script characters (Russian: `'а'<=c.lower()<='я'`); a few is normal (figure letters, references), thousands clustered mid-document is a missed chunk. Re-translate only that block and splice it into `{key}.md`; leave `.original.md` untouched.

### Translations leave the reference list untranslated by design
`convert_translate.py` keeps cited titles in the source language so they stay findable; a translated Chinese paper can have hundreds of CJK characters, all in the references. When judging a translation by residual source-script characters, split body from references first.

### Verify translations by per-section ratio and invariant counts
The 50% whole-file length gate misses mid-document loss. Compare sections matched by heading text (not by position; the translator changes heading counts): ko/zh→en runs ~1.7-2.1×, and a section at 0.5-0.6 lost content even when the whole file looks fine. Also compare `[FIGURE:` counts and `^|` table-row counts between `.original.md` and `.md`, and the catalogue-number multiset: a translation at an overall 0.93 ratio can still have dropped two figures with their specimen numbers. Grep for model false starts ("Wait, I need to", "Let me redo"). `corpus qc translations` (`--verbose` for a per-chunk table) measures each cached chunk against its source with a CJK expansion fitted per file, and flags cut-off chunks, model false starts and untranslated lines. To redo one bad chunk: re-chunk `.original.md` with `corpus.translate.chunk_plan`, compare to `.runtime/cache/translation/{key}/chunk-NNNN.json`, delete only that chunk's JSON, copy `.original.md` over `{key}.md`, re-run. `MIN_CHUNK_RATIO = 0.8` retries/fails short non-CJK chunks, and `clean_chunk_opening()` strips chunk-opening artefacts. Check formal unit names afterwards ("Poudingue fleuri" became "Flowering Pudding"); restore the original forms.

### Bilingual figure captions: the translator drops them, and the chunk fails as short
Brazilian journals (Derbyana, Geociências, RBP) print every caption twice, in Portuguese then English. The translator can keep one copy on one run and drop every caption on the next. The `MIN_CHUNK_RATIO` retry then rejects the chunk, and every re-run re-translates it and overwrites the cache, so a version you checked can be gone on the next run. Lowering the threshold won't help, because the short version really did lose content. Fix: translate the failing chunk in about three paragraph-boundary pieces with `convert_translate.translate_chunk` (each piece keeps its captions), join them, write the result as `chunk-NNNN.json` with `hash=chunk_cache_key(src)`, delete `chunk-NNNN.short.json`, and re-run the script so it assembles the paper and updates the manifest. Check by caption numbers (`FIGURE n` present once each), not by length. Residual-Portuguese counts will flag "São" in place names; that is a false positive.

### The translator can skip the opening of a chunk, and a cache rebuild loses hand repairs
A translated chunk can begin at the chunk's first `#` heading, dropping the prose before it (in one case ~10,000 characters including a whole bibliography, at a 0.37 ratio). A chunk that opens with a table (a contents page) often comes back without the table, which is harmless in itself. To see what is missing, print the translated chunk's first paragraphs next to the source's; matching paragraphs by capitalised tokens fails on German. Fix by translating only the missing slice and splicing it into `{key}.md`. Do not rebuild `{key}.md` from the chunk cache: hand repairs live only in the markdown, and a rebuild silently reverts them. Find a chunk's span in the markdown by the tail of the previous chunk and the head of the next. `clean_chunk_opening()` drops invented opening headings ("# Translation", "# [BEGINS TRANSLATION]"); remove any that slip through.

### A sentence cut at a page break can change meaning in translation
The translator works a page at a time and completes a cut sentence by guessing. Wu et al. 2009 (`wu2009b`, conclusion 1, pp. 89-90) assigns the red lower member to "早白 | 垩世盆地的基底地层", the basement of the Early Cretaceous basin; the translation had "should be assigned to the Early Cretaceous". No audit reports it. After translating, read the last and first sentence at every page break against the original.

### A page that fills only part of the sheet is read at half size
In `riccardi1980a` each scanned book page sits in one corner of a blank sheet. The renderer scales the whole sheet, so the text reached the model at about half the size available, and it misread names (*Clamodosaurus* for *Clasmodosaurus*, *Foramides* for *Potamides*) with no warning. Look at a page image before a long vision run; if the page does not fill it, crop to the paper, enlarge to the maximum edge and write the reads into the vision cache, then rebuild with `convert vision --key K`. Charts printed sideways also have to be turned upright first: unturned they come back empty, or filled with invented names.

### Japanese place names: the translator guesses the reading, differently from page to page
Hokkaido names came out several ways in one paper (`nagao1962z`,
`takahashi2003z`, 2026-12-29): 安平志内 as Anpeshinai, Anpeishinai and
Appeshinai (printed: Abeshinai), 西知良志内 as Nishichirarushinai (printed:
Nishichirashinai), 敏音知 as Binonchi (printed: Pinneshiri). Formation names
are built on them, so a search misses. List every spelling in the translation
(`grep -oE`, `sort | uniq -c`) and settle each from the paper's own English
abstract, figures or summary. Do not change the author's English pages.

### Chinese translations drop 上/下 from formation names
上沙溪庙组 / 下沙溪庙组 are the Upper and Lower Shaximiao Formations, separate units; the translator can render them as bare "Shaximiao Formation", turn 底部 ("base") into "lower part", or invent forms ("Shangxiamiao", "Xiasha Stream Formation"). The same papers show transliteration slips in place names (七克台 as "Qike" for Qiketai, 七里峡 as "Qilixi" for Qilixia), wrong ages and a paper's own genus mistranslated. Before citing a horizon from a translated Chinese paper, check the unit name against the text layer (`pypdfium2`, grep the Chinese), and grep translations for bare "Shaximiao Formation" next to a place name. A corpus check can count 上/下沙溪庙组 and 上/下禄丰组 in every Chinese text layer against the English; other 上/下 pairs need the same check.
Spanish *miembro* is both "limb" and "member": grep Spanish translations for limb/leg next to a formation name ("the hind limb of the Bajo Barreal Formation" for *miembro inferior*, the lower member).

### Translation on top of garbled OCR: re-OCR, don't patch numbers
When marker's OCR shattered digits and the text was then translated, the translator reconstructs every number and sometimes guesses (metatarsal II 57→87, coracoid 60→600, a column header 高 "height" given as "width"). Checking against the source text layer finds only some of these; re-OCR finds all. Re-OCR, then re-translate, and verify each changed value against a rendered crop. Delete the stale `.original.md` and translation cache first. Signature: `conversion.notes` mentions translation on a `tool: marker` entry whose PDF is a pre-2000 scan.

### Re-converting a translated key: delete both .original.md copies first
`convert_translate.py` writes `markdown/{key}.original.md` and `.runtime/cache/translation/{key}/original.md` only if they do not exist yet. After a replacement re-OCR or re-conversion, both still hold the previous version's source text while `{key}.md` becomes the new translation. Before re-translating: `rm -f markdown/{key}.original.md` and clear `.runtime/cache/translation/{key}/` (hash-keyed chunks are checked per chunk, but the cached `original.md` is not). Detector: after translating, `git status markdown/{key}.original.md` must show modified. If forgotten, rebuild it from the new source (for vision keys, the `markdown` field of each `.runtime/cache/vision/{key}/page-*.json` joined with `\n\n---\n\n`). This is easy to miss and easy to report as fixed when it is not.

### After any bulk re-OCR, audit stale translation backups, but read before deleting
If `convert_translate.py` ran on a broken marker conversion, it backed that up as `.original.md`; when vision OCR later replaces `markdown/{key}.md`, the stale backup and `translated_*` fields survive, and `translated_from` is langdetect noise on garbage ("fr" on an English Nature paper). Sweep for keys with `conversion.translated_at` whose `.original.md` is absent or tiny, then read each backup: a backup under 2 KB can be a legitimate one-page note. `haiku` strings in manifest notes refer to the translation model, not OCR.

### Translation cache directories may sit under pre-rename keys
`.runtime/cache/translation/*/` directories can carry old key names while the live keys have an a/b/c suffix. Resolve a cache dir to its live key by hashing its `original.md` against `markdown/*.original.md`, not by directory name.

### Some markdown files are human translations; re-converting destroys them
Some markdown files are published human English translations, originally `.doc` files. `/intake` on a replacement PDF overwrites `markdown/{key}.md` unconditionally.
Before re-converting a key whose `conversion.tool` is `textutil-markdownify`, read the first 500 bytes for a "translated by" line. Preserve both: convert, move the result to `{key}.original.md`, restore the translation to `{key}.md`, set `conversion.original_markdown_path`, `conversion.translation = "human (<translator>)"` and `conversion.notes`.

### Large foreign monographs: present cost and quality, let the user decide
Do not bulk-translate a ~100+ page foreign monograph by default. Cost is the weak argument (about $1-2 for 190 pages); the durable concern is that nobody proofreads that much machine-translated anatomy. Completeness is verifiable (source function-word counts before/after, failed-chunk markers, size ratio, survival of taxa, specimen prefixes and formations); correctness of technical terms is not. Offer the middle path: translate only the systematics, diagnosis and description sections. Always confirm `markdown/{key}.original.md` exists and commit both files. Check pricing via the claude-api skill, not memory.

## Cleanup scripts

### Rotated "Journal Pre-proof" watermark lands one letter per prose line
On Elsevier pre-proof pages without a table, marker glues one watermark letter to the front of each prose line (`f o lambeosaurines…`, `r p Our osteohistological…`); read downward the letters spell "Journal Pre-proof" backwards with gaps. Appearance cannot gate this: affiliation superscripts (`a Institut Català…`), sentences starting with "A", and `A B S T R A C T` look the same. `strip_preproof_rotated()` in `scripts/clean_frontmatter.py` chains candidate lines (gap ≤ 4, chain ≥ 5) and cuts only when the letters are a *subsequence* of `JOURNALPREPROOF` in either direction (marker drops letters). Trailing-edge letters are deliberately left alone (a trailing "a" is indistinguishable from prose).

### Shredded "ACCEPTED MANUSCRIPT" watermark vs shredded rotated table headers
On Elsevier accepted manuscripts with a table, marker can read the watermark one letter per row (`| T<br>Zhu et al., 2007 |`). Rotated column headers shred identically ("Characters in Xunmenglong", `R<br>A<br>D<br>I<br>U<br>S`). `scripts/clean_frontmatter.py` gates on two things: the rest of the cell has no further `<br>`, and `_is_watermark_run()` requires a contiguous slice of "ACCEPTEDMANUSCRIPT" forward or reversed. Never strip a lone capital (character tables use one-letter presence codes). Verify a sweep by character multiset: diff against `git show HEAD:file`, assert nothing added and every removed character is in the watermark alphabet plus `<br>|` whitespace.

### Extending clean_frontmatter.py: anchor rules learned per publisher
- Anchor on the first cover match and extend over the contiguous short run; a "last match in HEAD_LIMIT" rule cuts the title and author from facsimiles that reprint an original colophon. Print the resulting head of every affected file, not just the removed blocks.
- Some covers are not head prefixes: Palaeontologia Electronica and PeerJ put licence/sidebar text after the abstract, handled by a paragraph denylist (`PHRASE_JUNK`) anchored `^…$`. The PeerJ DOI pattern is pinned to `10.7717`; many files cite a PeerJ DOI without carrying the sidebar. Do not strip "Corresponding author <name> <email>" (it is real metadata). Keep ZooBank LSID headings.
- The Elsevier/ScienceDirect masthead has a headless variant (marker drops the "Contents lists available at ScienceDirect" anchor): the fallback requires the run to start at block 0 and the homepage line to name an Elsevier domain (bare "journal homepage:" is also T&F).
- Iterate `--apply` to a fixed point (it can take four passes), and audit diffs by net-removed lines: the stripper normalizes a missing trailing newline, so raw `-` lines overstate deletions.
- Left uncovered on purpose: Science Advances' end-of-paper dates (past HEAD_LIMIT) and sidebars just past the limit. Do not raise HEAD_LIMIT globally.
- Covers handled: T&F ×3, BioOne, JSTOR, Elsevier AM, Elsevier published + headless masthead, BHL, Royal Society, UMI/ProQuest, ZORA, UAB DDD, EBSCO, eScholarship, Yale Peabody/EliScholar, Palaeontologia Electronica, PeerJ.

### Word files: textutil drops automatic list numbering
textutil (-> HTML -> markdownify) loses Word's automatic numbering, in both HTML and plain-text output. In a character list that is a real loss, because the matrix columns map to the numbers. After converting any .doc/.docx with a numbered list, count the items against what they index (matrix columns, figure references) before restoring numbers; if the counts disagree, do not guess. For .docx, the numbers can be rebuilt from `word/document.xml`: keep a counter per `numId`, starting at the level's `w:start`. A level with no `w:start` counts from 0 per the OOXML spec, which is how character-state lists match 0-based matrix codes. Check afterwards: characters complete, each state list 0..k, matrix width = character count.

### Word files: tables textutil does not recognise, and split bold runs (2026-12-18)
- A Word table textutil does not recognise comes out of its HTML as one paragraph per block of rows, the cell boundaries gone (Luo et al. 2014, Table 1: 473 zircon analyses run together, "320.7486" for spot 32, Th/U 0.7486). Its plain text (`textutil -convert txt`) still has Word's cell marks, `\x07`, one per cell and one more at each row end; where textutil does recognise a table, its plain text has tabs instead. `corpus convert doc --stem` reports such blocks and refuses `--apply`; `--cell-width W` rebuilds the tables from the marks. A row end and an empty cell are the same mark, so the check "every W-th mark is empty" also passes at every multiple of the true width, and at a smaller one when a column is empty throughout (9 and 18 both pass on Luo et al. 2014; 18 is right). Read a few rows of the plain text before choosing, and check the row count against the paper.
- textutil closes and reopens `<b>` around every run that changes another property, even inside a word, and markdownify wrote `**a****nalysi****s**` (the index then holds word fragments) and `***Taurovenator*****.**`. The converter now joins such runs, and unwraps bold or italic holding only white space, which markdownify dropped with its space ("Examples ofconvex", "R.1985."). Seven supplements converted earlier were corrected on 2026-12-18 by taking the new markup only on lines whose text is otherwise unchanged, so hand repairs and extractions stay as they were.

### Spreadsheet supplements: `corpus convert sheet`, and chart sheets (2026-12-10)
A .xls or .xlsx supplement is converted with `corpus convert sheet --stem {parent}-{name} [--apply]` (`scripts/convert_sheet.py`, `corpus.sheets`): one section and page marker per sheet (sheet N = page N), column letters as the header row and row numbers as the first column, displayed values in their cell formats, merged ranges as `{merged A1:B4}` in the top-left cell, hidden sheets, rows and columns included and named, cell comments listed after the table. The record (`tool: sheet-tables`) lists each sheet's size under `sheets`, and `large_sheets` names sheets over 200,000 characters.
- Open .xls with `formatting_info=True`. Without it xlrd reports no merged cells, no number formats and no comments, and the conversion looks complete: a first pass over fowler2017a's S1 found 0 merged ranges where there are 660, and wrote "0.3" where the cell shows "± 0.3".
- Cells hold what Excel displays, so a measured ratio can lose decimals (tschopp2015a Table S2: 53.9 shows as 54): open the workbook when a value sits near a limit. Excel rounds a half away from zero; until 2026-12-26 the converter rounded it to the even digit (4.5 as 4), and a workbook converted before then can be one off in the last digit.
- Text set in bold is written `**bold**` (2026-12-17); other font styles are not carried. A table can say by bold alone which rows it used: Ramezani et al. 2022, Table S2 ("Data used in date calculation are in bold") marks each date's grains only that way. Sheets converted before then lack the marks until converted again.
- A filled cell holding a value is written with its colour after the value, `{fill #CCFFCC}` (2026-12-18), and the sheet's facts line counts the cells per colour. A colour can be the only record of a fact: Carrano et al. 2012's character table marks each character's first published use green and the characters new to that study yellow, and says so only in its caption. An .xlsx can store a fill as an index into the workbook's palette (Excel 97-2003 colours); before 2026-12-18 those were dropped as if unfilled. Sheets converted before then lack the marks until converted again.
- A text label merged across every used column and alone in its rows (a title, a caption, a note) is written as `**A1:K1** (merged across the table): ...` above the table when it heads it, below when it ends it, and inside the table as one row with its other cells empty (`corpus.sheets._banners`, 2026-12-17). Before, it was repeated in every cell, so the first row of Chure et al. 2010's supplement S6 was eleven copies of a paragraph and the table judge took the column letters for the header.
- A sheet can be a chart: coloured, merged blocks against an axis, few values (`corpus.sheets.is_chart`; `--chart SHEET` forces it). The table keeps the labels and their ranges and loses the picture, so the sheet is also drawn as page images into `supplementary/{stem}-chart.pdf`, a supplement of its own (`{stem}-chart`, `tool: sheet-chart`) that `corpus page image` and `corpus extract run --pages` read; the workbook's record names the sheet in `charts_not_transcribed`, which `corpus report outstanding` lists. The drawing is ours, from fills, merges, borders and text, not Excel's.
- Check the type sizes before trusting the page count. fowler2017a's chart is set in 36-48 point type on a sheet about 27,000 points wide; at its own scale it came to 496 page images. The renderer scales a sheet so that its commonest type size is 8 points (14 pages), and narrows columns only if the sheet is still over twelve pages wide.
- A sheet that freezes no rows needs `--header-rows N` for the heading rows to repeat on every chart page.
- Word supplements have no page images, so the table judge (which compares a table with its page) cannot run on them; count tables and rows against the HTML that textutil writes instead.

### A presence grid too wide for a vision read: rebuild it from character positions (2026-12-10)
tapanila2013z p. 6 is a grid of 30 localities by 58 taxon columns, marked "1" where present, with rotated column heads. Marker fused and shifted its cells, and the vision read ran past the 16,000-token output limit (`NOT READ (output truncated)`), because every empty cell costs tokens. On a born-digital page the grid can be rebuilt exactly: take each character's box from the text layer (`textpage.get_charbox`), take the column positions from the rotated head labels (one x per label; read the label wording off the page image, since rotated glyphs come out of the layer interleaved), and assign each "1" to the nearest column. Check that the largest distance from a mark to its column is well under half the column pitch (here 1.8 pt against 6.9), and add a per-row list of the taxa present below the table, which is what a reader can use. A printed SUM column is a check on the source, not on the rebuild: eight of its thirty sums are one or two short of the marks the page shows.

### A long supplement with a character matrix: marker drops matrix lines by the page (2026-12-10)
In Jasinski et al. 2020's supplement S2 (276 pages) marker left nine matrix pages with 58-97% of their lines missing and boxed others into tables; the table judge saw only the pages that had become tables. For a supplement with a matrix, find the matrix pages from the text layer (lines that are over 80% digits, "?" and "-") and rewrite those pages from the layer: taxon label, then the coding lines of each run joined into one backticked line; assert that the character count of the rewritten pages equals the layer's. A TNT matrix whose rows run across pages (Cau et al. 2017's supplement, 1773 characters: the label shares a line with the first codings) keeps each page's codings under that page's marker, the run-on part headed "Label (continued)"; check every reassembled row against the `xread` width. Marker had left 41 of its 55 matrix pages empty. A line-by-line or window comparison of the prose pages against the layer is noisy (headings, curly quotes, hyphenation) and showed no real loss there.

## Extracting a figure image from a PDF: four traps

- **Caption page is not always the figure page.** PLOS papers can put a caption on one page and its image on the page before, sharing a page with the next figure's image. Taking "the image on the caption's page" silently gives the wrong figure. Look at what you extracted.
- **White-on-black extractions.** 1-bit image masks (no colour space) and 8-bit Separation (spot-ink) images can come out inverted when the raw image is converted to RGB (about 8% of tree figures). Render the image's page rectangle instead.
- **Flipped or rotated placement.** About 3% of embedded figures are drawn with a flip or 90° matrix, so the raw pixels are upside down or mirrored. Check the image's placement matrix on the page.
- **Labels outside the raster.** About 5% of figures are a label-free raster with the text set as PDF text on top; only a page render (or the text layer) has the names. Rendering just the raster's rectangle is not enough: the tip names often stand beside it (to the right of a tree, rotated above it, clade names to the left), and the census lost all 88 names of one tree that way. Crop to the raster plus the short text lines (≤ 9 pt, not the caption) within a few points of it, growing the box until nothing more joins; that keeps running heads, margin text and reference lists out. Look at every crop.

### Finding figure captions in the markdown

Captions are paragraphs starting "Fig."/"Figure N", but a regex over blank-line paragraphs misses about a third of them in marker output: marker puts a `<span id="page-N-M"></span>` anchor right before many captions, often mid-line after the previous paragraph's text; it sometimes wraps the label as a link, `**[Fig](#page-1-0) 2.**` or `[Figure 1.](#page-21-0)`; old journals print "Text-fig."; and a `<!-- page N -->` marker can share a paragraph with the text before it. Split at the anchors and page markers and unwrap the links first. Vision OCR'd scans describe plates as `[FIGURE: …]`, which is the model's description, not the printed caption.

### How often marker gets a table wrong, and the table judge (measured 2026-12-09)
Scope: every table, whatever it holds. Ages were the reason for looking, but specimen, measurement and character tables are damaged at the same rate (user, 2026-12-09: do not confine the check to age tables).

`corpus qc tables --all` (`corpus.tables`) finds 13,494 tables (pipe tables, and the HTML tables vision OCR writes for merged cells) in 2,033 papers and flags 2,460 for a serious structural sign: "stacked rows" or "swallowed text". The signs are a poor detector on their own: they cannot tell a wrapped cell from two stacked rows, and they miss about a quarter of the damaged tables.

`corpus qc tables --judge` / `--judge-all` (`corpus.table_judge`) sends the page image and one markdown table to a model and gets damaged / minor / matches with a one-line reason. Measured on 43 tables whose labels were checked against page images (16 damaged): Sonnet 5.5 caught 15, 1 false alarm, $0.012 a table; Haiku 5.5 with thinking left on caught 14, 1 false alarm, $0.0008 a table; Haiku with thinking off caught 11 with 8 false alarms (not usable). On 280 more tables judged by both, Haiku called damaged 82 of the 101 Sonnet did (13 of the other 19 it called "minor"). The judge sees damage a reader of the markdown cannot: lost check marks (li2026a p. 16), a dropped row (sciscio2017a p. 5), a misread name in a vision conversion (molina-pérez2019a p. 263).

Sonnet's rates on random samples: flagged marker tables 70 of 110 damaged; unflagged marker tables 27 of 100 (age-relevant kinds) and 20 of 80 (other kinds), about a quarter of those being contents and index pages; vision tables 3 of 30 flagged, 1 of 40 unflagged. A verified unflagged case: Aoki et al. 2014, p. 7, radiometric dates shifted one row. In a batch of old USGS scans marker damaged 44 of 50 tables (Fassett & Hinds 1971, Reeside 1924).

Judge limits: it compares one table with its page, so text printed beside the table reads as "missing" (reeside1924a p. 65, maxwell1967a p. 95: check before repairing); a table filed under the wrong page marker reads as "not on this page"; a translated paper must be judged in its original (`qc tables` does this); and it sees only what the converter made into a table. A measured section left as running text, and misread letters in a scan-OCR layer ("irtland", "aashoibito" in baltz1966a), are outside it: those papers need a whole vision conversion.

Repair: `corpus repair table-pages --key K --judged --apply` vision-reads each damaged page with a table prompt, re-judges the new tables and writes those that pass ($0.05 to $0.08 a dense table page; 41 of 42 passed on the first batch, the last needed one cell fixed by hand). Marker can also drop whole text pages while the bytes-per-page figure stays normal (reeside1924a: fifteen pages); `intake_qc.py` now flags `dropped_pages` (a page with 1,500+ characters in the text layer and under a tenth of that in the markdown). When pages are dropped or most table pages fail, convert the whole paper by vision (about $0.02 a page) instead of repairing pages.

PDFium cannot render from two threads at once ("Failed to load document (PDFium: Data format error)" on every call): render on the event loop, not in `asyncio.to_thread`.

### Table clean-up of held papers: first batch (2026-12-09)
`corpus repair tables-batch` over the 30 most-cited marker papers with work to do (2,705 pages): 11 clean, 18 repaired by page, 1 held (a 1,021-page scan, over `--whole-max`). Cost $2.97, about $0.10 a paper: judging 210 tables $0.71 ($0.0034 a table, of which the Sonnet second look on 60 "minor" tables is nearly all), repairing 60 pages $2.26 ($0.038 a page, lower than the $0.05-0.08 measured on dense Kirtland pages). 59 of 60 repaired pages passed the re-judge; none had low agreement with the text layer's numbers. Three of the papers had a dropped page. Translated papers (8 in this stretch of the list) are skipped: a repair changes the source, so they need a re-translation of the repaired pages and are a separate job.

A second call of `table_judge.judge_all` in one process printed "Event loop is closed" tracebacks from the unclosed HTTP client; harmless, and the client is now closed before the loop ends.

### Ranking scan-OCR layers before converting whole
`corpus qc garbage --near-miss` over the marker papers whose text layer is a scan's OCR: `sig` and `near` are the useful scores. `mixed` (digits in words) is inflated by sample and locality labels (schrank2005a 20.7 from "Tin9p", clements1993a 15.8 from "DB246"), so weigh it lightly. Of 151 unit-cited scan-layer papers, 40 score as clearly garbled (1,481 pages).

### Table clean-up: what the Kirtland lists taught (2026-12-09)
- A list of older papers costs more than the first batch suggested: 114 papers, $19.47 ($0.17 a paper), because 19 had a scan-OCR layer and a damaged page and were converted whole ($0.14-1.83 each).
- **Exclude papers already cleaned at intake** (`--exclude`): a batch re-converted a paper whole and replaced a hand-corrected page. A whole conversion discards hand corrections; restore them from git (`git show HEAD:markdown/K.md`) page by page.
- **A table caption with no table** (`tables.captions_without_table`): marker sometimes keeps "TABLE 13. ..." and omits the body (sullivan2006a p. 2). The judge sees no table, so nothing is flagged. 87 marker papers, 140 pages across the corpus on 2026-12-09; the batch command now repairs such pages.
- **A continuation table set as loose text** has no caption either, so neither check flags it: on malkani2023z p. 51 marker wrote the row labels as one-line paragraphs ("Referred Elements", "Referred localities", "Horizon/ Formation") followed by one run-on cell. After a batch, look for pages with five or more consecutive short paragraphs and no table rows, and repair those with `--pages`; systematic-palaeontology hierarchies ("Dinosauria [14];", "Sauropoda [16];") look the same and are prose.
- **A sideways table printed as an image** (no text layer, so the "rebuild from the layer" route below does not apply) overran the page read's 16,000-token cap (malkani2025z p. 30, 27 columns). Read upright, the same page took 7,690 tokens: render it with `page.render(scale=200/72, rotation=90)`, fit it to 1,568 px, and call `ocr_one_page` with `repair_table_pages`'s own prompt and prompt id (`select_prompt(..., CONTEXT)` + `"+tables-v1"`) into `.runtime/cache/vision/KEY/table-pages/`. Then `repair table-pages --pages N --apply` takes the cached read and judges it. Check it cell by cell against the rotated image; with no layer, "numbers in the text layer" says nothing (3/43 there).
- "numbers in the text layer N/M" is only evidence where the page's layer has numbers; pages whose tables are images have none (jones2026c), and the repair now says so instead of printing 0/M.
- A translated paper that is re-OCR'd: delete `K.original.md` and `.runtime/cache/translation/K/original.md`, then `convert_translate.py --key K --src-lang LANG`, or the old original stays beside the new text (dias-brito2001a).
- Outstanding work is tracked in the manifest (`conversion.table_check`, `conversion.text_layer`, `conversion.table_pages_unresolved`) and listed by `corpus report outstanding`.

### A vision read of a character matrix passes the judge and is still wrong (2026-12-10)
butler2008b pp. 36-39 (data matrix, 6 blocks of 10 symbols by 47 taxa): the page repair's vision read wrote "o" for "0" in many cells and lost single symbols; 35 of 190 rows differed from the born-digital text layer, and the Sonnet judge passed three of the four pages. brown2013a (11 rows) and gonzálezriga2013a (8 rows) the same. The text layer has every symbol right and only the spacing wrong, so `corpus repair matrix-rows` rewrites each row from the layer line that opens with its taxon label. Run it after any vision read of a matrix page on a born-digital paper. A matrix printed as an image (d'emic2012b p. 37) or in a scan has no such control: treat a vision-read matrix there as unverified.

The "numbers in the text layer" figure caught these (121/279 on p. 37) but also fires on pages whose tables are images (mori2009a p. 106, checked by eye: the read is exact). Read the figure together with how many numbers the layer has.

Other things the page repair cannot do, seen in the unresolved pages: a rotated presence chart of 60-80 columns (sprinkel2012a p. 16, díez-canseco2014a p. 5: marks land in neighbouring columns); a table too long for one read (16,000 output tokens: lee2010b p. 6, stephenson1914a pp. 37-38), where every retry is paid for and not cached; a paper whose markdown lacks markers for some pages (alexander2007a has 55 markers for 129 pages).

### A translation run that fails fast has usually lost the API, not the text (2026-12-13)
`convert_translate.py` counts failed chunks (`FAILED 112c · NOT_WRITTEN`) but prints no reason, and `.runtime/logs/translation.jsonl` records only the count. Chunks that all fail within seconds of a rerun were refused before reaching the model: an exhausted API credit balance returns `400 invalid_request_error ... credit balance is too low` for every request. Find the reason by calling `translate_chunk` on one missing chunk from a short script (with `chunk_plan` on the markdown) before changing anything. Nothing is lost: the cached chunks stay, the markdown is not written, and a rerun after the cause is fixed sends only the missing chunks.

The same run (French, 1970s typescript monographs) left the first fragment of a page untranslated where the sentence ran on from the page before ("rer le centre de symétrie...", sometimes with a "[Note: the first line is a fragment]" or the paragraph twice). `corpus qc translations` reports these as `source-para(p. N)` and `repeat(p. N)`. They are short enough to translate by hand. Also check names broken across a page by hyphenation: "*Penta-*" at the foot of one page and "sauropus erectus" at the top of the next came back as a separate genus, *Sauropus erectus*.

### Translated papers: repair the original, translate only those pages again (2026-12-10)
`corpus repair table-pages` on a translated key replaces the pages in `K.original.md`, then `corpus convert retranslate --key K --pages ...` translates exactly those pages into `K.md` (the translator already works one page at a time, so nothing else moves). `corpus repair tables-batch --translated` does both; a translated paper that needs a whole conversion is held, not converted. Trial on 15 papers: $2.70 in all; judging $0.005 a table, page reads $0.055 a page, translation $0.027 a page (Korean and Chinese about $0.035); 7 clean, 7 repaired (18 pages), 1 held (nessov1997a, a 269-page Russian scan). New chunks are cached as `chunk-pNNNN-J.json`; `corpus qc translations` matches chunks by text, so it reads them.

`repair tables-batch --redo K,...` takes a paper up again though the log has it (a held paper approved for a whole conversion, with `--whole-max` raised). A paper whose markdown lacks page markers (alexander2007a had 55 for 129 pages, and a third of its text missing) needs a fresh marker conversion first.

## What the first readers of converted supplements needed (2026-12-10)

The data repository's first reads of the Fowler 2017, Ramezani 2022 and Grand
Staircase conversions showed five things a conversion must carry so that a
quoted row can stand on its own:

- **A Word file has no pages, and textutil drops its heading levels.** The
  levels are still in textutil's HTML as paragraph classes with their own font
  (`fowler2017a-supplemental-s4.doc`: Arial 16, 14 and 13 px for levels 1 to
  3; body text Times). Turn those classes into `<h1>`-`<h3>` before
  markdownify, then put a page marker at each level 1 and level 2 heading and
  say so in a bracketed note at the top ("page N is the Nth section").
  Without markers every statement read from the file has page null. Check
  that the text is unchanged apart from markup (457,506 characters both ways).
  A font family other than the body's is not always a heading: in
  the Word supplement of Butler et al. 2007 the only other family is Courier New, for
  the 27 rows of the character matrix, which became 27 headings and 27 pages.
  Monospace families are now never headings and their paragraphs are kept as
  code blocks with their spacing (2026-12-17). textutil's HTML `<title>` is
  the file's title property ("Characters for Proc"), not text: dropped.
  That file transcribes the comment boxes of the chart workbook, so each
  level 3 heading also carries `{chart cell X}`, matched on the first 60
  letters of the comment text (412 of 419 sections matched).
- **A workbook's first lines say that page N is sheet N** and list the sheets;
  columns and rows left out for holding nothing are named ("Columns with no
  value are left out: W-AA"), or a reader takes them for hidden ones. A
  comment that refers to a tab the file does not have ("additional data" in
  `fowler2017a-supplemental-s2.xls`, which has two sheets, neither hidden) is
  the authors' leftover, not a loss.
- **A merged text label is repeated down its range** as `label {repeated from
  A78}` in table sheets (never numbers, never in chart sheets), so each row
  names its source. `corpus convert sheet` does all of this since this date.
- **Ditto marks are resolved** from the row above and marked `{ditto}`; the
  note above the table says so. A table continued on a second page whose
  first row is a data row gets a note that it is not a heading row.
- **A table printed across two facing pages** (Roberts et al. 2013, Table 6.1: the
  sample columns on p. 6, the age columns on p. 7, 36 rows each) is joined row
  by row under the first page's marker, with a note under each marker. The
  table judge passes each half, and `qc tables` has no sign for it: look for
  two tables of equal row count on consecutive pages, the second with no
  caption.

Also: `corpus qc tables --judge-all` and `repair table-pages` at intake do not
write `conversion.table_check` (only `repair tables-batch` does), so
`report outstanding` lists a freshly checked batch as "not yet checked".
Since 2026-12-11 both write it: `qc tables --judge-all` records "clean" or
"damaged pages found" with the pages (a new group in `report outstanding`),
and `repair table-pages --apply` then records "pages repaired".

## Word supplements: `convert_doc.py --stem`; figure images; whole-paragraph bold (2026-12-10)

- `scripts/convert_doc.py --stem {parent}-{name} [--apply]` converts a Word
  supplement with its heading levels and a page marker per level 1-2 heading
  (see the section above for why). It prints the letter count against the
  plain conversion; the two should agree to within a few characters.
- A supplement that is a PNG figure: wrap it as a one-page PDF with img2pdf
  (flatten transparency on white first; img2pdf refuses an alpha channel) so
  `corpus page image` and the vision reader work, then read it with
  `PROMPT_VERBATIM` plus a request for every label and the structure.
  **Do not keep a model's reading of a cladogram's branching.** For
  `fowler2020a-supplemental-fig-s2` the tip labels were all right and the
  nesting was wrong in both panels (two successive taxa read as a pair, an
  unresolved four-way split read as nested). Write the tree by hand in Newick
  notation from enlarged crops, following each horizontal line to the two or
  more stems it joins.
- A vision read of a table of names passes the number check and the judge
  with a wrong word in it (Fassett 2000: "Meridian" for "Amoco" on p. 111,
  "FSL" for "FNL" on p. 108; the judge caught one of the two). On a
  born-digital paper compare word counts between the cached read and the
  page's text layer: a word the read has more often than the layer is a
  substitution. Ligature splits ("fi gure") and running heads account for
  the rest of the difference.
- Marker sets every paragraph of some scans' text layers in bold
  (Butler & Lindsay 1985, a JSTOR-style scan with a good OCR layer). Unwrap lines that
  are bold from end to end and the `** **` joins inside paragraphs; headings
  and the reference list keep theirs.

## A born-digital paper marker cannot hold in memory; long lists of names by vision (2026-12-11)

Fassett 2009 (Palaeontologia Electronica 12.1.3A, 146 pages, appendix
pages up to 1700 x 2200 pt) drove marker to 14 GB twice, the second time with
`--low-memory`. No page holds a large raster image, so the cause was not
found. Convert such a paper by vision and use its text layer as the control.

Vision reads the prose well and the 34 appendix tables of pollen names badly,
and the table judge sees only some of it:

- **Names are "corrected" or misread** (Polypodiites for Polypodiidites,
  Tyrannosaurid where the paper prints Tyranosaurid, one invented genus). Per
  page, a word the read has that the layer lacks, with exactly one layer-only
  word within two letters of it, is replaced by the layer's word. Restrict
  this to the table pages: on prose pages the layer-only words are figure
  lettering and it would damage running text.
- **Numbers**: compare the multiset of numbers on each table page with the
  layer and look at every difference (here 22 read as 14, D3803 as D5803,
  1975 as 1976, "Aquila 36 C" as "35 C").
- **A wide presence grid** (p. 120, 25 depth columns): the re-read is cut off
  at the token cap. Keep the first read's rows and check every cell by the
  x position of each mark in the text layer against the column centres
  (cluster the marks' centres); 5 of 90 rows had a mark one column off.
  Match rows by name in printed order with a short look-ahead, since names
  repeat.
- **A list table whose entries are coloured** (p. 146): rebuild from character
  boxes, lines by vertical centre (merge within 6.5 pt at a 12 pt pitch, since
  superscripts shift a line's centre), and take each entry's colour from the
  text objects' fill colour (`FPDFPageObj_GetFillColor`), not from sampled
  pixels, which came out two rows off.

## Book excerpts: the front-matter cleaner cuts the copyright block (2026-12-11)

`clean_frontmatter.py --apply` removed the "Copyright © YEAR by … / Published
by …" paragraph from the copyright pages of two book excerpts (Glut 1972,
Lambert 1983). In an excerpt kept for its front matter that paragraph is the
evidence for the publication year. After running the cleaner on a vision
conversion, compare the markdown's paragraphs with the cached page reads
(`.runtime/cache/vision/KEY/page-NNNN.json`, field `markdown`) and put back
any that went missing; or leave the cleaner off book excerpts.

## Internet Archive scans: sideways captions come out upside down (2026-12-13)

Berkey & Morris 1927 (archive.org
`geologyofmongoli00berk`) has a clean OCR text layer, and marker kept the body
text intact, but every figure printed sideways (the long route sections) came
out of the layer read upside down, letters mirrored: "Jo" for "of", "pue" for
"and", "ay}"/"oy}"/"94}" for "the", as in `'SSoupory} Jojve13 yonur Jo pue`.
`corpus qc garbage` flagged only 2 of the 9 chapters affected, and intake_qc
none. What found all 34 pages was counting lines with two or more of those
tokens as whole words:
`(?<![A-Za-z])(Jo|pue|ay\}|oy\}|94\}|ayy|ay\]|jo)(?![A-Za-z])`.
`corpus repair table-pages --key K --pages N --apply` re-reads such a page by
vision (about $0.01 a page) and is accepted when the page has no table; the
captions came back in their own orientation. Lines flagged for unknown words
alone were mostly place names (Djadokhta, Ongin Gol, Uskuk) and were right.
The contents, plate and figure lists and the bibliography all became broken
tables under marker (56 of 132 pages of the book key), so that part was read
whole by vision with an instruction to write such lists one entry per line
and a bibliography one entry per paragraph ($1.69, no tables left).

## Translating a paper with blank pages: the model's reasoning can leak into the output (2026-12-14)

Wichmann 1927 (a paper with 20 plates and their blank versos) was
translated with each blank page as its own chunk, `[empty page N]`, about
20 characters. Three of those chunks came back with the model's reasoning
in front of the marker ("thinking The input is just "[empty page 55]"…",
an empty `<invoke name="think">` block), and one text chunk started with
an untranslated fragment, "[Translation]" and "I apologize, that was an
error". `corpus qc translations` reported only the untranslated paragraph:
the leaked chunks were 11-15 times their expected length in `--verbose`,
but a 20-character chunk is too short for the length test to flag. After
translating a paper with many blank or image-only pages, grep the result
for `^thinking `, `<invoke`, `I apologize` and `[Translation]`, and read
any chunk `--verbose` lists far above 1.0, however short.

## Formation names in Russian translations: count them against the original (2026-12-24)

The translator turned баинширэинская свита (Bayanshiree Formation) into
"Bayshin-Tsav Formation", a locality name, in two of three papers: once in a
holotype's horizon, once in a figure caption. It also spelled the unit up to
14 ways in one paper. Before committing a translation, count each formation and
stage name per page in the original and the English, and read every page where
the counts differ. Vision OCR of the Russian also misspells the unit
(баиншираэинская, баиншарэинская) where the scan's own text layer is right.

A sideways presence/absence table can also pass the table judge with wrong
cells: four of 81 in stankevich1980a. Turn the page upright and compare each
row, and check it against the text, which often says where a species occurs.

## A wide distribution chart the table repair cannot read: by hand, checked by its own summary (2026-12-18)

P. 30 of Sheng et al., on the age of the Mesozoic red beds and coal measures of Sichuan and Yunnan, a sideways chart of 25 ostracod and charophyte taxa against 23 localities grouped by unit, came back from vision with only its name column, and `corpus repair table-pages` held the re-read back. Reading it by eye works: render the page at 400 dpi with pypdfium2, turn it upright (PIL `rotate(90, expand=True)` for a table printed with its top at the right), and cut it into strips of five to nine columns, pasting the row-label column to the left of each strip, so every mark is read against its row name. Most such charts end in summary columns (here "combined comparison" by region). Check them against the union of the locality columns they summarise. Two of three matched cell for cell, which confirms the reading. The third left out two taxa its own locality columns mark: that is the paper's own omission. Keep it as printed and say so under the table. The table judge could not settle a table this wide (its answer ran out mid-reason, verdict "unclear"), so the union check is the evidence. Write the chart as HTML, with spanned header rows for region, unit, county and locality.

## A published PDF with a hidden review-copy text layer (2026-12-19)

Some published PDFs (seen in an MDPI *Diversity* article) carry, under the
printed page, the invisible text layer of the review copy: its running line
reads "x FOR PEER REVIEW". Marker reads both layers, so passages and
captions come out twice, one copy sometimes broken into a neighbouring
table, and pages that print only figures gain body text. Detect it with a
search of the text layer:

```bash
./.runtime/venv/bin/python -c "
import pypdfium2 as p; d=p.PdfDocument('pdfs/KEY.pdf')
print(sum('FOR PEER REVIEW' in d[i].get_textpage().get_text_bounded() for i in range(len(d))))"
```

Convert the paper whole by vision. Marker cannot separate the layers.
`qc_textlayer.py` then shows low word shares on the affected pages: the
hidden text is not printed there. Check instead that each layer sentence is
found somewhere in the file (`corpus quote check` with a few words of each);
what is left over is clipped words of the hidden layer.

## Measured sections and sideways correlation charts: two checks (2026-12-23)

A stratigraphic text prints its own controls. For each measured section, add up the bed thicknesses and compare with the printed total: in a 31-page chapter with 19 sections this found the one misread thickness (84 m for 64 m), which nothing else flagged. Contact statements ("overlain by the Eocene / Oligocene X Formation") have no such control, and vision swapped 始新统 (Eocene) for 渐新统 (Oligocene) once: read them on the page.
A correlation chart printed sideways and read unturned came back as a well-formed table with two Upper Cretaceous formations in the Lower Cretaceous row, contradicting the text. Render the page, rotate it upright, OCR it into the page's cache entry with a chart prompt, compare it with the image by eye, then rebuild with `convert vision --key K --pages ...`. One row per subregion, units listed top to bottom, survives the table format better than the printed layout.

