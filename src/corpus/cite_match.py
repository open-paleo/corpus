"""Decide whether a free-text citation names a paper the corpus already holds.

holds() gives the one entry a citation names; candidates() gives every
entry that any test puts forward, with the test and its score
(`corpus lookup --reference`).

The hard part is that these citations are transcribed from other papers'
bibliographies, so they carry that bibliography's errors. Exact substring
matching of a manifest title inside the citation therefore misses on a single
wrong letter: `rauhut2016b` prints Farke & Sertich 2013 as "An abelisaurid
theropod dinosaur from the Turonian of Madagascar" where the real title is
"An Abelisauroid ...". One deleted `o` and the paper reads as unheld, which is
how `farke2013a` sat in the candidate list as an acquisition target while its
PDF was already on disk.

So three tests, cheapest first:

  1. DOI equality -- definitive when both sides have one.
  2. Manifest title as a substring of the citation -- the common case.
  3. Similarity between the manifest title and the title parsed OUT of the
     citation, gated on the year agreeing within one.

Test 3 compares title against TITLE. Comparing against the whole citation
string would dilute the score with the author list and journal (Farke scores
0.76 that way, 0.99 against the title alone), so the threshold would have to
drop far enough to admit real false positives.
"""
import re
import unicodedata
from difflib import SequenceMatcher

# Title similarity floor for test 3. 0.93 admits a wrong letter or two in a
# 60-character title while still rejecting different papers by the same author.
TITLE_FUZZ = 0.93

# Abbreviations carrying an internal period, which must not end the title.
_ABBR = {"sp", "spp", "nov", "gen", "cf", "aff", "ssp", "subsp", "var", "st",
         "mt", "mts", "fm", "mr", "dr", "ed", "eds", "vol", "no", "pp", "al",
         "jr", "sr", "ser", "figs", "fig", "n"}
_YEAR = re.compile(r"(1[89]\d\d|20[0-2]\d)")


def deacc(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s or "")
                   if unicodedata.category(c) != "Mn")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", deacc(s).lower())


def title_of(cite: str) -> str:
    """The title portion of a citation: after the year, to the sentence end.

    The sentence end is not the first ". " -- author initials ("R. R.") and
    taxonomic abbreviations ("gen. nov.") carry internal periods, so a naive
    split truncates the title mid-name.
    """
    m = _YEAR.search(cite or "")
    rest = ((cite or "")[m.end():] if m else (cite or "")).lstrip(" .,)]:;")
    cut = len(rest)
    for mm in re.finditer(r"\.\s+", rest):
        before = re.search(r"([A-Za-z]+)$", rest[:mm.start()])
        w = before.group(1).lower() if before else ""
        if w in _ABBR or len(w) == 1:
            continue
        cut = mm.start()
        break
    return re.sub(r"\s+", " ", rest[:cut]).strip(" .,")


def years_in(s: str) -> set[str]:
    return set(_YEAR.findall(s or ""))


# A stub-orphan (a key acquired before the bib carries it) has a BLANK
# citation, so it has no title to match against and reads as unheld forever --
# caselli2001z was acquired, converted and translated, and its own row in the
# candidate list still showed as an acquisition target. Its markdown does carry
# the title, in the first heading, so use that. Both files are read: a
# translated paper's .md holds the ENGLISH title while the citing bibliography
# prints the original, which survives in .original.md.
_H1 = re.compile(r"(?m)^#{1,3}\s+(.+?)\s*$")
# A first heading is not always the title -- on some conversions it is the
# journal masthead. Those must be rejected, because a citation contains its
# journal name too, so indexing "Revista de la Asociación Geológica Argentina"
# as colombi2015z's title would match every RAGA citation in the list.
_NOT_A_TITLE = re.compile(
    r"^\s*(revista|proceedings|journal|bulletin|boletin|boletín|memoir|memoirs|"
    r"acta|annals|annales|palaeontolog\w*\s+(society|electronica)|"
    r"references|abstract|introduction|contents|plate|figure|table|\d+)\b",
    re.IGNORECASE)
# ... or carries a volume/page/DOI signature, which a title does not.
_MASTHEAD = re.compile(r"\bv\.\s*\d+|\bvol\.?\s*\d+|\bDOI:|\b\d{4},\s*v", re.I)


def _markdown_titles(repo, key: str) -> list[str]:
    out = []
    for name in (f"markdown/{key}.md", f"markdown/{key}.original.md"):
        p = repo / name
        if not p.exists():
            continue
        try:
            head = p.read_text(errors="replace", encoding="utf-8")[:4000]
        except OSError:
            continue
        # Take the first of the opening headings that looks like a title. The
        # first heading alone was not enough: schweigert2007a opens with the
        # masthead "# N. Jb. Geol. Paläont. Abh." (too short, rightly
        # rejected) and has its title as the next "##" heading, so the stub
        # was unmatchable. Only the first three are tried, so a long section
        # heading further down cannot pose as the title.
        for m in list(_H1.finditer(head))[:3]:
            t = re.sub(r"[*_`]", "", m.group(1)).strip()
            if (len(norm(t)) >= 30 and not _NOT_A_TITLE.match(t)
                    and not _MASTHEAD.search(t)):
                out.append(t)
                break
    return out


def build_index(manifest: dict, repo=None) -> dict:
    """Lookup tables for holds(): by DOI, and a list of (title, key, has_pdf)."""
    from corpus.config import ROOT
    repo = repo or ROOT
    by_doi, titles = {}, []
    for k, v in manifest.items():
        c = v.get("citation") or {}
        d = (v.get("doi") or c.get("doi") or "").lower().strip()
        pdf = bool((v.get("acquisition") or {}).get("pdf_path"))
        yr = str(v.get("year") or c.get("year") or "") or _key_year(k)
        if d:
            by_doi.setdefault(d, (k, pdf))
        t = c.get("title") or ""
        # A bilingual title stores the original plus a bracketed gloss
        # ("Note sur les dinosauriens ... [Note on the sauropod ...]"). The
        # citing bibliography prints ONE of the two, so index three forms: the
        # whole string, the bracketed gloss, and -- easy to forget -- the part
        # BEFORE the bracket. Without that third form depéret1896a scored 0.66
        # whole and 0.59 on the gloss, while its French half alone scores 0.99.
        forms = [t]
        forms += re.findall(r"\[([^\]]{20,})\]", t)
        pre = t.split("[")[0].strip()
        if pre and pre != t:
            forms.append(pre)
        if not norm(t):
            forms = _markdown_titles(repo, k)
            # A stub acquired against a specific citation may record it in
            # acquisition.acquired_for. That covers what a markdown heading
            # cannot: babinot1980z's citation "title" is a list of five stage
            # names, while its first heading is just VALDONNIEN.
            af = ((v.get("acquisition") or {}).get("acquired_for") or "").strip()
            if af:
                # A short parsed "title" ("Map 16") is below the 30-char
                # floor and would leave the stub unmatchable; index the whole
                # recorded citation instead, whose author list is distinctive.
                t_af = title_of(af)
                forms.append(t_af if len(norm(t_af)) >= 30 else af)
        for f in forms:
            if len(norm(f)) >= 30:
                titles.append((f, k, pdf, yr))
    first_author, by_pages, pages_of, volumes = {}, {}, {}, {}
    for k, v in manifest.items():
        c = v.get("citation") or {}
        au = c.get("author") or ""
        af = ((v.get("acquisition") or {}).get("acquired_for") or "").strip()
        # A stub has no citation: its first author is the one in the citation
        # it was acquired for, else the surname its key is built from, and
        # its year the key's. Without them a stub passes every author and
        # year test unexamined (lucas1982z, a Discussion, was accepted for
        # the paper it discusses, whose title it repeats).
        first_author[k] = norm(au.split(",")[0].split(";")[0]) or first_surname(af) or _key_surname(k)
        pr = _page_range(c.get("pages") or "") or (_page_ranges(af)[-1] if af and _page_ranges(af) else None)
        yr = str(v.get("year") or c.get("year") or "") or _key_year(k)
        if pr:
            pages_of[k] = pr
        if pr and first_author[k] and yr:
            by_pages.setdefault((first_author[k], pr), []).append(
                (k, bool((v.get("acquisition") or {}).get("pdf_path")), yr))
        # The volume a chapter is in: the bib's booktitle, or for a stub the
        # whole citation it was acquired for (the volume is somewhere in it).
        volume = norm(c.get("booktitle") or "") or (norm(af) if af and re.search(r"\bin\b|\beds?\b", af, re.I) else "")
        if len(volume) >= 30 and first_author[k] and yr:
            volumes.setdefault((first_author[k], yr), []).append(
                (k, bool((v.get("acquisition") or {}).get("pdf_path")), volume, bool(norm(c.get("booktitle") or ""))))
    # Several entries can carry the same title: a renamed key left behind as
    # an orphan (maryankaosmolska1974a beside the held maryańska1974a), or a
    # cladogram-pass clade key (sereno1986marginocephalia beside sereno1986a).
    # Matching returns the first hit, so try entries with a PDF first. The sort
    # is stable, so manifest order still decides among equals.
    titles.sort(key=lambda row: not row[2])
    return {"by_doi": by_doi, "titles": titles, "first_author": first_author,
            "by_pages": by_pages, "pages": pages_of, "volumes": volumes}


_KEY = re.compile(r"^(\D+?)((?:1[5-9]|20)\d\d)[a-z]?$")


def _key_year(key: str) -> str:
    m = _KEY.match(key)
    return m.group(2) if m else ""


def _key_surname(key: str) -> str:
    m = _KEY.match(key)
    return norm(m.group(1)) if m else ""


_PAGES = re.compile(r"(?<![\d.])(\d{1,4})\s*[\u2013\u2014-]{1,2}\s*(\d{1,4})(?!\d)(?!\.\d)")


def _page_range(s: str) -> str | None:
    """The LAST 'n-m' range in a string, normalised to 'n-m' (m > n)."""
    hits = []
    for a, b in _PAGES.findall(s or ""):
        ai, bi = int(a), int(b)
        # Elided end page, a standard bibliographic form: "255-68" is 255-268.
        if bi < ai and len(b) < len(a):
            bi = int(a[:len(a) - len(b)] + b)
        hits.append((ai, bi))
    hits = [(a, b) for a, b in hits if b > a and not (1800 <= a <= 2030)]
    return f"{hits[-1][0]}-{hits[-1][1]}" if hits else None


def _page_ranges(s: str) -> list[str]:
    """Every 'n-m' range in a string, normalised like _page_range(). An entry
    can print several: "p. 271-278, pls. 64-71" has the pages first and the
    plates last."""
    out = []
    for a, b in _PAGES.findall(s or ""):
        ai, bi = int(a), int(b)
        if bi < ai and len(b) < len(a):
            bi = int(a[:len(a) - len(b)] + b)
        if bi > ai and not (1800 <= ai <= 2030) and f"{ai}-{bi}" not in out:
            out.append(f"{ai}-{bi}")
    return out


def _words(s: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", deacc(s).lower()) if len(w) > 2]


def _is_subsequence(short: list[str], long: list[str]) -> bool:
    """Every word of `short`, in order, somewhere in `long`."""
    it = iter(long)
    return all(w in it for w in short)


def first_surname(cite: str) -> str:
    """The entry's first author, past what a reference list puts before the
    name: emphasis marks ("**Bauer, C.M.** 1916"), a list marker, a number
    ("[12]", "12.")."""
    m = re.match(r"(?:[\s*_>•\[-]|\[\d+\]|\(\d+\)|\d+[.)]\s)*([A-Z\u00C0-\u00DE][\w'\u2019-]+)", cite or "")
    return norm(m.group(1)) if m else ""


def holds(cite: str, doi: str | None, idx: dict) -> tuple[str | None, bool, str | None]:
    """(key, has_pdf, how) for the manifest entry this citation names, or Nones."""
    if doi:
        hit = idx["by_doi"].get(doi.lower().strip())
        if hit:
            return hit[0], hit[1], "doi"
    nc = norm(cite)
    for t, k, pdf, _yr in idx["titles"]:
        nt = norm(t)
        if len(nt) >= 35 and nt[:50] in nc:
            return k, pdf, "title"
    # Fuzzy, title against title, gated on the year.
    ct = title_of(cite)
    nct = norm(ct)
    cyears = years_in(cite)
    best = None
    # The length floor guards the FUZZY test only: a short cited title cannot
    # score meaningfully against a long real one. It must not short-circuit the
    # containment test below, which exists precisely for short cited titles.
    if len(nct) >= 30:
        for t, k, pdf, yr in idx["titles"]:
            if yr and cyears and not any(abs(int(yr) - int(y)) <= 1 for y in cyears):
                continue
            r = SequenceMatcher(None, norm(t), nct).ratio()
            if r >= TITLE_FUZZ and (best is None or r > best[0]):
                best = (r, k, pdf)
    if best:
        return best[1], best[2], f"fuzzy {best[0]:.2f}"

    # Fourth test: the citation's title is a TRUNCATION or ABBREVIATION of the
    # real one, so similarity is low by construction and no threshold helps.
    #   arcucci2003a  "A new Triassic carnivorous dinosaur from Argentina"
    #                 cited as "A new Triassic dinosaur"            (0.63)
    #   krause2007a   cited truncated mid-title at "... taxonomy,"
    # Accept only when every word of the cited title appears IN ORDER in the
    # manifest title, AND the year agrees, AND the citation's first surname is
    # the entry's first author -- a generic fragment like "A new Triassic
    # dinosaur" must not match on the title alone.
    # Fifth test, for titles too short for any of the above: same first
    # author, year within one, and the same page range. seeley1893a is
    # "On Omosaurus phillipsi (Seeley)", pp. 52-57, and the citation's whole
    # title is "Omosaurus phillipsi" -- two words, below every length floor --
    # but "Seeley ... 1892:52-57" names the same six pages.
    pr = _page_range(cite)
    fs0 = first_surname(cite)
    if pr and fs0:
        for k, pdf, yr in idx["by_pages"].get((fs0, pr), []):
            if not cyears or any(abs(int(yr) - int(y)) <= 1 for y in cyears):
                return k, pdf, "pages"

    cw = _words(ct)
    if len(cw) < 3:
        return None, False, None
    fs = first_surname(cite)
    for t, k, pdf, yr in idx["titles"]:
        if yr and cyears and not any(abs(int(yr) - int(y)) <= 1 for y in cyears):
            continue
        if fs and fs not in idx["first_author"].get(k, ""):
            continue
        if _is_subsequence(cw, _words(t)):
            return k, pdf, "contained"
    return None, False, None


NEAR_MISS = 0.75          # candidates() also shows similar titles below TITLE_FUZZ, not accepted
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>\]]+")


def candidates(cite: str, idx: dict, doi: str | None = None, limit: int = 8) -> list[dict]:
    """Every manifest entry that some test of holds() puts forward for this
    citation: [{"key", "test", "score", "accepted", "pdf"}], best first.

    A citation copied from a paper's reference list carries that list's
    errors, so nothing here is a silent single answer: "accepted" says
    whether holds() would take the candidate on that test, and similar
    titles under the acceptance threshold are listed as near misses.
    """
    found: dict[str, dict] = {}

    def offer(key, pdf, test, score, accepted):
        row = {"key": key, "test": test, "score": round(score, 2), "accepted": accepted, "pdf": bool(pdf)}
        best = found.get(key)
        if best is None or (accepted, score) > (best["accepted"], best["score"]):
            found[key] = row

    if not doi:
        m = _DOI.search(cite or "")
        doi = m.group(0).rstrip(".,;)") if m else None
    if doi and doi.lower().strip() in idx["by_doi"]:
        key, pdf = idx["by_doi"][doi.lower().strip()]
        offer(key, pdf, "doi", 1.0, True)
    nc = norm(cite)
    nct = norm(title_of(cite))
    cyears = years_in(cite)

    def year_ok(yr):
        return not (yr and cyears) or any(abs(int(yr) - int(y)) <= 1 for y in cyears)

    fs = first_surname(cite)
    # Page ranges the entry prints, without what a link's address adds
    # ("S0195-6671" read as pages 195-6671).
    cite_pages = [tuple(map(int, r.split("-"))) for r in _page_ranges(re.sub(r"\]\([^)]*\)|https?://\S+", " ", cite))]

    def clash(k, yr) -> str:
        """Why a matching title is still not this paper, or "".

        An entry that gives no author to compare (a dash for a repeated
        author: "——, 1981, Magnetic polarity zonation ...") was accepted for
        lucas1982z, the Discussion of that paper, which repeats its title.
        Without an author the year must agree; and unless author and year
        both agree, the entry's pages must overlap the paper's (overlap, not
        equality: citing papers misprint a first or last page)."""
        author = idx["first_author"].get(k, "")
        agree = bool(fs and author and (fs in author or author in fs) and yr and yr in cyears)
        held = idx.get("pages", {}).get(k)
        if held and cite_pages and not agree:
            a, b = map(int, held.split("-"))
            if not any(x <= b and a <= y for x, y in cite_pages):
                return "other pages"
        if not fs and yr and cyears and yr not in cyears:
            return "another year and no author to compare"
        return ""

    for t, k, pdf, yr in idx["titles"]:
        nt = norm(t)
        # The same title under another first author and another year is a
        # different work: a Discussion or Reply, a reprint, a review.
        author = idx["first_author"].get(k, "")
        other = bool(fs and author and fs not in author and author not in fs and yr and cyears and yr not in cyears)
        if len(nt) >= 35 and nt[:50] in nc:
            if other:
                offer(k, pdf, "title, but another first author and year", 0.8, False)
            elif clash(k, yr):
                offer(k, pdf, "title, but " + clash(k, yr), 0.8, False)
            else:
                offer(k, pdf, "title", 1.0, True)
        elif len(nct) >= 30 and year_ok(yr):
            r = SequenceMatcher(None, nt, nct).ratio()
            if r >= NEAR_MISS:
                offer(k, pdf, "similar title", r, r >= TITLE_FUZZ and not other and not clash(k, yr))
    for pr in _page_ranges(cite) if fs else []:
        for k, pdf, yr in idx["by_pages"].get((fs, pr), []):
            if year_ok(yr):
                offer(k, pdf, "author, year and pages", 1.0, True)
    # An entry that gives only the part's title, where the manifest has the
    # series title before it ("Contributions to ... 1. Stratigraphy of a part
    # of the Chaco River Valley"): the entry's title up to its colon, inside
    # the manifest title, with the first author agreeing.
    part = norm(title_of(cite).split(":")[0])
    if len(part) >= 30 and fs:
        for t, k, pdf, yr in idx["titles"]:
            if year_ok(yr) and fs in idx["first_author"].get(k, "") and part in norm(t):
                offer(k, pdf, "title inside the paper's title", 0.95, not clash(k, yr))
    cw = _words(title_of(cite))
    if len(cw) >= 3:
        for t, k, pdf, yr in idx["titles"]:
            if year_ok(yr) and (not fs or fs in idx["first_author"].get(k, "")) and _is_subsequence(cw, _words(t)):
                offer(k, pdf, "title words contained", 0.9, not clash(k, yr))
    # An entry with no article title ("Fassett, J. E. in Geologic Assessment
    # of Coal in the Colorado Plateau ... (Professional Paper 1625-B, 2000)"):
    # the first author, the year and the volume. Accepted only when it is
    # that author's one chapter of the year in the volume.
    # Tried only when no title or page test accepted anything.
    for y in cyears if fs and not any(row["accepted"] for row in found.values()) else []:
        same = []
        for k, pdf, volume, exact in idx.get("volumes", {}).get((fs, y), []):
            if clash(k, y) or (idx.get("pages", {}).get(k) and cite_pages):
                continue                     # the entry prints pages: the page test has spoken
            if exact:
                shared = len(volume) if volume[:50] in nc else 0
            else:
                shared = SequenceMatcher(None, volume, nc, autojunk=False).find_longest_match(0, len(volume), 0, len(nc)).size
            if shared >= 40:
                same.append((k, pdf))
        for k, pdf in same:
            offer(k, pdf, "author, year and volume" + ("" if len(same) == 1 else f" ({len(same)} chapters share them)"),
                  0.9 if len(same) == 1 else 0.7, len(same) == 1)
    return sorted(found.values(), key=lambda row: (not row["accepted"], -row["score"], row["key"]))[:limit]
