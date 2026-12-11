#!/usr/bin/env python3
# corpus-command: supplements | which papers mention supplementary material, and which supplements are held for them
"""
For each paper: the supplements held under it, and the sentences where the
paper mentions supplementary material (`corpus supplements --keys FILE`, or
`--key K`, repeatable). No model call. Prints JSON. A supplement's own key
({parent}-{name}) is answered by its parent's report, with "asked_as".

Per paper:

  supplements   the held {parent}-{name} files: format, size, pages, whether
                converted, and the designation its text opens with ("S1 Text")
  mentions      how many sentences outside the reference list mention
                supplementary material
  named_files   each file the paper names ("Table S1", "S1 Table",
                "Supplementary Table 1", "Online Resource 2", "Appendix S1",
                "Additional file 3"), how often, and "held": the supplement
                whose name or opening line carries that designation; else
                "same_number": held supplements with that number in their
                name, and "named_in": held supplements whose text prints the
                designation (either may be it; neither is known to be)
  passages      up to --max-passages sentences with their PDF page and the
                forms matched, the ones naming a file not seen before first
  about         what the mentioning sentences speak of, by their words: ages
                and stratigraphy, phylogenetic data, measurements, specimens,
                figures and scans (also on each passage and named file; a
                guess for sorting, not a description of the file)
  supplements_of_other_works
                sentences that mention the supplement of a work the paper
                cites ("see his supplemental material table 2", "Sues and
                Averianov (2009: electronic supplement 4)"): a lead on that
                other work, not counted here
  lead          "supplement not held": mentions, and nothing held
                "named file not matched": something is held, but a file the
                paper names matches none of it in any of those three ways
                absent otherwise

What counts as a mention: supplementary / supplemental (and the French,
Spanish and German words), supporting information, electronic supplementary
material, SI Appendix, a numbered S-file, online resource, additional file,
data repository item, extended data, and the data archives Dryad, MorphoBank,
Zenodo, figshare, TreeBASE, MorphoSource, OSF. The bare noun "supplement" is
not counted (a journal's "Supplement to number 3", "to supplement"), only
"online/data/electronic supplement" and "Supplement 1". The adjective alone
("supplemental fragments", "supplemental material catalogued as part of the
holotype") counts only before a file noun and in a reference position (in
brackets, after "see"/"in"/"available", capitalised, numbered, or in a
sentence with a link), and never in a paper older than 1990.

A lead is for a person to judge from the sentence: an "Appendix S1" bound
into the PDF, or a data archive that only holds scans, is not a file worth
fetching. A translated paper is searched in its translation.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from corpus import manifest, passages
from corpus.config import ROOT
from corpus.keys import nfc, validate
from corpus.quotes import Part, paper_paths
from corpus.supplementary import resolve_parent

KIND = (r"tables?|figs?\.?|figures?|texts?|data ?sets?|data|files?|appendi(?:x|ces)|movies?|videos?|notes?|documents?|"
        r"methods|information|materials?")
FORMS = {
    "supplementary": re.compile(r"\b(?:supplementa(?:ry|l)|suppl\.|supplémentaires?|suplementari[oa]s?|ergänzende[rsn]?)\b", re.I),
    "supplement": re.compile(r"\b(?:online|on-line|data|electronic|digital|web)[ -]supplements?\b|\bsupplements? (?:S?\d+|[A-Z]\b)", re.I),
    "supporting information": re.compile(r"\bsupporting (?:online )?(?:information|materials?|data|text|tables?|figures?)\b|"
                                         r"\b(?:see|in|the) (?:SOM|ESM)\b|\b(?:SOM|ESM)(?= (?:text|figs?|tables?|for|\d)|\))"),
    "SI": re.compile(r"\bSI (?:Appendix|Text|Tables?|Figs?\.?|Figures?|Datasets?|Materials?|Methods)\b"),
    "S-file": re.compile(rf"\b(?:{KIND}) S\d+[A-Za-z]?\b|\bS\d+ (?:{KIND})\b", re.I),
    "online resource": re.compile(r"\bonline (?:resources?|appendi(?:x|ces)|materials?|data|tables?|figures?)\b|\bonline[- ]only\b", re.I),
    "additional file": re.compile(r"\badditional (?:files?|data files?) \d+", re.I),
    "data repository": re.compile(r"\bdata repository\b|\bdepository item\b", re.I),
    "extended data": re.compile(r"\bextended data\b", re.I),
    "data archive": re.compile(r"\b(?:Dryad|MorphoBank|Zenodo|figshare|TreeBASE|MorphoSource|Open Science Framework|osf\.io)\b", re.I),
}
# A named file, in whichever order the paper prints it -> ("table", "1").
NAMED = [
    re.compile(rf"\b(?:supplementa(?:ry|l)|suppl\.|supporting|SI) (?:online )?(?P<kind>{KIND}) S?(?P<n>\d+)", re.I),
    re.compile(rf"\b(?P<kind>{KIND}) S(?P<n>\d+)", re.I),
    re.compile(rf"\bS(?P<n>\d+) (?P<kind>{KIND})\b", re.I),
    re.compile(r"\b(?P<kind>online resource|additional file|additional data file|data repository item|supplement) (?P<n>\d+)", re.I),
]
KIND_NAME = {"figs": "figure", "fig": "figure", "figures": "figure", "appendices": "appendix", "data set": "dataset",
             "data sets": "dataset", "datasets": "dataset", "additional data file": "additional file"}
SENTENCE_END = re.compile(r"(?<=[.!?])[\"'’”)\]]*\s+(?=[\"'‘“(\[]?[A-Z0-9*_])")
ABBREVIATION = re.compile(r"\b(?:Figs?|Tabs?|Suppl|vs|cf|e\.g|i\.e|et al|sp|spp|pp?|no|vol|ca|c)\.$", re.I)
MARKUP = re.compile(r"[*_`]|<[^>]+>|\\|\[(?=[^\]]*\]\()|\]\([^)]*\)")      # emphasis, tags, a link's brackets and target


def kind_of(word: str) -> str:
    word = re.sub(r"\s+", " ", word.lower().rstrip("."))
    word = KIND_NAME.get(word, word)
    return word[:-1] if word.endswith("s") and word not in ("methods",) else word


def named_in(text: str) -> list[tuple[str, str]]:
    """[(kind, number)] of the files a passage names, in order, without repeats."""
    found = [(m.start(), kind_of(m.group("kind")), m.group("n")) for pattern in NAMED for m in pattern.finditer(text)]
    return list(dict.fromkeys((kind, n) for _, kind, n in sorted(found)))


def sentences(paragraph: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence; a cut after "Fig." or "et al." is undone."""
    cuts, at = [], 0
    for m in SENTENCE_END.finditer(paragraph):
        if ABBREVIATION.search(paragraph[at:m.start()]):
            continue
        cuts.append((at, m.start()))
        at = m.end()
    cuts.append((at, len(paragraph)))
    return [(a, b) for a, b in cuts if paragraph[a:b].strip()]


def held_supplements(key: str, entry: dict) -> list[dict]:
    out = []
    for name, record in sorted((entry.get("supplementary") or {}).items()):
        source = ROOT / (record.get("pdf_path") or f"supplementary/{key}-{name}.pdf")
        text = ROOT / (record.get("markdown_path") or f"markdown/supplementary/{key}-{name}.md")
        body = MARKUP.sub("", text.read_text(encoding="utf-8", errors="replace")) if text.is_file() else ""
        opening = body[:120]                 # its own designation; further on it names its companions
        out.append({"key": f"{key}-{name}", "name": name, "format": source.suffix.lstrip(".").lower() or None,
                    "bytes": source.stat().st_size if source.is_file() else None, "pages": record.get("page_count"),
                    "converted": text.is_file(), "opens_with": [f"{kind} S{n}" for kind, n in named_in(opening)][:1],
                    "names": sorted({f"{kind} S{n}" for kind, n in named_in(body)})})
    return out


def match(kind: str, n: str, held: list[dict]) -> dict:
    """Which held supplement is the named file, as far as names can tell."""
    same_number = []
    for supplement in held:
        if f"{kind} S{n}" in supplement["opens_with"]:
            return {"held": supplement["key"], "by": "the supplement's opening text"}
        name = supplement["name"].lower()
        numbers = re.findall(r"(?<![a-z])s?0*(\d+)(?![0-9])", re.sub(r"[-_]", " ", name))
        if n in numbers:
            if kind.replace(" ", "") in name.replace("-", "") or kind[:3] in re.split(r"[-_ ]", name):
                return {"held": supplement["key"], "by": "the supplement's name"}
            same_number.append(supplement["key"])
    named = [supplement["key"] for supplement in held if f"{kind} S{n}" in supplement["names"]]
    return {"held": None, **({"same_number": same_number} if same_number else {}), **({"named_in": named} if named else {})}


# The adjective alone is ordinary English ("a fork or supplementary rib",
# "this supplemental material was catalogued as part of the holotype"): it
# counts only in a reference position.
ADJECTIVE = re.compile(r"\b(?:supplementa(?:ry|l)|supplémentaires?|suplementari[oa]s?|ergänzende[rsn]?)\b", re.I)
REFERRED = re.compile(r"\b(?:see|view|in|as|from|with|available|provided|given|found|included|presented|listed|shown|detailed|"
                      r"described|deposited|accompanying|electronic|online|download\w*)\b[^.;]{0,40}$", re.I)
ONLINE = re.compile(r"\bonline\b|\belectronic\b|https?:|\bdoi\b|www\.|\bavailable\b|\bdownload", re.I)
FILE_NOUN = re.compile(rf"^\W{{0,3}}(?:online )?(?:{KIND}|content|section|results|discussion|references|pdf)\b", re.I)
FIRST_SUPPLEMENTS = 1990                     # no paper before this has a supplement to fetch
# The supplement of a work the paper cites: "see his supplemental material
# table 2", "Sues and Averianov (2009: fig. 2, electronic supplement 4)",
# "the online appendix for Yates and Kitching (2003)".
AUTHOR_YEAR = r"[A-ZÀ-Þ][\w'’-]+(?: et al\.?| (?:and|&) [A-ZÀ-Þ][\w'’-]+)?,? \(?(?:19|20)\d\d[a-z]?"
OTHERS_BEFORE = re.compile(rf"\b(?:his|her|their)\b[^.;]{{0,20}}$|{AUTHOR_YEAR}:[^;)]{{0,40}}$|[A-ZÀ-Þ][\w-]+[’']s? [^.;]{{0,12}}$")
OTHERS_AFTER = re.compile(rf"^[^.;]{{0,40}}\b(?:of|for|in|from|by) {AUTHOR_YEAR}")
ABOUT = {
    "ages and stratigraphy": re.compile(r"\bages?\b|\bdat(?:es?|ing|ed)\b|geochronolog|U[–-]Pb|Ar/\s?(?:39)?Ar|\bzircons?\b|isotop|"
                                        r"stratigraph|\bsections?\b|palynolog|\blocalit(?:y|ies)\b|coordinates|\bGPS\b", re.I),
    "phylogenetic data": re.compile(r"character(?:s| matrix| list| states?| scor| cod| descriptions?)|\bmatri(?:x|ces)\b|phylogen|"
                                    r"cladist|\bTNT\b|nexus|consensus|synapomorph|\bscor(?:ed|ings?)\b", re.I),
    "measurements": re.compile(r"measurements?|morphometr|\bdimensions\b|\braw data\b|regression", re.I),
    "specimens": re.compile(r"specimen (?:list|numbers?|data)|list of (?:specimens|material)|referred (?:specimens|material)|"
                            r"catalogue numbers?|accession", re.I),
    "figures and scans": re.compile(r"\bfigs?\b|figures?|photograph|\bimages?\b|videos?|movies?|\b3D\b|three-dimensional|"
                                    r"\bCT\b|\bscans?\b|\bmodels?\b", re.I),
}


def counted(forms: list[str], plain: str, year: int | None) -> bool:
    """Whether a sentence's matches are a mention of supplementary material."""
    if forms != ["supplementary"]:
        return True
    if year and year < FIRST_SUPPLEMENTS:
        return False
    if len(plain.strip()) < 60 and ONLINE.search(plain) or len(plain.split()) <= 4:
        return True                              # a heading: "Supplementary data"
    for m in ADJECTIVE.finditer(plain):
        if not FILE_NOUN.match(plain[m.end():m.end() + 30]):
            continue                             # "supplemental fragments", "supplementary rib"
        before = plain[:m.start()]
        if before.count("(") > before.count(")") or REFERRED.search(before) or ONLINE.search(plain) \
                or re.match(r"\W{0,3}[A-Za-z. ]{0,20}S?\d", plain[m.end():]) or m.group(0)[0].isupper():
            return True
    return False


def of_another_work(plain: str) -> bool:
    spots = [m for pattern in FORMS.values() for m in pattern.finditer(plain)]
    return bool(spots) and all(OTHERS_BEFORE.search(plain[:m.start()]) or OTHERS_AFTER.match(plain[m.end():]) for m in spots)


def report(key: str, entry: dict | None, most: int) -> dict:
    paths = paper_paths(key) if entry is not None else []
    out: dict = {"key": key, "held": bool(paths)}
    if entry is None:
        out["problem"] = "not a key of the manifest"
        return out
    held = held_supplements(key, entry)
    out["supplements"] = held
    if not paths:
        return out
    year = str(entry.get("year") or (entry.get("citation") or {}).get("year") or "") or "".join(re.findall(r"(?:1[6-9]|20)\d\d", key)[:1])
    year = int(year) if year[:4].isdigit() else None
    label, path = paths[0]
    part = Part(label, path)
    in_references = passages.ReferenceFinder(part.text)
    found, others, counts, about = [], [], {}, {}
    for start, end in part.paragraphs():
        if in_references(start, end):
            continue
        paragraph = part.text[start:end]
        for a, b in sentences(paragraph):
            sentence = paragraph[a:b]
            plain = MARKUP.sub("", sentence)
            forms = [name for name, pattern in FORMS.items() if pattern.search(plain)]
            if not forms or not counted(forms, plain, year):
                continue
            files = named_in(plain)
            topics = [name for name, pattern in ABOUT.items() if pattern.search(plain)]
            passage = {"page": part.page_at(start + a), "forms": forms, "files": [f"{kind} S{n}" for kind, n in files],
                       "about": topics, "sentence": re.sub(r"\s+", " ", sentence).strip()[:500]}
            if of_another_work(plain):
                others.append(passage)
                continue
            for item in files:
                counts[item] = counts.get(item, 0) + 1
                about.setdefault(item, set()).update(topics)
            found.append(passage)
    out["mentions"] = len(found)
    out["about"] = [name for name in ABOUT if any(name in p["about"] for p in found)]
    out["named_files"] = [{"file": f"{kind} S{n}", "mentions": count, "about": [name for name in ABOUT if name in about[(kind, n)]],
                           **match(kind, n, held)}
                          for (kind, n), count in sorted(counts.items(), key=lambda kv: (kv[0][0], int(kv[0][1])))]
    for supplement in held:
        supplement.pop("names")
    seen: set[str] = set()
    first, rest = [], []
    for passage in found:                    # a sentence naming a file not shown yet goes first
        new = [f for f in passage["files"] if f not in seen]
        seen.update(new)
        (first if new or not passage["files"] and len(first) < 3 else rest).append(passage)
    first.sort(key=lambda p: "ages and stratigraphy" not in p["about"])      # stable: ages first, page order kept
    out["passages"] = (first + rest)[:most]
    if len(found) > most:
        out["passages_not_shown"] = len(found) - most
    if others:
        out["supplements_of_other_works"] = others[:most]
    unmatched = [f["file"] for f in out["named_files"] if not (f["held"] or f.get("same_number") or f.get("named_in"))]
    if found and not held:
        out["lead"] = "supplement not held"
    elif unmatched and held:
        out["lead"] = "named file not matched"
        out["named_files_not_matched"] = unmatched
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys", help="file of citation keys, one a line")
    ap.add_argument("--key", action="append", default=[])
    ap.add_argument("--max-passages", type=int, default=8)
    ap.add_argument("--leads-only", action="store_true", help="print only the papers with a lead")
    args = ap.parse_args()
    keys = [nfc(k) for k in args.key]
    if args.keys:
        keys += [nfc(line.split("#")[0].strip()) for line in Path(args.keys).read_text(encoding="utf-8").splitlines()
                 if line.split("#")[0].strip()]
    keys = list(dict.fromkeys(validate(k) for k in keys))
    if not keys:
        ap.error("give --keys or --key")
    entries = manifest.load(track=False)
    asked: dict[str, list[str]] = {}         # a supplement's own key is answered by its parent's report
    for key in keys:
        parent = None if key in entries else resolve_parent(key, entries.keys())
        asked.setdefault(parent[0] if parent else key, []).extend([key] if parent else [])
    papers = []
    for key, supplements in asked.items():
        paper = report(key, entries.get(key), args.max_passages)
        if supplements:
            paper = {"key": key, "asked_as": supplements, **{k: v for k, v in paper.items() if k != "key"}}
        papers.append(paper)
    summary = {"papers": len(papers), "not_held": [p["key"] for p in papers if not p["held"]],
               "with_supplements_held": sum(bool(p.get("supplements")) for p in papers),
               "mentioning_supplementary_material": sum(bool(p.get("mentions")) for p in papers),
               "supplement_not_held": [p["key"] for p in papers if p.get("lead") == "supplement not held"],
               "named_file_not_matched": [p["key"] for p in papers if p.get("lead") == "named file not matched"],
               "leads_about_ages_and_stratigraphy": [p["key"] for p in papers
                                                     if p.get("lead") and "ages and stratigraphy" in p.get("about", [])]}
    if args.leads_only:
        papers = [p for p in papers if p.get("lead")]
    json.dump({"summary": summary, "papers": papers}, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
