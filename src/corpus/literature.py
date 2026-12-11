"""The entries of a book's shared reference list that one chapter cites.

An edited book with a single reference list (The Dinosauria) leaves a chapter
read by itself with citations and no titles. entries() parses the list;
citations() finds the author-year citations in a chapter's text; match()
pairs them on (first author's surname, year with its letter), which such a
list keeps nearly unique by lettering years per first author. A key shared by
several entries (one first author, different co-authors, same year) returns
all of them. What cannot be matched is returned too, never dropped silently.
"""
from __future__ import annotations

import re
import unicodedata

YEAR = r"(?:1[5-9]\d\d|20\d\d)[a-z]?|[Ii]n press[a-z]?"
ENTRY = re.compile(rf"^(?P<authors>.{{1,400}}?)\.?,?\s+(?P<year>{YEAR})(?:[–\-/]\d{{1,4}})?[.,](?:\s|$)")
DASH = re.compile(r"^[—–\-_]{2,}")
PARTICLES = {"de", "del", "della", "den", "der", "di", "du", "la", "le", "van", "von", "st", "saint", "ten", "dal", "dos", "da"}
NAME = r"[A-Z][A-Za-zÀ-ÿ'’\-]+"
GROUP = re.compile(
    rf"(?P<lead>(?:(?:{NAME}|de|del|della|den|der|di|du|la|le|van|von|dal|dos|da) ){{0,2}})"
    rf"(?P<first>{NAME})"
    rf"(?P<rest>(?:, {NAME})*(?:,? (?:and|et|&|und|y) {NAME}| et al\.?| and others)?)"
    rf"(?:'s|’s)?,? ?[\(\[]?"
    rf"(?P<years>(?:{YEAR})(?:(?:, ?| and |, and )(?:{YEAR}))*)")
NOT_NAMES = {"table", "fig", "figs", "figure", "figures", "after", "although", "since", "from", "in", "see",
             "and", "by", "of", "the", "until", "before", "during", "when", "while", "following", "contra",
             "sensu", "non", "partim", "january", "february", "march", "april", "may", "june", "july",
             "august", "september", "october", "november", "december"}


def fold(text: str) -> str:
    flat = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", "", flat.lower().replace("-", " ").replace("’", "").replace("'", "")).strip()


def surname(author: str) -> str:
    """Folded surname of "Surname, A. B." or "Surname A.-B." (no comma)."""
    first = author.split(",")[0]
    first = re.sub(r"(?: [A-Z]\.?(?:-?[A-Z]\.?)*)+$", "", first.strip())
    return fold(first)


def forms(name: str) -> set[str]:
    """The spellings a surname is looked up under: as folded, closed up
    ("di croce" and "dicroce"), and without leading particles ("de queiroz"
    is cited as "Queiroz")."""
    words = name.split()
    out = {name, "".join(words)}
    while len(words) > 1 and words[0] in PARTICLES:
        words = words[1:]
        out |= {" ".join(words), "".join(words)}
    return out


AUTHOR_START = re.compile(r"^(?:(?:de|del|di|du|la|le|van|von|d') ?){0,2}[A-Z][A-Za-zÀ-ÿ'’\- ]{1,40}"
                          r"(?:, (?:[A-Z]\.|[A-Z][a-z]+ [A-Z]\.|Jr\.|de |von |van )| [A-Z]\.)")
INLINE_DASH = re.compile(r"(?<=[.\]\)]) (?=[—–]{2,}[.,*]* )")


def entries(text: str) -> list[dict]:
    """The reference list's entries: {"key": (surname, year), "text", "offset"},
    and for an entry that opens with a long dash, "head": the authors of the
    entry the dash refers back to, as printed there. The year may be followed
    by a full stop ("Abel, O. 1912. Title") or a comma ("Abel, O., 1912, Title").

    A long dash at the start stands for the first author (or all authors) of
    the entry above. Conversion sometimes runs two entries into one line
    ("... 17: 181-182. ———. 1879c. Notice of ...") or breaks one over two;
    a dash entry inside a line is cut out as its own entry, and a line that
    starts neither with a dash nor with "Surname, I." continues the entry
    above."""
    out, previous, head, at = [], "", "", 0
    for line in text.split("\n"):
        offset, at = at, at + len(line) + 1
        body = re.sub(r"[*_\\]", "", re.sub(r"^\s*[-•]\s+", "", line)).strip()
        if not body or body.startswith("<!--"):
            continue
        for piece in INLINE_DASH.split(body):
            piece = piece.strip()
            m = ENTRY.match(piece)
            dash = DASH.match(piece)
            if not m or not (dash or AUTHOR_START.match(piece)):
                if out:
                    out[-1]["text"] += " " + piece
                continue
            if not dash:
                previous, head = surname(m.group("authors")), m.group("authors").strip()
            if previous:
                out.append({"key": (previous, m.group("year").lower()), "text": piece, "offset": offset})
                if dash:
                    out[-1]["head"] = head
    return out


def citations(text: str) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """{(citation as printed, year): [(surname, year), ...]} for every
    author-year citation in a chapter. The surname is the first author's;
    when another capitalized word or a particle precedes it ("Altirhinus
    Norman, 1998", "Le Loeuff 1995") both readings are given, the plain one
    first, and match() takes whichever the list has."""
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"[*_\\|]", " ", text)
    text = re.sub(r"\s+", " ", text)
    found: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for m in GROUP.finditer(text):
        lead = m.group("lead").split()
        names = [m.group("first")] + ([lead[-1] + " " + m.group("first")] if lead else [])
        # "Jinzhousaurus, Wang and Xu 2001a": a word and a comma before the
        # authors reads as a first author; the later names are tried last.
        names += re.findall(NAME, m.group("rest"))[:2] if "," in m.group("rest") else []
        names = [fold(name) for name in names if fold(name) and fold(name) not in NOT_NAMES]
        printed = (m.group("first") + m.group("rest")).strip()
        for year in re.findall(YEAR, m.group("years")):
            readings = found.setdefault((printed, year.lower()), [])
            readings += [(name, year.lower()) for name in names if (name, year.lower()) not in readings]
    return found


def match(chapter: str, reference_list: str) -> dict:
    """{"entries": matched entries in list order, "loose": the entries among
    them matched only on the year because the letter differs ("Seeley 1888"
    against 1888a and 1888b: all are given), "unmatched": citations as
    printed whose first author is in the list but not with that year,
    "unknown": citations whose first author the list does not have (some of
    these are not citations at all: "Formation 1985")}."""
    listed: dict[tuple[str, str], list[dict]] = {}
    by_year: dict[tuple[str, str], list[dict]] = {}
    for entry in entries(reference_list):
        for name in forms(entry["key"][0]):
            listed.setdefault((name, entry["key"][1]), []).append(entry)
            by_year.setdefault((name, entry["key"][1][:4]), []).append(entry)
    authors = {key[0] for key in listed}
    matched, loose, unmatched, unknown = {}, set(), [], []
    for (printed, year), readings in citations(chapter).items():
        label = f"{printed} {year}"
        hits = []
        for reading, y in readings:                       # in order: the first reading the list has
            hits = [entry for name in sorted(forms(reading)) for entry in listed.get((name, y), [])]
            if hits:
                break
        if not hits:
            for reading, y in readings:
                hits = [entry for name in sorted(forms(reading)) for entry in by_year.get((name, y[:4]), [])]
                if hits:
                    loose.update(entry["offset"] for entry in hits)
                    break
        keys = [(name, y) for reading, y in readings for name in forms(reading)]
        for entry in hits:
            matched[(entry["offset"], entry["text"])] = entry
        if not hits:
            (unmatched if any(key[0] in authors for key in keys) else unknown).append(label)
    return {"entries": [matched[o] for o in sorted(matched)], "loose": sorted(loose),
            "unmatched": sorted(set(unmatched)), "unknown": sorted(set(unknown))}


HEADING = "ENTRIES FROM THE REFERENCE LIST OF THE BOOK THIS CHAPTER IS PART OF"
NOT_CITATIONS = re.compile(r"^(?:In|The|This|That|These|Since|GTS|Formation|Group|River|January|February|March|April|"
                           r"May|June|July|August|September|October|November|December)\b")


def block(chapter: str, reference_list: str) -> dict:
    """The part sent after a chapter of a book that keeps one reference list
    for all its chapters: the list's entries for the works the chapter cites,
    in list order, then the citations no entry was found for.

    {"text", "entries", "loose", "unmatched"}. An entry that opens with a
    long dash is given with the authors of the entry it refers back to in
    square brackets before it, since that entry may not be among those sent.
    """
    found = match(chapter, reference_list)
    def head(authors: str) -> str:                       # "Bakker, R. T" lost its last full stop to the pattern
        return authors + "." if re.search(r"\b[A-Z]$", authors) else authors

    lines = [f"[{head(entry['head'])}] {entry['text']}" if entry.get("head") else entry["text"]
             for entry in found["entries"]]
    labels = found["unmatched"] + found["unknown"]
    # "A et B 1990" beside "A and B 1990" is one citation read two ways.
    missing = sorted({label for label in labels
                      if not NOT_CITATIONS.match(label) and "'s " not in label and "’s " not in label
                      and not (" et " in label and label.replace(" et ", " and ") in labels)})
    text = (f"==================== {HEADING} ====================\n\n"
            "Each entry is copied from the book's single reference list, which is not part of this chapter's "
            "pages. Names in square brackets before a long dash are the authors of the list's preceding entry, "
            "to which the dash refers.\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
    if missing:
        text += ("\nCitations in this chapter for which no entry was found in the book's list: "
                 + "; ".join(missing) + "\n")
    return {"text": text, "entries": len(lines), "loose": len(found["loose"]), "unmatched": missing}
