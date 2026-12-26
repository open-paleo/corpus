"""Signs beside numbers that a PDF's text layer gives as control codes and the
markdown has lost: "\\x0327.6" printed −27.6 and converted to 27.6.

A code whose font names it can be restored in running text by `corpus repair
symbols`; one in a table often cannot, because the cell gives it no words to
be placed by, and a value that has lost its sign looks like a clean number. So
this counts, page by page, the numbers that have a code beside them in the PDF
and no sign beside them in the markdown. It does not say which sign it was.
"""
from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path

NUMBER = r"\d+(?:[.,]\d+)*"
CODE = r"[\x00-\x08\x0b\x0c\x0e-\x1f]"
# Not a sign: a code between a letter and a number (the hyphen of "TTU P-9216"),
# a code and a space before a year ("© 2010"), a code a space after a number
# (an accent set apart from its letter: "Osmólska et al., 1972 ´ ;").
_CHAIN = re.compile(rf"{NUMBER}(?:{CODE} ?{NUMBER})+")
_LEFT = re.compile(rf"(?<![^\W\d_]){CODE}(?! (?:1[89]|20)\d\d\b) ?(?P<num>{NUMBER})")
_RIGHT = re.compile(rf"(?P<num>{NUMBER}){CODE}(?! ?\d)")
_HYPHEN = re.compile(r"\d ?\x02|\x02 ?\d")
_MARKUP = re.compile(r"<!--.*?-->|</?[a-zA-Z][^<>\n]*>|\]\([^()\s]*\)|[*_\\\[]", re.S)
# what a lost sign could have been, whichever way a conversion writes it
_SIGN = r"[^\w\s.,;:()\]|'\"“”‘’/]"
_PAGE = re.compile(r"<!-- page (\d+) -->")


def pages_of(markdown: str) -> dict[int, str]:
    """{page: text without markup}; a cell break stays a "|"."""
    parts = _PAGE.split(markdown)
    text = lambda t: re.sub(r"[ \t]+", " ", html.unescape(_MARKUP.sub("", re.sub(r"</t[dh]>|<br ?/?>", " | ", t))))  # noqa: E731
    return {int(n): text(body) for n, body in zip(parts[1::2], parts[2::2])}


def _count(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text))


def _whole(number: str) -> str:
    return rf"(?<![\d.]){re.escape(number)}(?!\d|\.\d)"


def lost_on_page(layer: str, text: str) -> list[str]:
    """The numbers of one page that lost a sign, as often as they lost it."""
    before, after, lost = Counter(), Counter(), []
    for m in _CHAIN.finditer(layer):                    # 76.5–75, 29°06′24: joined, or with a space, when lost
        numbers = [n.strip() for n in re.split(CODE, m[0])]
        fused = lambda some: rf"(?<![\d.]){' ?'.join(map(re.escape, some))}(?!\d)"  # noqa: E731
        if len(numbers) > 2 and re.search(fused(numbers), text):
            lost.append("?".join(numbers))
        else:
            lost += [f"{a}?{b}" for a, b in zip(numbers, numbers[1:]) if re.search(fused((a, b)), text)]
    for m in _LEFT.finditer(_CHAIN.sub(" ", layer)):
        before[m["num"]] += 1
    for m in _RIGHT.finditer(layer):
        after[m["num"]] += 1
    for number, wanted in before.items():
        signed = _count(rf"{_SIGN} ?{_whole(number)}", text)
        lost += [f"?{number}"] * max(0, min(wanted, _count(_whole(number), text)) - signed)
    for number, wanted in after.items():
        signed = _count(rf"{_whole(number)} ?{_SIGN}", text)
        lost += [f"{number}?"] * max(0, min(wanted, _count(_whole(number), text)) - signed)
    return lost


def lost(pdf_path: Path, markdown: str) -> dict[int, list[str]]:
    """{page: numbers without the sign the PDF has a code for}."""
    import pypdfium2 as pdfium
    layers, reread = {}, []
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for i in range(len(doc)):
            page = doc[i]
            words = page.get_textpage()
            layer = words.get_text_bounded()
            words.close()
            page.close()
            if _HYPHEN.search(layer):                    # PDFium's mark for a line-end hyphen, or a sign?
                reread.append(i)
            elif re.search(CODE, layer):
                layers[i + 1] = layer
    finally:
        doc.close()
    if reread:                                           # slower: this reader tells the two apart
        from corpus.pdf.text import open_pdf
        slow = open_pdf(pdf_path)
        try:
            layers.update({i + 1: slow.text(i) for i in reread})
        finally:
            slow.close()
    if not layers:
        return {}
    texts = pages_of(markdown)
    found = {n: lost_on_page(layer, texts.get(n, "")) for n, layer in sorted(layers.items())}
    return {n: numbers for n, numbers in found.items() if numbers}
