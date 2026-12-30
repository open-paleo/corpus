"""Pages printed sideways are found and turned upright before anything reads them."""
import json

import pytest

pytest.importorskip("scipy")

from PIL import Image  # noqa: E402

import intake_qc  # noqa: E402
from corpus.pdf import orientation, render  # noqa: E402
from test_qc_tools import run  # noqa: E402

ROWS = ["Length of tibia in the holotype     368 mm    312 mm", "Greatest depth of the ilium         145 mm    129 mm",
        "Distal width, left femur             72 mm     63 mm", "Metatarsal II, along the shaft      144 mm    134 mm"] * 8


def pdf(path, *, sideways=0, matrix=False, rotate=0):
    """A page of table rows in Helvetica: upright, or set to climb (90) or fall (270)."""
    body = ["BT /F1 11 Tf"]
    for n, row in enumerate(ROWS):
        if matrix:         # one character to a cell, the rows (12 pt) closer than the columns (24 pt)
            body += [f"1 0 0 1 {72 + 24 * i} {740 - 12 * n} Tm ({'01?'[(i * n + i) % 3]}) Tj" for i in range(18)]
        elif sideways == 90:
            body.append(f"0 1 -1 0 {90 + 14 * n} 120 Tm ({row}) Tj")
        elif sideways == 270:
            body.append(f"0 -1 1 0 {520 - 14 * n} 680 Tm ({row}) Tj")
        else:
            body.append(f"1 0 0 1 72 {720 - 14 * n} Tm ({row}) Tj")
    stream = "\n".join(body + ["ET"])
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Rotate {rotate} /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, starts = "%PDF-1.4\n", []
    for n, content in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{n} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{s:010d} 00000 n \n" for s in starts)
    path.write_bytes((f"{out}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
                      f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode())
    return path


def test_upright_print_is_left_alone(tmp_path):
    assert render.page_turn_file(pdf(tmp_path / "a.pdf"), 0) == 0
    assert render.page_turn_file(pdf(tmp_path / "m.pdf", matrix=True), 0) == 0


def test_the_text_layer_gives_the_direction(tmp_path):
    assert render.page_turn_file(pdf(tmp_path / "a.pdf", sideways=90), 0) == 90
    assert render.page_turn_file(pdf(tmp_path / "b.pdf", sideways=270), 0) == 270
    # upright text on a page the PDF itself turns; and sideways text that its rotation rights
    assert render.page_turn_file(pdf(tmp_path / "c.pdf", rotate=270), 0) == 90
    assert render.page_turn_file(pdf(tmp_path / "d.pdf", sideways=90, rotate=90), 0) == 0


def test_a_scan_is_judged_by_its_print(tmp_path):
    import pypdfium2 as pdfium
    page = pdfium.PdfDocument(pdf(tmp_path / "a.pdf"))[0].render(scale=2).to_pil()
    assert orientation.examine(page).turn == 0
    assert orientation.examine(page.rotate(90, expand=True)).turn == 90        # it climbs: a quarter turn clockwise
    assert orientation.examine(page.rotate(-90, expand=True)).turn == 270
    assert orientation.examine(Image.new("RGB", (800, 1000), "white")) is None


def look(stacked, pairs, *, turn=90, lean=0.0, unlike=200, slant=0.5):
    return orientation.Print(stacked, pairs, turn, lean, unlike, slant)


@pytest.mark.parametrize("first, closer, layer, decided", [
    (look(0.97, 3000), look(0.98, 3400), None, (90, False)),
    # print too small for the first look: the closer one finds its letters, side by side
    (look(0.77, 2304, turn=270), look(0.02, 17180, turn=0), None, (0, False)),
    # the closer look finds next to nothing (large letters): the first one stands
    (look(0.93, 2008), look(0.24, 66, turn=0, unlike=0, slant=0.0), None, (90, False)),
    # figures and asterisks lean the wrong way, not clearly at both looks: as books are bound, but doubtful
    (look(0.96, 1860, turn=270, lean=0.8, unlike=100, slant=-0.64),
     look(0.96, 1940, turn=270, lean=0.81, unlike=42, slant=-0.33), None, (90, True)),
    (look(0.75, 448, turn=270, lean=1.0, unlike=4, slant=-1.0), look(0.72, 472, unlike=4, slant=-1.0), None, (90, True)),
    # words that say the other way clearly, twice
    (look(0.75, 293, turn=270, lean=0.64, unlike=85, slant=-0.72),
     look(0.81, 352, turn=270, lean=0.65, unlike=126, slant=-0.78), None, (270, False)),
    # a text layer that knows leaves no doubt
    (look(0.96, 1860, slant=0.0), look(0.96, 1940, slant=0.0), 270, (270, False)),
])
def test_what_the_two_looks_decide(monkeypatch, tmp_path, first, closer, layer, decided):
    import pypdfium2 as pdfium
    page = pdfium.PdfDocument(pdf(tmp_path / "a.pdf"))[0]
    monkeypatch.setattr(orientation, "examine", lambda image, edge=orientation.LONG_EDGE:
                        first if edge == orientation.LONG_EDGE else closer)
    monkeypatch.setattr(orientation, "_layer_turn", lambda page: layer)
    monkeypatch.setattr(orientation, "_is_scan", lambda page: False)
    assert orientation.decide(page) == decided


def test_a_rendered_page_comes_out_upright(tmp_path):
    import io

    import pypdfium2 as pdfium
    path = pdf(tmp_path / "a.pdf", sideways=90)
    turned = Image.open(io.BytesIO(render.render_jpeg_file(path, 0)))
    assert turned.width > turned.height and orientation.examine(turned).turn == 0
    as_it_is = Image.open(io.BytesIO(render.render_jpeg(pdfium.PdfDocument(path), 0, turn=0)))
    assert as_it_is.width < as_it_is.height


def test_intake_qc_flags_a_table_not_read_upright(tmp_path, monkeypatch):
    for folder in ("pdfs", "markdown"):
        (tmp_path / folder).mkdir()
    pdf(tmp_path / "pdfs" / "a2001a.pdf", sideways=90)
    text = "<!-- page 1 -->\n\n" + "word " * 300 + "\n\n| a | b |\n|---|---|\n| 368 | 312 |\n"
    (tmp_path / "markdown" / "a2001a.md").write_text(text, encoding="utf-8")

    def flag(conversion):
        (tmp_path / "manifest.json").write_text(json.dumps({"a2001a": {"conversion": conversion}}))
        return run("intake_qc.py", tmp_path, "a2001a", check=False).stdout
    out = flag({"page_count": 1, "tool": "marker"})
    assert "sideways_tables" in out and "corpus repair table-pages" in out
    assert "sideways" not in flag({"page_count": 1, "tool": "claude-vision", "turned_pages": [1]})
    assert intake_qc.sideways_tables("nokey", set()) == []
