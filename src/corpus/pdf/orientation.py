"""Which way the print on a page runs: a table is often set sideways on an upright page.

A vision model reads such a page fluently and slips rows of numbers, and a
model that checks the result against the same sideways image agrees with it.
So the page is turned upright first, and that needs no model to decide:

  - In a word each character stands beside the next. When most close
    neighbours stand above one another instead, the print runs sideways.
    Only neighbours near enough to share a word count: the rows of a character
    matrix can be closer together than its columns.
  - Which way to turn it: characters stand on a common baseline while their
    tops vary ("Tibia", "greatest"), so the side on which neighbours line up
    better is the bottom. A table of nothing but figures and asterisks can say
    the opposite, so without a text layer the page is turned clockwise, as
    books are bound, unless a clear lean says otherwise twice.

Print too small for the first look leaves only marks and rules, which can pass
for sideways print; a closer look then finds the letters, side by side.
"""
from __future__ import annotations

from dataclasses import dataclass

LONG_EDGE = 1600        # pixels of the longer side when a page is examined
CLOSER = 3000           # and when it is looked at again, once it seems sideways
WORD_GAP = 0.35         # largest gap between two characters of a word, in character heights
SIDEWAYS = 0.65         # share of stacked neighbours from which a page is sideways
CLEAR = 0.7             # lean, at both looks, from which the print alone may say "the other way"
SURE = 0.1              # lean towards the turn made, below which the turn is doubtful
UNLIKE = (0.6, 0.88)    # sizes of two neighbours, smaller to larger, that show a baseline ("an", "Ti")
OVER_OCR = 0.35         # lean from which the print is believed against an OCR layer's angles
ENOUGH = 60             # neighbours needed to decide


@dataclass
class Print:
    stacked: float      # share of word neighbours that stand above one another
    pairs: int          # how many were counted
    turn: int           # degrees to turn the page clockwise to read it: 0, 90 or 270
    lean: float         # how clear the direction is, 0 to 1 (0 when turn is 0)
    unlike: int = 0     # neighbours of clearly unlike height that line up on one side only
    slant: float = 0.0  # their lean: 1 all for a turn clockwise, -1 all for the other way


def _glyphs(image, edge: int = LONG_EDGE):
    """(left, top, right, bottom) of the marks that can be characters."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    if max(image.size) > edge:
        image = image.copy()
        image.thumbnail((edge, edge), Image.LANCZOS)
    dark = 255 - np.asarray(image.convert("L"), dtype="float32")
    ink = dark - np.median(dark) > 60
    labels, _ = ndimage.label(ink)
    boxes = np.array([(s[1].start, s[0].start, s[1].stop, s[0].stop) for s in ndimage.find_objects(labels)],
                     dtype="float64").reshape(-1, 4)
    size = np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1])
    most = 60 * edge / LONG_EDGE
    boxes, size = boxes[(size >= 6) & (size <= most)], size[(size >= 6) & (size <= most)]
    if len(boxes) < ENOUGH:
        return boxes[:0]
    middle = np.median(size)
    return boxes[(size > 0.55 * middle) & (size < 1.9 * middle)]


def examine(image, edge: int = LONG_EDGE) -> Print | None:
    """How the print of a page image runs, or None when there is too little."""
    import numpy as np
    from scipy.spatial import cKDTree
    boxes = _glyphs(image, edge)
    if len(boxes) < ENOUGH:
        return None
    centre = np.column_stack([(boxes[:, 0] + boxes[:, 2]) / 2, (boxes[:, 1] + boxes[:, 3]) / 2])
    height = np.median(np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]))
    near = cKDTree(centre).query(centre, k=min(5, len(centre)))[1][:, 1:]
    first = np.repeat(np.arange(len(boxes)), near.shape[1])
    second = near.ravel()
    a, b = boxes[first], boxes[second]
    gap_x = np.maximum(a[:, 0], b[:, 0]) - np.minimum(a[:, 2], b[:, 2])     # negative: they overlap
    gap_y = np.maximum(a[:, 1], b[:, 1]) - np.minimum(a[:, 3], b[:, 3])
    beside = (gap_y < -0.4 * height) & (gap_x > -0.2 * height) & (gap_x < WORD_GAP * height)
    above = (gap_x < -0.4 * height) & (gap_y > -0.2 * height) & (gap_y < WORD_GAP * height)
    pairs = int(beside.sum() + above.sum())
    if pairs < ENOUGH:
        return None
    stacked = float(above.sum() / pairs)
    if stacked < SIDEWAYS:
        return Print(stacked, pairs, 0, 0.0)
    # the word neighbours' left and right edges: the ones that line up are the feet
    left = np.abs(a[above, 0] - b[above, 0])
    right = np.abs(a[above, 2] - b[above, 2])
    even = 0.08 * height
    on_left, on_right = (left < even) & (right > even), (right < even) & (left > even)
    feet_left, feet_right = int(on_left.sum()), int(on_right.sum())
    lean = abs(feet_left - feet_right) / max(1, feet_left + feet_right)
    wide_a, wide_b = (a[above, 2] - a[above, 0]), (b[above, 2] - b[above, 0])
    ratio = np.minimum(wide_a, wide_b) / np.maximum(wide_a, wide_b)
    unlike = (ratio > UNLIKE[0]) & (ratio < UNLIKE[1])
    for_left, for_right = int((on_left & unlike).sum()), int((on_right & unlike).sum())
    slant = (for_right - for_left) / max(1, for_left + for_right)
    # feet on the right: the text climbs the page, and a quarter turn clockwise rights it
    return Print(stacked, pairs, 90 if feet_right >= feet_left else 270, lean, for_left + for_right, slant)


def _layer_turn(page) -> int | None:
    """The turn the text layer gives, from the angle it records for each
    character and the page's own rotation; None when it has no angled text
    (no layer, or an OCR layer that calls sideways print upright)."""
    import math
    from collections import Counter

    import pypdfium2 as pdfium
    text, votes = page.get_textpage(), Counter()
    for i in range(text.count_chars()):
        code = pdfium.raw.FPDFText_GetUnicode(text, i)
        if 32 < code < 0xFFFD and chr(code).isalnum():
            angle = pdfium.raw.FPDFText_GetCharAngle(text, i)
            if angle >= 0:
                votes[(round(math.degrees(angle) / 90) * 90 + page.get_rotation()) % 360] += 1
    text.close()
    climbing, falling = votes[270], votes[90]
    if climbing + falling < ENOUGH:
        return None
    return 90 if climbing >= falling else 270


def _is_scan(page) -> bool:
    """Does one image cover most of the page? Its text layer is then OCR."""
    import pypdfium2 as pdfium
    width, height = page.get_size()
    if page.get_rotation() in (90, 270):
        width, height = height, width
    for image in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=2):
        left, bottom, right, top = image.get_pos()
        if (right - left) * (top - bottom) > 0.7 * width * height:
            return True
    return False


def _other_way(look: Print | None) -> bool:
    return look is not None and look.unlike >= ENOUGH and look.slant <= -CLEAR


def decide(page) -> tuple[int, bool]:
    """(degrees to turn a pypdfium2 page clockwise so that its print can be
    read: 0, 90 or 270; whether that turn is doubtful and the page wants
    looking at).

    0 for a page with little print, or upright print beside a sideways caption.
    That a page is sideways is decided from its image, scanned or not, and
    again from a closer look: where that finds twice as many letters and they
    stand side by side, the print was only too small. Which way comes from the
    text layer where it knows, and otherwise it is a quarter turn clockwise, as
    books are bound, unless the print is very clear at both looks. The angles
    in a scan's OCR layer can be wrong, so there a print that clearly disagrees
    is believed. The turn is doubtful when nothing but the binding speaks for it."""
    longer = max(*page.get_size(), 1.0)
    found = examine(page.render(scale=LONG_EDGE / longer).to_pil())
    if found is None or not found.turn:
        return 0, False
    closer = examine(page.render(scale=CLOSER / longer).to_pil(), CLOSER)
    if closer is not None and closer.stacked < 0.5 and closer.pairs >= 2 * found.pairs:
        return 0, False
    known = _layer_turn(page)
    if known is None:
        if _other_way(found) and _other_way(closer):
            return 270, False
        look = closer if closer is not None and closer.unlike else found
        return 90, look.slant < SURE
    if known != found.turn and found.lean >= OVER_OCR and _is_scan(page):
        return found.turn, False
    return known, False


def page_turn(page) -> int:
    """Degrees (0, 90 or 270) to turn a page clockwise: decide() without its doubt."""
    return decide(page)[0]
