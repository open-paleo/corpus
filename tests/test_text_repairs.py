"""The text repairs for defects a PDF's text layer or OCR carries into the
markdown: each one fixes its defect and leaves the page markers as they were."""
import json
import os
import subprocess
import sys
from pathlib import Path

from corpus.pages import join, numbers

REPO = Path(__file__).resolve().parents[1]


def run(script, root, *args):
    env = {**os.environ, "CORPUS_ROOT": str(root)}
    return subprocess.run([sys.executable, str(REPO / "scripts" / script), *args], env=env,
                          capture_output=True, text=True, check=False)


def test_ligature_codes():
    import clean_ligature_codes as tool
    text = join([(1, "A signi®cant change in the ¯ow of the river."),
                 (2, "The ®rst ®eld season; north±south; dated 150.8 ± 4.0 Ma.")])
    assert tool.classify(text)[0] == "faulty"
    new, counts, kept = tool.repair(text)
    assert "significant" in new and "flow" in new and "first field" in new
    assert "150.8 ± 4.0 Ma" in new and kept == 1             # a real plus-minus stays
    assert numbers(new) == [1, 2]


def test_ligature_codes_leave_a_macron_alone():
    import clean_ligature_codes as tool
    # one spacing macron for a long vowel is not a font fault
    assert tool.classify("The Japanese term Ky¯ory¯ugaku.")[0] == "no-signature"


def test_diacritics_fold_after_their_letter():
    import clean_diacritics as tool
    text = join([(1, "Osmo´lska and Apesteguı´a described it."), (2, "Rı´o Negro, Sa~o Paulo.")])
    new, _ = tool.fold(text)
    assert "Osmólska" in new and "Apesteguía" in new and "Río" in new and "São" in new
    assert numbers(new) == [1, 2]


def test_gesperrt_rejoins_letterspaced_labels(tmp_path):
    import clean_gesperrt as tool
    path = tmp_path / "k.md"
    path.write_text(join([(1, "H o l o t y p e : a femur."), (2, "T y p e  l o c a l i t y : Kent.")]),
                    encoding="utf-8")
    vocab = {"holotype", "type", "locality"}
    done, skipped, _ = tool.process(path, vocab, apply=True)
    new = path.read_text(encoding="utf-8")
    assert "Holotype : a femur" in new and "Type locality" in new
    assert numbers(new) == [1, 2]


def test_glued_words_split_on_attested_halves():
    import clean_glued_words as tool
    df = {"kaiparowits": 40, "formation": 900, "the": 3000, "aguja": 30}
    text = join([(1, "The KaiparowitsFormation and theAguja.")]) + "TheTheTheThe " * 3
    new, n = tool.fix(text, df, {}, force=True)
    assert "Kaiparowits Formation" in new and "the Aguja" in new
    assert numbers(new) == [1]


def test_transposed_accents_take_the_letter_that_can_carry_them():
    import clean_transposed_accents as tool
    text = join([(1, "Neuque´n, the Mus´eum, and Man˜ero.")])
    new, n = tool.fix(text, {"neuquén": 9, "muséum": 9, "mañero": 9})
    assert "Neuquén" in new and "Muséum" in new and "Mañero" in new
    assert numbers(new) == [1]


def test_coordinate_repairs_come_from_the_repairs_file(tmp_path):
    md = tmp_path / "markdown"
    md.mkdir()
    (tmp_path / "manifest.json").write_text("{}")
    (md / "a2001a.md").write_text(join([(1, "At (79(27#E), near the river.")]), encoding="utf-8")
    (md / "b2002a.md").write_text("Two sites: 12(30#N and 12(30#N.\n", encoding="utf-8")
    (tmp_path / "repairs").mkdir()
    (tmp_path / "repairs" / "coordinate_glyphs.json").write_text(json.dumps({
        "a2001a": [["(79(27#E)", "(79°27′E)"]],
        "b2002a": [["12(30#N", "12°30′N"]],                    # matches twice: skipped
    }, ensure_ascii=False), encoding="utf-8")
    result = run("clean_coordinates.py", tmp_path, "--apply")
    a = (md / "a2001a.md").read_text(encoding="utf-8")
    assert "(79°27′E)" in a and numbers(a) == [1]
    assert "matches 2 times, skipped" in result.stdout
    assert "12(30#N" in (md / "b2002a.md").read_text(encoding="utf-8")


def test_coordinate_repairs_without_a_file(tmp_path):
    (tmp_path / "markdown").mkdir()
    (tmp_path / "manifest.json").write_text("{}")
    result = run("clean_coordinates.py", tmp_path)
    assert result.returncode == 0 and "no recorded repairs" in result.stdout


class _FakeDoc:
    """rawdict() pages built from (font, text) spans, one line per list."""

    def __init__(self, *lines):
        self._lines = lines

    def __len__(self):
        return 1

    def rawdict(self, pno):
        return {"blocks": [{"lines": [
            {"spans": [{"font": f, "chars": [{"c": c} for c in t]} for f, t in line]}
            for line in self._lines]}]}


def test_symbol_letters_restore_by_context():
    from corpus.repair import symbol_letters as tool
    doc = _FakeDoc([("AdvOT1ef757c0", "the MSWD "), ("ABCDEF+AdvP4C4E74", "¼"), ("AdvOT1ef757c0", " 0.2 for the")],
                   [("AdvOT1ef757c0", "at 45"), ("AdvPi1", "8"), ("AdvOT1ef757c0", "57 north of the road")])
    md = "Text with the MSWD ¼ 0.2 for the age, and 18 samples at 458 57 north of the road.\n"
    new, res = tool.repair(doc, md, "k")
    assert new == "Text with the MSWD = 0.2 for the age, and 18 samples at 45° 57 north of the road.\n"
    assert res["applied"] == 2
    again, res = tool.repair(doc, new, "k")
    assert again == new and res["already"] == 2


def test_symbol_letters_leave_a_font_that_sets_words():
    from corpus.repair import symbol_letters as tool
    doc = _FakeDoc([("AdvPi1", "Section 8 of the text")])
    md = "Section 8 of the text\n"
    assert tool.repair(doc, md, "k")[0] == md


def test_symbol_letters_double_prime():
    from corpus.repair import symbol_letters as tool
    doc = _FakeDoc([("AdvOT1", "Site (44"), ("AdvP4C4E74", "0"), ("AdvOT1", "48,6"),
                    ("AdvP4C4E74", "00"), ("AdvOT1", " S) on the road")])
    md = "Site (440 48,600 S) on the road\n"
    assert tool.repair(doc, md, "k")[0] == "Site (44′ 48,6″ S) on the road\n"


def test_page_breaks_split_a_paragraph_at_the_printed_break():
    import repair_page_breaks as tool
    md = ("<!-- page 1 -->\n\nEarlier text on the first page that is long enough to count here.\n\n"
          "<!-- page 2 -->\n\nThe paragraph starts at the foot of page one and then it carries on over the break "
          "onto the second page where it ends.\n\nA second page paragraph that is also long enough.\n")
    pages = [tool.sq("Earlier text on the first page that is long enough to count here. "
                     "The paragraph starts at the foot of page one and then it"),
             tool.sq("carries on over the break onto the second page where it ends. "
                     "A second page paragraph that is also long enough.")]
    lines, blocks = tool.blocks(md)
    n, s, e = blocks[1]
    moves, status = tool.plan(lines, s, e, pages[0], pages[1], pages, 1)
    assert status == "ok" and moves[0][1] == 12
    new, texts = tool.apply_moves(lines, s, moves)
    out = tool.finish(new)
    assert "and then it\n\n<!-- page 2 -->\n\ncarries on over the break" in out
    assert texts == ["The paragraph starts at the foot of page one and then it"]


def test_accents_edit_only_the_occurrence_the_pdf_accents(monkeypatch):
    """One printed 'México' must not accent every 'Mexico' in the file."""
    from corpus.repair import accents as tool
    line = [(c, "Body", (0, 0, 1, 1)) for c in "Universidad de M\x01exico, 04510"]
    site = {"page": 1, "line": line, "accent_at": 16, "base_at": 17, "char": "\x01", "base": "e",
            "made": "é", "overlap": 3.0}
    monkeypatch.setattr(tool, "sites", lambda doc, key: [site])
    md = "Fossils are common in Mexico.\n\nUniversidad de Mexico, 04510\n"
    new, res = tool.repair(None, md, "k", quiet=True)
    assert new == "Fossils are common in Mexico.\n\nUniversidad de México, 04510\n"
    assert res["applied"] == 1


def test_symbols_replace_markers_hyphen_but_not_a_list_bullet(monkeypatch):
    """Marker sometimes writes a dropped glyph as '-': '77 - 2 Ma' for 77 ± 2."""
    from corpus.repair import symbols as tool
    occ = [{"page": 1, "font": "F", "family": "Universal-GreekwithMathP", "code": 6, "name": "H11001",
            "left": "Its youngest peak is 77 ", "right": " 2 Ma. Only 5% of the grains"},
           {"page": 1, "font": "F", "family": "Universal-GreekwithMathP", "code": 7, "name": "BULLET",
            "left": "collection and analysis. ", "right": " Lindsay E. Zanno conceived"}]
    monkeypatch.setitem(tool.GLYPHS, ("Universal-GreekwithMathP", "H11001"), (tool.SYM, "±"))
    monkeypatch.setitem(tool.GLYPHS, ("Universal-GreekwithMathP", "BULLET"), (tool.SYM, "•"))
    monkeypatch.setattr(tool, "occurrences", lambda doc, path: occ)

    class Doc:
        path = None
    md = "Its youngest peak is 77 - 2 Ma. Only 5% of the grains\n\n- Lindsay E. Zanno conceived the study\n"
    new, res = tool.repair(Doc(), md, "k")
    assert "77 ± 2 Ma" in new and "- Lindsay E. Zanno" in new
    assert res["applied"] == 1


def test_symbols_name_a_glyph_from_the_subset_on_its_own_page(monkeypatch):
    """A stitched volume holds several subsets of one font, each numbering its
    glyphs differently; code 2 is C14 (°) in one subset and C6 (±) in another."""
    from corpus.repair import symbols as tool
    maps = {"AAAAAA+AdvP4C4E74": {2: "C14"}, "BBBBBB+AdvP4C4E74": {2: "C6"}}
    monkeypatch.setattr(tool, "font_differences", lambda path: maps)
    monkeypatch.setattr(tool, "page_font_bases", lambda path: [
        {"AAAAAA+AdvP4C4E74"}, {"BBBBBB+AdvP4C4E74"}, set(maps)])
    span = {"font": "AdvP4C4E74", "chars": [{"c": "\x02"}]}

    class Doc:
        def __len__(self):
            return 3

        def text(self, pno):
            return ["cooling of about 4\x02C", "age of 66.0 Ma (\x02 0.1)", "ages 1\x022"][pno]

        def rawdict(self, pno):
            return {"blocks": [{"lines": [{"spans": [span]}]}]}
    names = [o["name"] for o in tool.occurrences(Doc(), "x.pdf")]
    assert names == ["C14", "C6", None]   # page 3 has both subsets: left unnamed
