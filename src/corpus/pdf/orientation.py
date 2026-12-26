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
    better is the bottom.
"""
from __future__ import annotations

from dataclasses import dataclass

LONG_EDGE = 1600        # pixels of the longer side when a page is examined
WORD_GAP = 0.35         # largest gap between two characters of a word, in character heights
SIDEWAYS = 0.65         # share of stacked neighbours from which a page is sideways
CLEAR = 0.5             # lean from which the print alone may say "the other way"
OVER_OCR = 0.35         # lean from which the print is believed against an OCR layer's angles
ENOUGH = 60             # neighbours needed to decide


@dataclass
class Print:
    stacked: float      # share of word neighbours that stand above one another
    pairs: int          # how many were counted
    turn: int           # degrees to turn the page clockwise to read it: 0, 90 or 270
    lean: float         # how clear the direction is, 0 to 1 (0 when turn is 0)


def _glyphs(image):
    """(left, top, right, bottom) of the marks that can be characters."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    if max(image.size) > LONG_EDGE:
        image = image.copy()
        image.thumbnail((LONG_EDGE, LONG_EDGE), Image.LANCZOS)
    dark = 255 - np.asarray(image.convert("L"), dtype="float32")
    ink = dark - np.median(dark) > 60
    labels, _ = ndimage.label(ink)
    boxes = np.array([(s[1].start, s[0].start, s[1].stop, s[0].stop) for s in ndimage.find_objects(labels)],
                     dtype="float64").reshape(-1, 4)
    size = np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1])
    boxes, size = boxes[(size >= 6) & (size <= 60)], size[(size >= 6) & (size <= 60)]
    if len(boxes) < ENOUGH:
        return boxes[:0]
    middle = np.median(size)
    return boxes[(size > 0.55 * middle) & (size < 1.9 * middle)]


def examine(image) -> Print | None:
    """How the print of a page image runs, or None when there is too little."""
    import numpy as np
    from scipy.spatial import cKDTree
    boxes = _glyphs(image)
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
    feet_left, feet_right = int(((left < even) & (right > even)).sum()), int(((right < even) & (left > even)).sum())
    lean = abs(feet_left - feet_right) / max(1, feet_left + feet_right)
    # feet on the right: the text climbs the page, and a quarter turn clockwise rights it
    return Print(stacked, pairs, 90 if feet_right >= feet_left else 270, lean)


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


def page_turn(page) -> int:
    """Degrees (0, 90 or 270) to turn a pypdfium2 page clockwise so that its
    print can be read. 0 for a page with little print, or upright print beside
    a sideways caption.

    That a page is sideways is decided from its image, scanned or not. Which
    way comes from the text layer where it knows, then from the print itself
    when that is very clear, and otherwise it is a quarter turn clockwise, as
    books are bound. The angles in a scan's OCR layer can be wrong, so there a
    print that clearly disagrees is believed."""
    width, height = page.get_size()
    found = examine(page.render(scale=LONG_EDGE / max(width, height, 1.0)).to_pil())
    if found is None or not found.turn:
        return 0
    known = _layer_turn(page)
    if known is None:
        return found.turn if found.lean >= CLEAR else 90
    if known != found.turn and found.lean >= OVER_OCR and _is_scan(page):
        return found.turn
    return known
