"""Whole-paper reading: the quote check, the passage index, combining reads
and the stored extractions. No test makes a model call: reader.read is
replaced by a function that returns a prepared answer."""
import json

import pytest

from corpus import quotes


def part(text):
    return quotes.Part("text", "x.md", text=text)


def test_fold_keeps_text_after_a_less_than_sign():
    p = part("<!-- page 3 -->\n\nThe zircon gives **<191.9 Ma** for the [unit](#page-2-0), and > 5 more.\n")
    found = quotes.check([p], "gives <191.9 Ma for the unit, and > 5 more")
    assert found["found"] and found["page"] == 3


def test_fold_ignores_markup_accents_case_hyphens_and_spacing():
    p = part("<!-- page 1 -->\n\n| the *Cañadón* <sup>1</sup>Asfalto For- mation is “Toarcian–Aalenian” |\n")
    assert quotes.check([p], 'The Canadon 1Asfalto Formation is "Toarcian-Aalenian"')["found"]
    assert not quotes.check([p], "The Canadon Asfalto Formation is Bajocian")["found"]


def test_fold_removes_only_real_tags():
    assert quotes.folded("a <span id='x'>b</span> c") == "abc"
    assert quotes.folded("ages <5 Ma and >2 Ma") == "ages<5maand>2ma"


def test_quote_across_a_page_break_is_found_on_its_first_page():
    p = part("<!-- page 18 -->\n\nThis would be a reasonable age if the sequence only represented\n\n---\n\n"
             "<!-- page 19 -->\n\n# FRUITLAND/KIRTLAND\n\nthe Fruitland and the Kirtland had been removed.\n")
    found = quotes.check([p], "This would be a reasonable age if the sequence only represented the Fruitland "
                              "and the Kirtland had been removed.")
    assert found["found"] and found["page"] == 18 and found["to_page"] == 19


def test_original_wins_for_a_translated_paper():
    parts = [quotes.Part("translation", "k.md", text="<!-- page 2 -->\n\nThe age is Aptian (edad aptiana).\n"),
             quotes.Part("original", "k.original.md", text="<!-- page 2 -->\n\nLa edad aptiana es segura.\n")]
    assert quotes.check(parts, "edad aptiana")["in"] == "original"
    assert quotes.check(parts, "The age is Aptian")["in"] == "translation"


def test_context_gives_the_paragraphs_around_a_quote():
    p = part("<!-- page 1 -->\n\nFirst paragraph.\n\nThe unit is Campanian in age.\n\nThird paragraph.\n")
    span = p.find("unit is Campanian")
    around = quotes.context(p, span)
    assert around == {"before": ["First paragraph."], "paragraph": "The unit is Campanian in age.",
                      "after": ["Third paragraph."]}


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A corpus of two papers, with corpus.config's paths pointed at it."""
    from corpus import config, extract, passages
    md = tmp_path / "markdown"
    md.mkdir()
    (md / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirt- land Formation is late Campanian in age (Jones, 1990).\n\n"
        "<!-- page 2 -->\n\nThe Aptian- Albian Prince Creek beds. Specimen A1 is Campanian, from locality 1.\n\n"
        "Specimen A2 is Campanian, from locality 2.\n", encoding="utf-8")
    (md / "li2010a.md").write_text("<!-- page 1 -->\n\nThe Kirtland Shale is Cretaceous.\n", encoding="utf-8")
    (md / "li2010a.original.md").write_text("<!-- page 1 -->\n\nKirtland 页岩属于白垩纪。\n", encoding="utf-8")
    for module, names in ((config, ("ROOT", "MD_DIR", "SUPP_MD_DIR", "INDEX_DIR")),
                          (quotes, ("MD_DIR", "SUPP_MD_DIR")), (passages, ("MD_DIR", "SUPP_MD_DIR", "INDEX_DIR")),
                          (extract, ("ROOT",))):
        for name in names:
            value = {"ROOT": tmp_path, "MD_DIR": md, "SUPP_MD_DIR": md / "supplementary",
                     "INDEX_DIR": tmp_path / "index"}[name]
            monkeypatch.setattr(module, name, value)
    monkeypatch.setattr(passages, "DB", tmp_path / "index" / "passages.db")
    monkeypatch.setattr(extract, "DIR", tmp_path / "extractions")
    monkeypatch.setattr(extract, "MANIFEST", tmp_path / "manifest.json")
    return tmp_path


def test_passage_index_matches_names_across_line_end_hyphens(root):
    from corpus import passages
    con = passages.connect()
    assert passages.refresh(con)["indexed"] == 3
    hits = passages.search(con, ["Kirtland Formation", "Aptian Albian", "Kirtland"])
    by_key = {}
    for entry in hits.values():
        for page, _, _, names in entry["passages"].values():
            by_key.setdefault((entry["key"], entry["label"]), []).append((page, sorted(names)))
    assert by_key[("smith2001a", "text")] == [(1, ["Kirtland", "Kirtland Formation"]), (2, ["Aptian Albian"])]
    assert ("li2010a", "original") in by_key
    assert passages.refresh(con) == {"indexed": 0, "removed": 0, "unchanged": 3}
    text = ("<!-- page 1 -->\n\nThe Kirtland Shale is Campanian (Smith, 1990).\n\n## **References**\n\n"
            "- Jones, A. B. 1985. The Kirtland Shale. J. Geol. 1: 1-2.\n- Smith, C. 1990. Ages. J. Geol. 2: 3-4.\n\n"
            "**Fig. 2.** Map of the Kirtland Shale.\n")
    spans = [(start, end) for _, start, end, _, _ in passages.rows_of(text)]
    marked = passages.ReferenceFinder(text)
    assert [marked(a, b) for a, b in spans] == [False, False, True, True, False]
    assert text[spans[2][0]:spans[2][1]].startswith("- Jones") and text[spans[3][0]:spans[3][1]].startswith("- Smith")
    (root / "markdown" / "li2010a.md").unlink()
    (root / "markdown" / "li2010a.original.md").unlink()
    assert passages.refresh(con)["removed"] == 2
    assert all(e["key"] == "smith2001a" for e in passages.search(con, ["Kirtland"]).values())


QUESTION = {
    "name": "ages", "version": 1, "system": "Report what is printed.",
    "prompt": "Unit: {{subject.name}} ({{subject.variants}})\n{{context}}Marker {{page_marker}}\n=====\n{{paper}}",
    "context_intro": "Also report:", "schema": {"type": "object"},
    "quote_fields": ["statements[].quote", "definitions[].quote"], "page_field": "pdf_page",
    "image_field": "read_from_image", "union_fields": ["citations"], "figure_field": "figures",
}
SUBJECT = {"slug": "kirtland", "name": "Kirtland", "variants": []}


def statement(quote, page=1, **more):
    return {"quote": quote, "pdf_page": page, "citations": [], "read_from_image": False, **more}


ANSWERS = [
    {"mentioned": True, "figures": ["Fig. 2"], "definitions": [], "statements": [
        statement("The Kirtland Formation is late Campanian in age (Jones, 1990).", citations=["Jones, 1990"]),
        statement("Specimen A1 is Campanian, from locality 1.", 2),
        statement("Specimen A2 is Campanian, from locality 2.", 2),
        statement("FIGURE: the chart shows the Kirtland in the Campanian", 2, read_from_image=True)]},
    {"mentioned": True, "figures": ["Fig. 2", "Table 1"], "definitions": [], "statements": [
        statement("The Kirtland Formation is late Campanian in age", citations=["Jones 1990"]),
        statement("Specimen A1 is Campanian, from locality 1.", 2),
        statement("Specimen A2 is Campanian, from locality 2.", 2),
        statement("The Kirtland is Maastrichtian.", 2)]},
]


@pytest.fixture
def reads(root, monkeypatch):
    """Replace the model call: each call returns the next prepared answer."""
    from corpus import reader
    calls = []

    def fake(system, prompt, schema, **options):
        calls.append(prompt)
        return {"answer": ANSWERS[(len(calls) - 1) % 2], "model": "test-model", "seconds": 1, "tools": ["StructuredOutput"]}

    monkeypatch.setattr(reader, "read", fake)
    return calls


def test_prompt_tokens_are_filled_and_unknown_ones_refused(root, tmp_path):
    from corpus import extract
    text = extract.render(QUESTION, SUBJECT, ["the lower beds"])
    assert text == "Unit: Kirtland (none recorded)\nAlso report:\n- the lower beds\nMarker <!-- page N -->\n=====\n{{paper}}"
    with pytest.raises(extract.Problem):
        extract.render(QUESTION, {"slug": "kirtland"}, [])
    bad = tmp_path / "q.json"
    bad.write_text(json.dumps({**QUESTION, "prompt": "{{unit}} {{paper}}"}), encoding="utf-8")
    with pytest.raises(extract.Problem):
        extract.load_question(bad)


def test_run_combines_reads_checks_quotes_and_is_not_repeated(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert out["ran"] == 3                      # two reads shared 3 of 5 statements, so a third was made
    result = json.loads((extract.DIR / "smith2001a" / out["id"] / "result.json").read_text())
    rows = {s["quote"]: s for s in result["statements"]}
    assert len(rows) == 5
    first = rows["The Kirtland Formation is late Campanian in age (Jones, 1990)."]
    assert first["reads"] == [1, 2, 3] and first["citations"] == ["Jones, 1990", "Jones 1990"]
    assert first["quote_check"]["found"] and first["page"] == 1
    assert rows["Specimen A1 is Campanian, from locality 1."]["reads"] == [1, 2, 3]
    assert rows["Specimen A2 is Campanian, from locality 2."]["n"] != rows["Specimen A1 is Campanian, from locality 1."]["n"]
    assert rows["The Kirtland is Maastrichtian."]["quote_check"]["found"] is False
    image = rows["FIGURE: the chart shows the Kirtland in the Campanian"]
    assert image["from_image"] and image["quote_check"]["note"] == "from image"
    assert result["fields"]["figures"] == ["Fig. 2", "Table 1"]
    assert "{{paper}}" in json.loads((extract.DIR / "smith2001a" / out["id"] / "request.json").read_text())["prompt"]
    assert "late Campanian" in reads[0]

    again = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert again["id"] == out["id"] and again["ran"] == 0 and len(reads) == 3
    other = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    assert other["id"] == out["id"] + "b" and "- the lower beds" in reads[-1]


def test_translated_paper_is_sent_as_translation_then_original(root, reads):
    from corpus import extract, reader
    extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)
    assert "Cretaceous." in reads[0] and reader.ORIGINAL_SEPARATOR.strip() in reads[0]
    assert reads[0].index("Cretaceous.") < reads[0].index("白垩纪")


def test_stale_only_when_the_folded_text_changes(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.DIR / "smith2001a" / out["id"]
    path = root / "markdown" / "smith2001a.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Aptian- Albian", "*Aptian–Albian*"), encoding="utf-8")
    state = extract.status(folder)
    assert state["status"] == "current" and "note" in state
    path.write_text(path.read_text(encoding="utf-8").replace("late Campanian", "late Carnpanian"), encoding="utf-8")
    shown = extract.describe(folder)
    assert shown["status"] == "stale" and shown["quotes"] == 3 and shown["still_verbatim"] == 2
    assert json.loads((folder / "result.json").read_text())["status"] == "stale"
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)["id"] == out["id"] + "b"


def test_newer_question_or_changed_subject_makes_an_extraction_stale(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.DIR / "smith2001a" / out["id"]
    assert extract.status(folder, subject={**SUBJECT, "variants": ["Kirtland Shale"]})["status"] == "stale"
    extract.run("li2010a", {**QUESTION, "version": 2}, SUBJECT, [], reads=1)
    assert "version 2" in extract.status(folder)["reason"]


def test_evicted_and_struck_do_not_come_back(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    wrong = next(s for s in extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)["statements"]
                 if s["quote"].startswith("Specimen A2"))
    extract.strike("smith2001a", out["id"], wrong["n"], "a specimen list line, not an age for the unit")
    extract.evict("smith2001a", out["id"], "test")
    shown = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)
    assert shown["status"] == "evicted" and "statements" not in shown

    new = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    assert new["id"] != out["id"] and new["struck"] == 1
    rows = extract.describe(extract.folder_of("smith2001a", new["id"]), statements=True)["statements"]
    struck = [s for s in rows if s["status"] == "struck"]
    assert [s["quote"] for s in struck] == ["Specimen A2 is Campanian, from locality 2."]
    assert struck[0]["reason"].startswith("a specimen list line")
    assert "evicted" in (extract.DIR / "smith2001a" / "index.md").read_text()


def test_failed_read_leaves_an_extraction_that_the_same_request_finishes(root, monkeypatch):
    from corpus import extract, reader
    calls = []

    def flaky(system, prompt, schema, **options):
        calls.append(1)
        if len(calls) == 2:
            raise reader.ReadFailed("the call failed: test", {"tools": ["StructuredOutput"]})
        return {"answer": ANSWERS[0], "model": "test-model"}

    monkeypatch.setattr(reader, "read", flaky)
    monkeypatch.setattr(extract, "ThreadPoolExecutor", SerialPool)
    with pytest.raises(reader.ReadFailed):
        extract.run("smith2001a", QUESTION, SUBJECT, [])
    folder = extract.extraction_folders("smith2001a")[0]
    assert extract.status(folder)["status"] == "incomplete" and (folder / "runs" / "2.failed.json").exists()
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert out["id"] == folder.name and out["ran"] == 1 and len(calls) == 3
    assert not (folder / "runs" / "2.failed.json").exists()


class SerialPool:
    """ThreadPoolExecutor's interface, one call at a time, so order is fixed."""

    def __init__(self, max_workers=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def map(self, function, items):
        results, error = [], None
        for item in items:
            try:
                results.append(function(item))
            except Exception as caught:      # every read is attempted, as in a real pool
                error = error or caught
        if error:
            raise error
        return results


def test_reader_refuses_an_api_key_other_tools_and_hook_output():
    from corpus import reader
    good = {"api_key_source": "none", "tools": ["StructuredOutput"], "mcp_servers": [], "hooks": [],
            "answer": {}, "is_error": False, "permission_denials": []}
    assert reader.verdict(dict(good)) is None
    assert "API" in reader.verdict({**good, "api_key_source": "ANTHROPIC_" + "API_KEY"})
    assert "tools other" in reader.verdict({**good, "tools": ["StructuredOutput", "Read"]})
    assert "hook" in reader.verdict({**good, "hooks": [{"name": "SessionStart", "printed": 12}]})
    assert "denied" in reader.verdict({**good, "permission_denials": [{"tool_name": "Bash"}]})
    limited = {**good, "answer": None, "is_error": True, "api_error_status": 429, "rate_limit": {"status": "rejected"}}
    assert "usage limit" in reader.verdict(limited) and limited["usage_limited"]


def test_reader_environment_drops_every_key_and_provider_variable(monkeypatch):
    from corpus import reader
    for name in ("ANTHROPIC_" + "API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK"):
        monkeypatch.setenv(name, "x")
    env = reader.child_environment()
    assert not [name for name in env if name.startswith("ANTHROPIC_") or name.startswith("CLAUDE_CODE_USE_")]
    assert "PATH" in env
    args = reader.command("s", {}, model="sonnet", effort="high", images=False)
    assert "--bare" not in args and args[args.index("--tools") + 1] == ""


def test_rename_moves_extractions_with_the_key_and_keeps_them_current(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    (root / "markdown" / "smith2001a.md").rename(root / "markdown" / "smith2001b.md")
    assert extract.rename("smith2001a", "smith2001b") and not extract.rename("smith2001a", "smith2001c")
    assert extract.status(extract.folder_of("smith2001b", out["id"]))["status"] == "current"
    again = extract.run("smith2001b", QUESTION, SUBJECT, [], reads=1)
    assert again["id"] == out["id"] and again["ran"] == 0 and again["statements"] == 4


def test_newest_extraction_is_current_and_eviction_restores_the_one_before(root, reads):
    from corpus import extract
    plain = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    with_context = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    old, new = (extract.folder_of("smith2001a", out["id"]) for out in (plain, with_context))
    assert extract.status(old) == {"status": "superseded", "reason": f"replaced by {new.name}", "by": new.name}
    assert extract.status(new)["status"] == "current"
    assert "superseded" in (extract.DIR / "smith2001a" / "index.md").read_text()
    assert extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)["ran"] == 0

    # The earlier read was made without context and the subject now has some:
    # evicting the newest does not make it current.
    extract.evict("smith2001a", new.name, "a bad read")
    back = extract.describe(old)
    assert back["status"] == "stale" and "now has context" in back["reason"]
    assert back["by_list"] == {"statements": 4}

    # Same context again: the newest is current, and evicting it restores the one before.
    third = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    fourth = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1, again=True)
    assert third["id"] != fourth["id"] != new.name
    assert extract.status(extract.folder_of("smith2001a", third["id"]))["status"] == "superseded"
    extract.evict("smith2001a", fourth["id"], "a bad read")
    assert extract.status(extract.folder_of("smith2001a", third["id"]))["status"] == "current"


def test_figure_read_adds_only_image_statements_to_the_text_extraction(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    calls = []

    def fake(system, prompt, schema, images=None, **options):
        calls.append(images)
        answer = dict(ANSWERS[0])
        if images:
            answer["statements"] = [statement("The Kirtland is Maastrichtian.", 2),
                                    statement("FIGURE: the column puts the Kirtland at 74 Ma", 7, read_from_image=True)]
        else:
            answer["statements"] = ANSWERS[0]["statements"][:3]
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7])
    assert out["ran"] == 2 and [bool(c) for c in calls] == [False, True]
    assert out["statements"] == 4 and out["from_image"] == 1 and out["figure_reads"] == [[7]]
    assert len(extract.extraction_folders("smith2001a")) == 1
    rows = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)["statements"]
    assert [s["n"] for s in rows] == [1, 2, 3, 4]
    assert rows[3]["pages_supplied"] == [7] and rows[3]["from_image"] and rows[3]["figure_read"] == "p7"
    assert not any(s["quote"] == "The Kirtland is Maastrichtian." for s in rows)

    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7])["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7, 9])["figure_reads"] == [[7], [7, 9]]

    newer = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    shown = extract.describe(extract.folder_of("smith2001a", newer["id"]))
    assert shown["from_image"] == 0 and shown["figure_reads_on_replaced_extractions"] == [[7], [7, 9]]


def test_any_change_of_context_makes_the_subjects_extractions_stale(root, reads):
    from corpus import extract
    one = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    two = extract.run("li2010a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    folders = [extract.folder_of("smith2001a", one["id"]), extract.folder_of("li2010a", two["id"])]
    assert [extract.status(f)["status"] for f in folders] == ["current", "current"]
    assert extract.status(folders[0], context=["the lower beds", "the upper beds"])["status"] == "stale"
    extract.run("li2010a", QUESTION, SUBJECT, ["the lower beds", "the upper beds"], reads=1)
    state = extract.status(folders[0])
    assert state["status"] == "stale" and "context has changed" in state["reason"]
    assert extract.status(folders[0], context=["the lower beds"])["status"] == "current"


def test_depth_decides_what_answers_a_request(root, reads):
    from corpus import extract
    tail = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    assert tail["depth"] == "tail" and tail["ran"] == 1 and tail["reads"] == 1
    assert tail["found_by_every_read"] is None and tail["shared_by_first_two_reads"] is None
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")["ran"] == 0
    full = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="full")
    assert full["id"] != tail["id"] and full["depth"] == "full" and full["ran"] >= 2
    assert extract.status(extract.folder_of("smith2001a", tail["id"]))["status"] == "superseded"
    answered = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    assert answered["id"] == full["id"] and answered["ran"] == 0 and answered["depth"] == "full"
    custom = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail", model="haiku")
    assert custom["depth"] == "custom" and custom["id"] != full["id"]


def test_tail_does_not_quietly_replace_a_full_extraction_that_went_stale(root, reads):
    from corpus import extract
    extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], depth="full")
    changed = ["the lower beds", "the upper beds"]
    with pytest.raises(extract.Problem, match="read at full depth"):
        extract.run("smith2001a", QUESTION, SUBJECT, changed, depth="tail")
    assert extract.run("smith2001a", QUESTION, SUBJECT, changed, depth="tail", demote=True)["depth"] == "tail"


def test_a_run_without_context_must_say_so_and_changes_nothing_else(root, reads):
    from corpus import extract
    kept = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    with pytest.raises(extract.Problem, match="recorded context"):
        extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)
    once = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, no_context=True)
    assert once["status"] == "stale" and once["reason"] == extract.NO_CONTEXT and once["ran"] == 1
    assert extract.status(extract.folder_of("smith2001a", kept["id"]))["status"] == "current"
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, no_context=True)["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)["id"] == kept["id"]


def test_a_book_held_as_chapters_is_not_read_whole(root, reads):
    import json

    from corpus import extract
    (root / "manifest.json").write_text(json.dumps({"smith2001a": {"chapters": [
        {"key": "li2010a", "chapter": 1, "title": "Beds", "pages": "1-9"}]}}), encoding="utf-8")
    with pytest.raises(extract.Problem, match=r"li2010a \(Beds, pp. 1-9\)"):
        extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)["ran"] == 1


def test_cited_by_matches_reference_entries_now_and_keeps_weak_matches_apart(root, monkeypatch):
    from corpus import cited_by, extract, reader
    entry = "Jones, A. B. 1990. The stratigraphy and age of the Kirtland Shale of New Mexico. J. Geol. 1: 1-20."
    (root / "markdown" / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age (Jones, 1990).\n\n"
        "The upper beds are Maastrichtian (Brown, 1985).\n\n## References\n\n"
        "- Jones, A. B. 1990. The stratigraphy and age of the Kirt-\nland Shale of New Mexico. J. Geol. 1: 1-20.\n",
        encoding="utf-8")
    question = {**QUESTION, "name": "ages4", "union_fields": ["statements[].cited_works"],
                "reference_fields": ["statements[].cited_works[].reference_entry"],
                "citation_fields": ["statements[].cited_works[].citation_as_printed"]}
    first = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones, 1990).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Jones, 1990", "reference_entry": entry.replace("Kirtland", "Kirt-land")}]},
        {"quote": "The upper beds are Maastrichtian (Brown, 1985).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Brown, 1985", "reference_entry": None}]}]}
    second = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones, 1990).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Jones, 1990", "reference_entry": entry}]}]}
    answers = iter([first, second, first])
    monkeypatch.setattr(reader, "read", lambda *a, **k: {"answer": next(answers), "model": "test-model",
                                                         "seconds": 1, "tools": ["StructuredOutput"]})
    made = extract.run("smith2001a", question, SUBJECT, [])
    assert made["reference_entries"] == 1 and made["reference_entries_not_found"] == 0
    result = json.loads((extract.folder_of("smith2001a", made["id"]) / "result.json").read_text(encoding="utf-8"))
    works = result["statements"][0]["cited_works"]
    assert len(works) == 1 and works[0]["entry_check"] == {"found": True, "page": 1}

    manifest = {
        "jones1990a": {"year": "1990", "citation": {"author": "Jones, A. B.", "year": "1990",
                       "title": "The stratigraphy and age of the Kirtland Shale of New Mexico"}},
        "jones1990b": {"year": "1990", "citation": {"author": "Jones, A. B.", "year": "1990",
                       "title": "Fossil turtles of the San Juan Basin and their bearing on correlation"}},
        "brown1985a": {"year": "1985", "citation": {"author": "Brown, C.", "year": "1985",
                       "title": "A wholly different paper about the upper beds of the basin"}}}
    out = cited_by.cited_by(["jones1990a", "jones1990b", "brown1985a", "absent2000a"], manifest)
    by_key = {paper["key"]: paper for paper in out["papers"]}
    assert out["cannot_match"] == [{"key": "absent2000a", "reason": "not in the manifest"}]
    assert out["extractions_searched"] == 1 and out["extractions_without_entries"] == 0
    hit = by_key["jones1990a"]["subjects"]["ages4/kirtland"]["matches"]
    assert [(r["citing"], r["statement"], r["test"], r["entry_verbatim"]) for r in hit] == [("smith2001a", 1, "title", True)]
    near = by_key["jones1990b"]["subjects"]["ages4/kirtland"]
    assert near["matches"] == [] and near["near_misses"][0]["test"].startswith("first author and year")
    weak = by_key["brown1985a"]["subjects"]["ages4/kirtland"]
    assert weak["matches"] == [] and [r["citation_as_printed"] for r in weak["weak"]] == ["Brown, 1985"]


def test_a_quote_that_stops_before_its_sentence_does_is_flagged():
    p = part("<!-- page 1 -->\n\nAs NMMNH P-33902 and the holotype of *Ojoraptorsaurus* are from the same member, "
             "they are the same age.\n\n| Kirtland Shale | Campanian |\n\nThe unit is Campanian\n\nnext paragraph.\n")
    assert quotes.check([p], "As NMMNH P-33902 and the holotype of Ojoraptorsaurus are")["ends_mid_sentence"] is True
    assert quotes.check([p], "holotype of Ojoraptorsaurus are from the same member,")["ends_mid_sentence"] is True
    for whole in ("they are the same age.", "Kirtland Shale", "The unit is Campanian",
                  "As NMMNH P-33902 and the holotype of Ojoraptorsaurus are from the same member"):
        found = quotes.check([p], whole)
        assert found["found"] and ("ends_mid_sentence" in found) == whole.endswith("member")


def test_a_chapter_is_sent_with_the_entries_it_cites_from_its_books_list(root, monkeypatch):
    from corpus import extract, literature, reader
    (root / "markdown" / "book2004a.md").write_text(
        "<!-- page 1 -->\n\nPreface.\n\n<!-- page 9 -->\n\n## Literature Cited\n\n"
        "- Jones, A. B. 1990. The age of the Kirtland Shale. J. Geol. 1: 1-20.\n"
        "- ———. 1991. More on the Kirtland Shale. J. Geol. 2: 1-9.\n"
        "- Brown, C., 1985, Not cited by the chapter. J. Geol. 3: 5.\n\n<!-- page 10 -->\n\nIndex.\n", encoding="utf-8")
    (root / "markdown" / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age (Jones 1991; White 1970).\n", encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"book2004a": {
        "chapters": [{"key": "smith2001a", "chapter": 1, "title": "Beds", "pages": "1-9"}],
        "reference_list": {"from_page": 9, "to_page": 9}}}), encoding="utf-8")
    question = {**QUESTION, "name": "ages4", "prompt": QUESTION["prompt"] + f"\nA block headed {literature.HEADING} may follow.",
                "reference_fields": ["statements[].cited_works[].reference_entry"]}
    assert extract.book_references("smith2001a", QUESTION) is None          # the prompt does not name the block
    sent = extract.paper_text("smith2001a", question)
    assert "- [Jones, A. B.] ———. 1991. More on the Kirtland Shale." in sent
    assert "Not cited by the chapter" not in sent and "1990. The age" not in sent
    assert sent.rstrip().endswith("no entry was found in the book's list: White 1970")
    answer = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones 1991; White 1970).", "pdf_page": 1,
         "cited_works": [{"reference_entry": "———. 1991. More on the Kirtland Shale. J. Geol. 2: 1-9."}]},
        {"quote": "More on the Kirtland Shale.", "pdf_page": None, "cited_works": []}]}
    monkeypatch.setattr(reader, "read", lambda *a, **k: {"answer": answer, "model": "test-model", "seconds": 1,
                                                         "tools": ["StructuredOutput"]})
    made = extract.run("smith2001a", question, SUBJECT, [], depth="tail")
    result = json.loads((extract.folder_of("smith2001a", made["id"]) / "result.json").read_text(encoding="utf-8"))
    assert result["book_references"] == {"book": "book2004a", "entries": 1, "loose": 0, "unmatched": ["White 1970"]}
    assert result["statements"][0]["cited_works"][0]["entry_check"] == {"found": True, "page": None, "in": "book references"}
    assert result["statements"][1]["quote_check"]["found"] is False        # a statement quoted from the block


def test_candidates_reads_every_page_range_and_a_part_title_inside_a_series_title():
    from corpus import cite_match
    manifest = {"bauer1916a": {"year": "1916", "citation": {
        "author": "Bauer, C. M.", "year": "1916", "pages": "271-278",
        "title": "Contributions to the geology and paleontology of San Juan County, New Mexico. 1. Stratigraphy of "
                 "a part of the Chaco River Valley"}}}
    index = cite_match.build_index(manifest)
    entry = ("Bauer, C. M., 1916, Stratigraphy of a part of the Chaco River valley: U.S. Geol. Survey Prof. Paper "
             "98-P, p. 271-278, pis. 64-71, fig. 27.")
    assert cite_match.candidates(entry, index)[0]["test"] == "author, year and pages"
    assert cite_match.candidates(entry.replace("p. 271-278, ", ""), index)[0]["test"] == "title inside the paper's title"
    assert cite_match.candidates(entry.replace("Bauer, C. M.", "Reeside, J. B.").replace("271-278", "1-9"), index) == []


def test_table_signs_name_swallowed_text_and_stacked_rows():
    from corpus import tables
    text = ("<!-- page 3 -->\n\n| Specimen | Length | Width |\n|---|---|---|\n| MP 67.20.29<br>MP 91.18.23 | 12<br>14 | 3<br>4 |\n"
            "| MP 1.2.3 | 5 | 6 |\n\n<!-- page 4 -->\n\n| Unit | Feet |\n|---|---|\n"
            "| Bauer, C. M., 1916, Stratigraphy of a part of the Chaco River valley: U.S. Geol. Survey Prof. Paper 98. | 5 |\n"
            "| 6. Claystone, greenish-gray | 5.0 |\n\n| A | B |\n|---|---|\n| one | two |\n")
    first, second, third = tables.find(text)
    assert (first["page"], second["page"]) == (3, 4)
    assert tables.signs(first) == {"stacked rows": 1} and tables.kind(first) == "locality or specimen"
    assert tables.signs(second) == {"swallowed text": 1} and tables.kind(second) == "measured section"
    assert tables.signs(third) == {}


def test_tables_find_reads_html_tables():
    from corpus import tables
    text = ("<!-- page 5 -->\n\n<table>\n<tr>\n<th rowspan=\"2\">Formation.</th>\n<th>Thickness (feet).</th>\n</tr>\n"
            "<tr>\n<td>Kirtland shale</td>\n<td>836–1,180<br>0–455</td>\n</tr>\n</table>\n")
    (table,) = tables.find(text)
    assert table["page"] == 5 and table["html"]
    assert table["rows"] == [["Formation.", "Thickness (feet)."], ["Kirtland shale", "836–1,180<br>0–455"]]
    assert "uneven rows" not in tables.signs({**table, "rows": table["rows"] + [["a"]]})


def test_an_extraction_names_the_papers_unresolved_table_pages(root, reads):
    from corpus import extract
    (root / "manifest.json").write_text(json.dumps(
        {"smith2001a": {"conversion": {"table_pages_unresolved": [2]}}}), encoding="utf-8")
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    shown = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)
    assert shown["table_pages_unresolved"] == [2] and shown["table_pages_unresolved_now"] == [2]
    result = json.loads((extract.folder_of("smith2001a", out["id"]) / "result.json").read_text(encoding="utf-8"))
    marked = [s for s in result["statements"] if s.get("on_unresolved_table_page")]
    assert marked and all(s["quote_check"]["page"] == 2 for s in marked)
    assert shown["statements_on_unresolved_table_pages"] == len(marked)
    assert "PDF pages 2 of this paper" in (root / "extractions" / "smith2001a" / "index.md").read_text(encoding="utf-8")


def test_a_title_under_another_author_and_year_is_not_accepted_and_stubs_match_by_their_citation():
    from corpus import cite_match
    title = "Magnetic polarity zonation and biostratigraphy of Late Cretaceous and Paleocene continental deposits"
    manifest = {"lucas1982z": {"acquisition": {"pdf_path": "pdfs/lucas1982z.pdf", "acquired_for":
                               f"Lucas, S. G. and Schoch, R. M., 1982, Discussion: {title}: Am. J. Sci., v. 282, p. 920-927."}},
                "fassett1971z": {"acquisition": {"pdf_path": "pdfs/fassett1971z.pdf", "acquired_for":
                                 "Fassett, J. E. and Hinds, J. S., 1971, Geology and fuel resources of the Fruitland "
                                 "Formation and Kirtland Shale of the San Juan Basin: U.S. Geol. Survey Prof. Paper 676, 76 p."}}}
    index = cite_match.build_index(manifest)
    (row,) = cite_match.candidates(f"Lindsay, E. H., Butler, R. F. and Johnson, N. M., 1981, {title}: Am. J. Sci., v. 281, p. 390-435.", index)
    assert (row["key"], row["accepted"]) == ("lucas1982z", False)
    assert cite_match.candidates(f"Lucas, S. G. and Schoch, R. M., 1982, {title}: discussion: Am. J. Sci., v. 282, p. 920-927.", index)[0]["accepted"]
    hit = cite_match.candidates("Fassett, J. E. and Hinds, J. S., 1971, Geology and fuel resources of the Fruitland Formation "
                                "and Kirtland Shale of the San Juan Basin, New Mexico and Colorado: Professional Paper 676", index)[0]
    assert (hit["key"], hit["accepted"]) == ("fassett1971z", True)


def test_quotes_split_with_a_short_tail_table_cells_and_unfinished_endings():
    from corpus import quotes
    text = ("<!-- page 3 -->\n\nThe Bisti Member comprises two brown-capped sandstones and a thin coal (Hunt,\n\n---\n\n"
            "<!-- page 4 -->\n\n# 218\n\nFIGURE 1. Distribution of the Fruitland and Kirtland Formations.\n\n"
            "1984). Where only one sandstone is present it is the Bisti.\n\n"
            "<table>\n<tr><td>Kirtland shale.</td><td>Light-gray shale. Fluviatile.</td><td>0–135</td></tr>\n"
            "<tr><td>Farmington sandstone member; gray sandstone.</td><td>480</td></tr>\n</table>\n\n"
            "The Kirtland shale may be divided into three members, all\n\n⁴¹ Gilmore, C. W., Reptilian faunas.\n")
    part = quotes.Part("text", "x.md", text=text)
    split = quotes.check([part], "The Bisti Member comprises two brown-capped sandstones and a thin coal (Hunt, 1984).")
    assert split["found"] and (split["page"], split["to_page"]) == (3, 4)
    assert not quotes.check([part], "a thin coal (Hunt, 1985).")["found"]
    cells = quotes.check([part], "Kirtland shale. | Light-gray shale. Fluviatile. | Farmington sandstone member; gray sandstone.")
    assert cells["found"] and cells["cells"] == 3 and cells["page"] == 4
    assert not quotes.check([part], "Kirtland shale. | Dark shale.")["found"]
    assert quotes.check([part], "The Kirtland shale may be divided into three members, all")["ends_mid_sentence"]


def test_figure_notes_from_two_reads_are_one_per_figure():
    from corpus import extract
    question = {**QUESTION, "figure_field": "figures"}
    answers = {1: {"statements": [], "figures": ["Plate I, geologic map (page 7): only the explanation is readable.",
                                                  "Figure 2 (page 36): naming of beds."]},
               2: {"statements": [], "figures": ["Plate I, geologic map and explanation (PDF page 7): Kirtland shale with Kkf; boundaries not readable.",
                                                  "Fig. 2, differences in naming of beds near Ojo Alamo (PDF page 36).",
                                                  "Correlation table (page 12)."]}}
    figures = extract.combine(question, answers, [], [])["fields"]["figures"]
    assert len(figures) == 3 and figures[0].startswith("Plate I, geologic map and explanation")


def test_a_quote_split_by_a_page_break_with_footnotes_under_it_is_found():
    from corpus import quotes
    text = ("<!-- page 28 -->\n\nThe Fruitland formation and the Kirtland shale together make up the Laramie formation of the\n\n"
            "⁸ For references to literature see footnote, p. 161.\n\n---\n\n<!-- page 29 -->\n\n"
            "older works dealing with the San Juan Basin. The Ojo Alamo sandstone was also included.\n")
    part = quotes.Part("text", "x.md", text=text)
    hit = quotes.check([part], "the Kirtland shale together make up the Laramie formation of the older works dealing with the San Juan Basin.")
    assert hit["found"] and (hit["page"], hit["to_page"]) == (28, 29)
    assert not quotes.check([part], "the Kirtland shale together make up the Laramie formation of the newer works dealing with the San Juan Basin.")["found"]


def test_a_table_caption_with_no_table_on_its_page_is_reported():
    from corpus import tables
    text = ("<!-- page 1 -->\n\nTABLE 1. Ages.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n"
            "<!-- page 2 -->\n\nTABLE 13. Stratigraphic distribution of taxa.\n\nRunning text of the page goes on here.\n\n"
            "<!-- page 3 -->\n\nSee Table 2 for the dates. Table 2 is cited again.\n\n**Table 3.** Caption at the foot.\n\n"
            "<!-- page 4 -->\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n")
    assert tables.captions_without_table(text) == [2]


def test_recheck_updates_a_stored_quote_check_without_a_read(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    folder = extract.folder_of("smith2001a", out["id"])
    path = folder / "result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    was = dict(result["statements"][0]["quote_check"])
    result["statements"][0]["quote_check"] = {"found": False, "in": None, "page": None, "occurrences": 0}
    path.write_text(json.dumps(result), encoding="utf-8")
    calls = len(reads)
    changed = extract.recheck(folder)["changed"]
    assert len(reads) == calls and [c["n"] for c in changed] == [result["statements"][0]["n"]]
    assert json.loads(path.read_text(encoding="utf-8"))["statements"][0]["quote_check"] == was
    assert extract.recheck(folder)["changed"] == []
    (root / "markdown" / "smith2001a.md").write_text("<!-- page 1 -->\n\nOther text entirely.\n", encoding="utf-8")
    with pytest.raises(extract.Problem, match="text has changed"):
        extract.recheck(folder)


def test_a_figure_read_keeps_its_page_notes_even_with_no_statement(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    note = {"pdf_page": 7, "note": "Plate XXII: columnar sections; no formation boundary is labelled."}

    def fake(system, prompt, schema, images=None, **options):
        answer = {"statements": [] if images else ANSWERS[0]["statements"][:2]}
        if images:
            answer["image_notes"] = [note]
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", {**QUESTION, "image_note_field": "image_notes"}, SUBJECT, [], reads=1, pages=[7])
    assert out["from_image"] == 0 and out["figure_notes"] == [{"pages": [7], "notes": [note]}]


def test_recheck_refuses_a_superseded_extraction_whose_paper_changed(root, reads):
    from corpus import extract
    first = extract.run("smith2001a", QUESTION, SUBJECT, [])
    path = root / "markdown" / "smith2001a.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nA new closing paragraph about the Kirtland Formation.\n", encoding="utf-8")
    extract.run("smith2001a", QUESTION, SUBJECT, [])
    with pytest.raises(extract.Problem, match="text has changed"):
        extract.recheck(extract.folder_of("smith2001a", first["id"]))


def test_matrix_rows_are_corrected_from_the_text_layer():
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("repair_matrix_rows", Path(__file__).parent.parent / "scripts" / "repair_matrix_rows.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["repair_matrix_rows"] = module
    spec.loader.exec_module(module)
    block = ("| Taxon | 10 | 20 |\n|---|---|---|\n| *Marasuchus* | ?o???????? | ?????????? |\n"
             "| *Anabisetia* | ????????? | ?????????? |\n| BMNH A100 | ??0--1?0?? | 1?01100??1 |\n| *Unknown* | 0000000000 | 1111111111 |")
    layer = "Marasuchus ?0???????? ?????????? \r\nAnabisetia ?????1???? ?????? ????\r\nBMNH A100 ? ? 0 - - 1 ? 0 ? ? 1 ? 0 1 1 0 0 ? ? 1\r\n"
    new, fixed, same, left = module.repair_page(block, layer)
    assert (fixed, same, len(left)) == (2, 1, 1)
    assert "| *Marasuchus* | ?0???????? | ?????????? |" in new and "| *Anabisetia* | ?????1???? | ?????????? |" in new


def test_retranslate_replaces_only_the_named_page():
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("convert_retranslate", Path(__file__).parent.parent / "scripts" / "convert_retranslate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["convert_retranslate"] = module
    spec.loader.exec_module(module)
    text = "<!-- page 1 -->\n\nfirst\n\n<!-- page 2 -->\n\nold table\n\n<!-- page 3 -->\n\nlast\n"
    assert module.splice(text, 2, "new table") == "<!-- page 1 -->\n\nfirst\n\n<!-- page 2 -->\n\nnew table\n\n<!-- page 3 -->\n\nlast\n"
    assert module.splice(text, 3, "end").endswith("<!-- page 3 -->\n\nend\n\n")
    assert module.splice(text, 4, "x") is None
    assert module.pages_of(text, 9000) == {1: ["first"], 2: ["old table"], 3: ["last"]}
    assert module.page_spec("3, 5-7") == [3, 5, 6, 7]


def test_translation_page_checks_find_a_false_start_without_its_wording():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("qc_translations", Path(__file__).parent.parent / "scripts" / "qc_translations.py")
    qc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qc)
    german = ("oben verdickt und etwas nach hinten gekrümmt, auf der Oberseite ist er zweiteilig. " * 3).strip()
    english = ("thickened at the top and curved somewhat backward; on its upper surface it is divided in two. " * 3).strip()
    filler = "The vertebra is of the usual form and the centrum is long and low in this specimen of the animal. " * 4
    src = f"<!-- page 1 -->\n\n{german}\n\nDer Wirbel ist lang.\n"
    clean = f"<!-- page 1 -->\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, clean, 2.6) == []
    echoed = f"<!-- page 1 -->\n\n{german}\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, echoed, 2.6) == ["source-para(p. 1)"]
    doubled = f"<!-- page 1 -->\n\n{english}\n\n{filler}\n\nAgain:\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, doubled, 2.6) == ["repeat(p. 1)"]


def test_a_paper_too_long_for_one_read_is_read_in_parts_and_stored_as_one_extraction(root, monkeypatch):
    from corpus import extract, reader
    monkeypatch.setattr(extract, "WHOLE_CHARACTERS", 300)
    monkeypatch.setattr(extract, "PART_CHARACTERS", 330)
    pad = "Nothing of note is printed in this paragraph of the text at all. "
    md = root / "markdown"
    (md / "long2000a.md").write_text(
        f"<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age.\n\n{pad}\n\n"
        f"<!-- page 2 -->\n\n{pad * 2}\n\n<!-- page 3 -->\n\nThe Kirtland is Maastrichtian.\n\n{pad}\n", encoding="utf-8")
    from corpus import passages
    assert passages.WHOLE_CHARACTERS == 1_700_000 and passages.whole_read(1_700_001) == "parts"
    parts = extract.paper_parts("long2000a")
    assert [p["pages"] for p in parts] == [[1, 2], [3, 3]] and "part 2 of 2: PDF pages 3-3" in parts[1]["text"]
    assert extract.paper_parts("smith2001a") is None
    calls, fail = [], [True]

    def fake(system, prompt, schema, **options):
        calls.append(prompt)
        second = "part 2 of 2" in prompt
        if second and fail[0]:
            fail[0] = False
            raise reader.ReadFailed("the call failed", {})
        quote = "The Kirtland is Maastrichtian." if second else "The Kirtland Formation is late Campanian in age."
        return {"answer": {"mentioned": True, "figures": ["Fig. 2"] if second else [], "definitions": [],
                           "statements": [statement(quote, 3 if second else 1)]}, "model": "test-model", "seconds": 1}

    monkeypatch.setattr(reader, "read", fake)
    with pytest.raises(reader.ReadFailed):
        extract.run("long2000a", QUESTION, SUBJECT, [], depth="tail")
    done = extract.run("long2000a", QUESTION, SUBJECT, [], depth="tail")       # part 1 is not read again
    assert done["ran"] == 1 and len(calls) == 3 and done["status"] == "current"
    result = json.loads((extract.DIR / "long2000a" / done["id"] / "result.json").read_text())
    assert [s["quote_check"]["page"] for s in result["statements"]] == [1, 3]
    assert [p["pages"] for p in result["read_in_parts"]] == [[1, 2], [3, 3]]
    assert extract.merge_part_answers([{"a": ["x"], "b": False, "c": ""}, {"a": ["x", "y"], "b": True, "c": "z"}]) == {
        "a": ["x", "y"], "b": True, "c": "z"}


def test_page_markers_are_placed_by_each_pages_own_text():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("repair_page_markers", Path(__file__).parent.parent / "scripts" / "repair_page_markers.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    text = ("# A title of the paper\n\nThe first page says a number of things about the beds. The sentence runs over "
            "the page break and ends here on the second page of the paper.\n\nA last paragraph on the third page of it.\n")
    pages = {1: "A title of the paper\nThe first page says a number of things about the beds. The sentence runs over",
             2: "RUNNING HEAD OF THE JOURNAL 1999\nthe page break and ends here on the second page of the paper.",
             3: "", 4: "A last paragraph on the third page of it."}
    starts, used = tool.place(text, pages)
    assert sorted(starts) == [1, 2, 4] and used[2] == 1
    new = tool.insert(text, starts, sorted(pages))
    assert tool.MARKER.sub("", new).split() == text.split()
    assert "runs over \n\n<!-- page 2 -->\n\nthe page break" in new and "<!-- page 3 -->\n\n<!-- page 4 -->\n\nA last" in new


def test_a_reference_entry_opening_with_markup_still_gives_its_first_author():
    from corpus import cite_match
    assert cite_match.first_surname("**Bauer, C.M.** 1916. Contributions") == "bauer"
    assert cite_match.first_surname("- [12] *Gilmore CW. 1922.* Discovery") == "gilmore"
    assert cite_match.first_surname("3. D'Emic, M.D., 2011") == cite_match.first_surname("D'Emic, M.D., 2011")


def test_a_file_that_is_only_a_reference_list_counts_as_references_throughout():
    from corpus import passages
    entries = "\n\n".join(f"{n}.\n\nAlbright LB, Titus AL. Magnetostratigraphy of Upper Cretaceous strata in the Kirtland "
                          f"Formation, part {n}. Cretaceous Research. 2016;63: 77–94." for n in range(1, 13))
    text = "**S1 Text. References for the chart.**\n\n" + entries + "\n"
    finder = passages.ReferenceFinder(text)
    at = text.index("Kirtland Formation, part 7")
    assert finder.list_file and finder(at, at + 20)
    paper = "# A paper\n\n" + "\n\n".join("The Kirtland Formation is discussed here at some length, in prose." for _ in range(30)) + "\n\n" + entries
    assert not passages.ReferenceFinder(paper).list_file


def test_a_quote_that_is_a_whole_list_item_or_table_cell_does_not_end_mid_sentence():
    from corpus import quotes
    text = "- DM107:DM109, fill #CCFFCC: Kirtland Taxon A\n- next\n\n| Unit | Kirtland Taxon A | 75 |\n\nIt lies above a\nthin coal.\n"
    item = text.index("DM107"), text.index(" A\n") + 2
    cell = text.index("Kirtland Taxon A |"), text.index("Kirtland Taxon A |") + 16
    assert quotes.whole_item(text, item) and quotes.whole_item(text, cell)
    assert not quotes.whole_item(text, (text.index("fill"), item[1]))
    assert not quotes.whole_item(text, (text.index("It lies"), text.index("above a") + 7))


def test_supplement_mentions_name_their_files_and_match_held_supplements():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("supplements", Path(__file__).parent.parent / "scripts" / "supplements.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.named_in("see [S1](#page-3) [Table](#page-3) and Supplementary Figures S2, Online Resource 3".replace("](#page-3)", "").replace("[", "")) \
        == [("table", "1"), ("figure", "2"), ("online resource", "3")]
    assert not any(p.search("a Supplement to number 3 of the journal, used to supplement the diet") for p in tool.FORMS.values())
    assert tool.FORMS["supplementary"].search("Supplemental Information") and tool.FORMS["data repository"].search("GSA Data Repository item 2016095")
    held = [{"key": "k-supplemental-s3", "name": "supplemental-s3", "opens_with": ["text S1"], "names": ["table S1", "text S1"]},
            {"key": "k-table-s2", "name": "table-s2", "opens_with": [], "names": []}]
    assert tool.match("text", "1", held)["held"] == "k-supplemental-s3" and tool.match("table", "2", held)["held"] == "k-table-s2"
    assert tool.match("table", "1", held) == {"held": None, "named_in": ["k-supplemental-s3"]}
    assert tool.match("figure", "3", held) == {"held": None, "same_number": ["k-supplemental-s3"]}
    assert [s for s in tool.sentences("See Fig. 2 and Table S1. The rest follows.")] == [(0, 24), (25, 42)]


def test_the_adjective_supplementary_counts_only_in_a_reference_position():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("supplements", Path(__file__).parent.parent / "scripts" / "supplements.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def counted(text, year=2010):
        return tool.counted([n for n, p in tool.FORMS.items() if p.search(text)], text, year)
    assert not counted("a fork or supplementary rib") and not counted("Some of the supplemental fragments are lost")
    assert not counted("Much of this supplemental material was initially catalogued (in 1937) as part of the holotype")
    assert not counted("See the supplementary plates", 1950)
    assert counted("The matrix is given in the supplementary material.") and counted("| View supplementary material |")
    assert counted("all measurements are given (Supplementary Table 3)") and counted("Supplementary data")
    assert tool.of_another_work("The values differ (see his supplemental material table 2)")
    assert tool.of_another_work("Sues and Averianov (2009: fig. 2, electronic supplement 4), though")
    assert not tool.of_another_work("see Supplementary Table S2 for complete U–Pb isotopic data (Smith 2010)")


def test_an_image_only_read_gets_no_paper_text_and_is_stored_apart(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    prompts = []

    def fake(system, prompt, schema, images=None, **options):
        prompts.append((prompt, bool(images)))
        answer = dict(ANSWERS[0])
        answer["statements"] = ([statement("Specimen A1 is Campanian, from locality 1.", 2),
                                 statement("a label the conversion does not have", 2),
                                 statement("FIGURE: the column puts the Kirtland at 74 Ma", 2, read_from_image=True)]
                                if images else ANSWERS[0]["statements"][:3])
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2], image_only=True)
    text_prompt, image_prompt = prompts[0][0], prompts[1][0]
    assert out["ran"] == 2 and "Specimen A1" in text_prompt
    assert "Specimen A1" not in image_prompt and "text is not supplied" in image_prompt and prompts[1][1]
    assert out["statements"] == 3 and out["from_image"] == 0 and out["figure_reads"] == []
    assert out["image_only_reads"] == [{"pages": [2], "statements": 3}]
    result = extract.read_json(extract.folder_of("smith2001a", out["id"]) / "result.json")
    apart = result["image_only_reads"][0]
    assert apart["name"] == "p2-image-only" and all(s["image_only_read"] == "p2-image-only" for s in apart["statements"])
    found = {s["quote"]: s["quote_check"]["found"] for s in apart["statements"] if not s.get("from_image")}
    assert found == {"Specimen A1 is Campanian, from locality 1.": True, "a label the conversion does not have": False}
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2], image_only=True)["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2])["figure_reads"] == [[2]]
    with pytest.raises(extract.Problem):
        extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, image_only=True)


def test_a_title_match_is_refused_when_pages_or_year_say_it_is_another_work():
    from corpus import cite_match
    title = "Magnetic polarity zonation and biostratigraphy of Late Cretaceous and Paleocene continental deposits, San Juan Basin, New Mexico"
    manifest = {
        "lucas1982z": {"in_bib": False, "acquisition": {"pdf_path": "x", "acquired_for":
                       f"Lucas, S. G. and Schoch, R. M., 1982, Discussion: {title}: American Journal of Science, v. 282, p. 920-927."}},
        "fassett2000z": {"in_bib": False, "acquisition": {"pdf_path": "x", "acquired_for":
                         "Fassett, J. E., 2000, Geology and coal resources of the Fruitland Formation, Chapter Q, in Kirschbaum, M. A., "
                         "eds., Geologic Assessment of Coal in the Colorado Plateau: Arizona, Colorado, New Mexico, and Utah: "
                         "U.S. Geological Survey Professional Paper 1625-B, p. Q1-Q132."}}}
    idx = cite_match.build_index(manifest, repo=__import__("pathlib").Path("/nonexistent"))

    def accepted(entry):
        return [r["key"] for r in cite_match.candidates(entry, idx) if r["accepted"]]
    assert accepted(f"——, 1981, {title}: American Journal of Science, v. 281, p. 390–435.") == []
    assert accepted(f"Lucas, S. G. and Schoch, R. M., 1982, Discussion of {title}: Am. Jour. Sci., v. 282, p. 920-927.") == ["lucas1982z"]
    assert accepted(f"——, 1982, Discussion: {title}: Am. Jour. Sci., v. 282, p. 921-927.") == ["lucas1982z"]     # pages overlap
    assert accepted("107. Fassett, J. E. in *Geologic Assessment of Coal in the Colorado Plateau: Arizona, Colorado, New Mexico, "
                    "and Utah* (eds M. A. Kirschbaum) Q1-Q132 (U.S. Geological Survey Professional Paper 1625–B, 2000).") == ["fassett2000z"]
    assert cite_match.first_surname("[Brown, B., 1910. The Cretaceous Ojo Alamo beds](http://x)") == "brown"


def test_an_extraction_whose_reads_are_being_made_is_running_not_incomplete(root, monkeypatch):
    import os
    from corpus import extract, reader
    seen = {}

    def fake(system, prompt, schema, **options):
        folder = extract.extraction_folders("smith2001a")[0]
        seen["during"] = extract.status(folder)["status"]
        with pytest.raises(extract.Problem):
            extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
        return {"answer": ANSWERS[0], "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.folder_of("smith2001a", out["id"])
    assert seen["during"] == "running" and out["status"] == "current" and not (folder / extract.RUNNING).exists()
    (folder / "result.json").rename(folder / "result.kept")
    extract.store(folder / extract.RUNNING, {"pid": 2 ** 22 + 12345, "started": "then"})       # a run that died
    assert extract.status(folder)["status"] == "incomplete"
    extract.store(folder / extract.RUNNING, {"pid": os.getpid(), "started": "then"})
    assert extract.status(folder)["status"] == "running"


def test_the_printed_page_is_read_from_page_edges_and_counted_across_a_page_that_prints_none(monkeypatch):
    from corpus import printed
    pages = {1: ["A TITLE", "text"], 2: ["372 SULLIVAN AND LUCAS", "text"], 3: ["THE KIRTLANDIAN 373", "text"],
             4: ["374 SULLIVAN AND LUCAS", "text"], 5: ["a plate", "12"], 6: ["04", "text"], 7: ["text", "377"]}
    monkeypatch.setattr(printed, "edge_lines", lambda key: pages)
    printed.offsets.cache_clear()
    assert printed.printed_page("k", 3)["printed"] == "373" and printed.printed_page("k", 3)["how"] == "printed on the page"
    five = printed.printed_page("k", 5)
    assert five["printed"] == "375" and "both sides" in five["how"]
    assert printed.printed_page("k", 6)["printed"] == "376"          # "04" is a misread, not page 4
    assert printed.printed_page("k", 1)["printed"] == "371" and "after it only" in printed.printed_page("k", 1)["how"]
    printed.offsets.cache_clear()
