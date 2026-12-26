"""Signs a text layer gives as control codes and a conversion dropped."""
import json

from corpus.lost_symbols import lost_on_page, pages_of

from test_qc_tools import run


def page(text):
    return pages_of("<!-- page 1 -->\n" + text)[1]


def test_a_lost_sign_is_counted_as_often_as_it_is_lost():
    layer = "values from \x0328.5% to \x0327% and \x0327% again"
    assert sorted(lost_on_page(layer, page("values from 28.5% to 27% and 27% again"))) == ["?27", "?27", "?28.5"]
    assert lost_on_page(layer, page("values from −28.5‰ to −27‰ and –27‰ again")) == []
    assert lost_on_page(layer, page("values from −28.5‰ to −27‰ and 27‰ again")) == ["?27"]


def test_table_cells():
    layer = "NAS-04 1.00 \x0325.0 0.01\nNAS-05 1.25 \x0325.2 0.01"
    assert lost_on_page(layer, page("| NAS-04 | 1.00 | 25.0 | 0.01 |\n| NAS-05 | 1.25 | −25.2 | 0.01 |")) == ["?25.0"]
    assert lost_on_page(layer, page("<table><tr><td>1.00</td><td>−25.0</td></tr><tr><td>1.25</td><td>&minus;25.2</td></tr></table>")) == []


def test_signs_between_and_after_numbers():
    layer = "South Africa (29\x0106\x0224\x03 S), at 134.0\x01E, 76.5\x0475 Ma, 10 \x06 2 cm"
    assert sorted(lost_on_page(layer, page("South Africa (290624 S), at 134.0E, 76.575 Ma, 10 2 cm"))) == [
        "134.0?", "29?06?24", "76.5?75", "?2"]
    assert lost_on_page(layer, page("South Africa (29°0624″ S), at 134.0°E, 76.5–75 Ma, 10 ± 2 cm")) == ["06?24"]
    assert lost_on_page(layer, page("South Africa (29°06′24″ S), at 134.0°E, 76.5–75 Ma, 10 ± 2 cm")) == []


def test_codes_that_are_not_a_number_s_sign():
    layer = "Osm\x01olska et al., 1972 \x01 ; \x01 2010 Elsevier; TTU P\x029216; the \x05nal page"
    assert lost_on_page(layer, page("Osmolska et al., 1972; 2010 Elsevier; TTU P9216; TTU P 9216; the final page")) == []


def test_intake_qc_flags_the_paper(tmp_path):
    for folder in ("pdfs", "markdown"):
        (tmp_path / folder).mkdir()
    rows = "".join(f"BT /F1 11 Tf 72 {700 - 14 * n} Td (Sample NAS of the section, value \\003{25 + n}.5 per mil) Tj ET\n"
                   for n in range(20))
    font = ("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Type /Encoding "
            "/Differences [3 /C0] >> /ToUnicode 6 0 R >>")
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def 1 begincodespacerange <00> <FF> "
            "endcodespacerange 1 beginbfchar <03> <0003> endbfchar 1 beginbfrange <20> <7E> <0020> endbfrange endcmap end end")
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(rows)} >>\nstream\n{rows}\nendstream", font,
               f"<< /Length {len(cmap)} >>\nstream\n{cmap}\nendstream"]
    out, starts = "%PDF-1.4\n", []
    for n, content in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{n} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{s:010d} 00000 n \n" for s in starts)
    (tmp_path / "pdfs" / "a2001a.pdf").write_bytes(
        f"{out}xref\n0 7\n0000000000 65535 f \n{table}trailer << /Size 7 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF".encode())
    (tmp_path / "manifest.json").write_text(json.dumps({"a2001a": {"conversion": {"page_count": 1, "tool": "marker"}}}))

    def flag(sign):
        body = "".join(f"Sample NAS of the section, value {sign}{25 + n}.5 per mil. " for n in range(20))
        (tmp_path / "markdown" / "a2001a.md").write_text("<!-- page 1 -->\n\n" + body, encoding="utf-8")
        return run("intake_qc.py", tmp_path, "a2001a", check=False).stdout
    out = flag("")
    assert "lost_symbols" in out and "20 number(s) lost a sign" in out and "corpus repair symbols" in out
    assert "lost" not in flag("−")
