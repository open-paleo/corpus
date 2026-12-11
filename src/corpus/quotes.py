"""Checking that a quotation is verbatim in a paper, and on which PDF page.

A quote and the paper are folded the same way before comparing, so that
conversion defects and markup do not fail a quotation that is really there:

- page markers and other HTML comments are removed, and HTML tags, but only
  real tags (a known element name): "<191.9 Ma ... >" is text, and a looser
  pattern would delete everything between the two signs;
- Markdown link targets, brackets, emphasis marks, backslashes, heading marks
  and table pipes are removed;
- Unicode compatibility form, accents removed, case folded;
- quotation marks, hyphens and dashes removed (a hyphen at a line end may or
  may not be real, so none of them count);
- white space removed.

fold() keeps, for every character of the folded text, the offset of the
character it came from, so a match can be placed on a page and its
surroundings read back from the file.
"""
from __future__ import annotations

import bisect
import hashlib
import re
import unicodedata
from pathlib import Path

from corpus.config import MD_DIR, SUPP_MD_DIR
from corpus.md import LINK_TAIL
from corpus.pages import MARKER

TAG_NAMES = ("a|abbr|b|blockquote|br|caption|center|code|col|colgroup|dd|del|div|dl|dt|em|font|"
             "h[1-6]|hr|i|img|ins|li|mark|math|ol|p|pre|s|small|span|strong|sub|sup|table|tbody|"
             "td|tfoot|th|thead|tr|u|ul")
REMOVED = re.compile(
    r"<!--.*?-->"                                              # comments, page markers included
    rf"|</?(?:{TAG_NAMES})(?:\s[^<>\n]*)?/?>"                  # real HTML tags
    r"|" + LINK_TAIL.pattern,                                  # the "](target)" of a link
    re.S | re.I)
DROPPED = set("[]*_`\\#|"
              "'\"‘’‚‛“”„‟«»‹›′″"
              "-‐‑‒–—―−­")


# A quote split by a page break: each piece at least MIN_SPLIT folded
# characters, with at most PAGE_FURNITURE between (a running head and page
# number, or a figure that vision OCR described in words at the top of the page).
MIN_SPLIT, PAGE_FURNITURE = 12, 2500
# One side of a split may be as short as SHORT_SPLIT ("... a thin coal (Hunt," /
# "1984).") when the other side is at least LONG_SPLIT.
SHORT_SPLIT, LONG_SPLIT = 4, 40
FOOTNOTES = 1200           # folded characters of footnotes allowed between the first piece and the page break
# A quote that stops on one of these has stopped before its sentence did.
UNFINISHED = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "at", "with", "by", "for", "from", "that",
              "which", "all", "its", "their", "is", "are", "was", "were", "as", "into", "between", "than"}


def fold(text: str) -> tuple[str, list[int]]:
    """The folded text, and for each of its characters the offset in `text`
    of the character it came from."""
    out: list[str] = []
    index: list[int] = []
    at = 0
    spans = [(m.start(), m.end()) for m in REMOVED.finditer(text)]
    spans.append((len(text), len(text)))
    for start, end in spans:
        for i in range(at, start):
            ch = text[i]
            if ch.isspace() or ch in DROPPED:
                continue
            if ch.isascii():
                out.append(ch.lower())
                index.append(i)
                continue
            for part in unicodedata.normalize("NFKD", ch):
                if unicodedata.combining(part) or part.isspace() or part in DROPPED:
                    continue
                for low in part.casefold():
                    out.append(low)
                    index.append(i)
        at = max(at, end)
    return "".join(out), index


def folded(text: str) -> str:
    return fold(text)[0]


def folded_hash(text: str) -> str:
    """SHA-256 of the folded text: unchanged by a repair that touches only
    markup, dashes, spacing or accents."""
    return hashlib.sha256(folded(text).encode("utf-8")).hexdigest()


class Part:
    """One file of a paper, folded once, for any number of quote lookups."""

    def __init__(self, label: str, path: Path, text: str | None = None):
        self.label = label
        self.path = Path(path)
        self.text = self.path.read_text(encoding="utf-8", errors="replace") if text is None else text
        self.folded, self.index = fold(self.text)
        self._marker_at = [m.start() for m in MARKER.finditer(self.text)]
        self._marker_page = [int(m.group(1)) for m in MARKER.finditer(self.text)]

    def page_at(self, offset: int) -> int | None:
        """The PDF page whose marker precedes `offset`; None without markers."""
        i = bisect.bisect_right(self._marker_at, offset) - 1
        return self._marker_page[i] if i >= 0 else None

    def find(self, quote: str) -> tuple[int, int] | None:
        """(start, end) offsets in the file of the quote's first occurrence.

        A sentence that runs over a page break has the page's running head
        and number in the middle of it; such a quote is found when it starts
        before a page marker and goes on within PAGE_FURNITURE folded
        characters after it."""
        needle = folded(quote)
        if not needle:
            return None
        at = self.folded.find(needle)
        if at >= 0:
            return self.index[at], self.index[at + len(needle) - 1] + 1
        for marker in self._marker_at:
            m = bisect.bisect_left(self.index, marker)
            # The first piece ends at the page's foot, or FOOTNOTES before it
            # when footnotes are printed under the broken sentence.
            window_at = max(0, m - len(needle) - FOOTNOTES)
            window = self.folded[window_at:m]
            for k in range(min(len(window), len(needle) - SHORT_SPLIT), SHORT_SPLIT - 1, -1):
                if min(k, len(needle) - k) < MIN_SPLIT and max(k, len(needle) - k) < LONG_SPLIT:
                    continue
                head = window.rfind(needle[:k])
                if head < 0:
                    continue
                gap = len(window) - head - k
                if gap and (k < MIN_SPLIT or len(needle) - k < MIN_SPLIT):
                    continue                 # a short piece is accepted only right at the break
                rest = self.folded.find(needle[k:], m, m + len(needle) - k + PAGE_FURNITURE)
                if rest >= 0:
                    return self.index[window_at + head], self.index[rest + len(needle) - k - 1] + 1
        return None

    def count(self, quote: str) -> int:
        needle = folded(quote)
        return (self.folded.count(needle) or int(self.find(quote) is not None)) if needle else 0

    def paragraphs(self) -> list[tuple[int, int]]:
        """(start, end) of each block of text between blank lines."""
        return [(m.start(), m.start() + len(m.group(0).rstrip()))
                for m in re.finditer(r"[^\n](?:[^\n]|\n(?!\s*\n))*", self.text)
                if not MARKER.fullmatch(m.group(0).strip()) and m.group(0).strip() != "---"]


def whole_item(text: str, span: tuple[int, int]) -> bool:
    """Whether the span is a whole list item or a whole table cell: a label,
    not a sentence ("- DM107:DM109, fill #CCFFCC: Kirtland Taxon A", a chart
    block of a converted sheet, was flagged for ending on "A")."""
    line_at = text.rfind("\n", 0, span[0]) + 1
    line_end = text.find("\n", span[1])
    line = text[line_at:line_end if line_end >= 0 else len(text)]
    before, after = text[line_at:span[0]], text[span[1]:line_at + len(line)]
    edge = " \t*_`"
    if line.lstrip().startswith("|"):
        return not before.rsplit("|", 1)[-1].strip(edge) and not after.split("|", 1)[0].strip(edge)
    return bool(re.match(r"\s*(?:[-*•]|\d{1,3}[.)])\s", line)) and not after.strip(edge) \
        and not re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)])\s+", "", before).strip(edge)


def ends_mid_sentence(part: Part, span: tuple[int, int]) -> bool:
    """Whether a matched quote stops before its sentence does: it does not
    end in closing punctuation, and the text that follows it in the same
    paragraph and table cell goes on in lower case (or with a comma); or it
    ends on a comma, an opening bracket, or inside brackets it opened
    ("... a thin coal (Hunt,"), whatever follows."""
    matched = part.text[span[0]:span[1]].rstrip(" \t\n*_`\"'’”»|")
    last = matched.rstrip(")]")
    if not last or last[-1] in ".!?:;…":
        return False
    if matched.endswith((",", "(", "[")) or matched.rfind("(") > matched.rfind(")"):
        return True
    if whole_item(part.text, span):
        return False
    words = re.findall(r"[A-Za-z]+", matched[-20:])
    if words and words[-1].lower() in UNFINISHED and matched[-1].isalpha():
        return True
    after = REMOVED.sub("", part.text[span[1]:span[1] + 400])
    gap = re.match(r"[\s*_`\\]*", after).group(0)
    rest = after[len(gap):]
    if "\n\n" in gap or not rest or rest[0] == "|":
        return False
    return rest[0] == "," or rest[0].islower()


def paper_paths(key: str) -> list[tuple[str, Path]]:
    """The markdown files that make up a paper, labelled.

    A translated paper is [("translation", K.md), ("original", K.original.md)];
    any other is [("text", K.md)]. A supplement is addressed as
    {parent}-{name} and lives in markdown/supplementary/.
    """
    main = MD_DIR / f"{key}.md"
    if main.is_file():
        original = MD_DIR / f"{key}.original.md"
        if original.is_file():
            return [("translation", main), ("original", original)]
        return [("text", main)]
    supplement = SUPP_MD_DIR / f"{key}.md"
    if supplement.is_file():
        return [("supplement", supplement)]
    return []


def paper_parts(key: str) -> list[Part]:
    return [Part(label, path) for label, path in paper_paths(key)]


def check(parts: list[Part], quote: str) -> dict:
    """Whether the quote is verbatim (after folding) in any part, and where.

    When a translated paper holds the quote in both halves, the original wins.
    """
    for part in sorted(parts, key=lambda p: p.label != "original"):
        span = part.find(quote)
        if span:
            last = part.page_at(span[1] - 1)
            out = {"found": True, "in": part.label, "page": part.page_at(span[0]),
                   "occurrences": part.count(quote), "span": span}
            if last != out["page"]:
                out["to_page"] = last
            if ends_mid_sentence(part, span):
                out["ends_mid_sentence"] = True
            return out
    cells = table_cells(parts, quote)
    if cells:
        return cells
    return {"found": False, "in": None, "page": None, "occurrences": 0, "span": None}


def table_cells(parts: list[Part], quote: str) -> dict | None:
    """A quote given as cells joined by " | " (a reader copying one column
    down a table, or a row without some of its cells): found when every
    cell is verbatim, in order, within one page of one part. The result says
    so ("cells"), since the quote as a whole is not one run of the text."""
    cells = [c.strip() for c in quote.split("|") if len(folded(c)) >= 3]
    if len(cells) < 2 or "|" not in quote:
        return None
    for part in sorted(parts, key=lambda p: p.label != "original"):
        first = part.find(cells[0])
        if not first:
            continue
        page, at, last = part.page_at(first[0]), bisect.bisect_left(part.index, first[1] - 1), first
        for cell in cells[1:]:
            needle = folded(cell)
            hit = part.folded.find(needle, at)
            if hit < 0:
                break
            last = (part.index[hit], part.index[hit + len(needle) - 1] + 1)
            if part.page_at(last[0]) != page:
                break
            at = hit + len(needle)
        else:
            return {"found": True, "in": part.label, "page": page, "occurrences": 1,
                    "span": (first[0], last[1]), "cells": len(cells)}
    return None


def context(part: Part, span: tuple[int, int], around: int = 1) -> dict:
    """The paragraph(s) a match lies in, with `around` paragraphs each side."""
    paragraphs = part.paragraphs()
    hit = [i for i, (a, b) in enumerate(paragraphs) if a < span[1] and b > span[0]]
    if not hit:
        return {"before": [], "paragraph": part.text[span[0]:span[1]], "after": []}
    first, last = hit[0], hit[-1]
    cut = lambda rows: [part.text[a:b] for a, b in rows]                     # noqa: E731
    return {"before": cut(paragraphs[max(0, first - around):first]),
            "paragraph": "\n\n".join(cut(paragraphs[first:last + 1])),
            "after": cut(paragraphs[last + 1:last + 1 + around])}
