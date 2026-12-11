"""Which stored extractions cite a given paper (`corpus extract cited-by`).

A statement carries the works it cites in the fields its question names:
`reference_fields` (the entry copied from the citing paper's reference list)
and `citation_fields` (the citation as printed in the sentence). Nothing is
resolved when an extraction is stored: each entry is tested against the
asked-for paper when the question is put, so a paper added yesterday is found
in extractions made last month.

Three grades, never mixed:

  matches      the entry names the paper by a test the citation matcher
               accepts (DOI, title, similar title, author-year-pages, title
               words contained);
  near_misses  a similar title under the acceptance threshold, or the entry's
               first author and year are the paper's and no title test passed;
  weak         no entry at all, only a citation as printed ("Bauer (1916)")
               whose surname and year are the paper's first author and year.
"""
from __future__ import annotations

import re

from corpus import cite_match, extract
from corpus.io import read_json

# Questions written before citation_fields existed (ages, to version 3).
LEGACY_CITATION_FIELDS = ("citations_in_sentence", "citations_in_adjacent_sentence")
KEY = re.compile(r"^(.*?)(\d{4})[a-z]?$")
WORD = re.compile(r"[^\W\d_][\w'’\-]*")


def target(key: str, manifest: dict) -> dict:
    """What the paper is matched by: its citation, where that came from, and
    the matcher's tables for this one paper."""
    entry = manifest.get(key)
    if entry is None:
        return {"key": key, "problem": "not in the manifest"}
    citation = entry.get("citation") or {}
    index = cite_match.build_index({key: entry})
    acquired_for = ((entry.get("acquisition") or {}).get("acquired_for") or "").strip()
    if cite_match.norm(citation.get("title") or ""):
        source, title = "manifest", citation["title"]
    elif index["titles"]:
        from_markdown = cite_match._markdown_titles(extract.ROOT, key)
        source = "markdown" if from_markdown else "acquisition note"
        title = from_markdown[0] if from_markdown else acquired_for
    else:
        source, title = None, None
    authors = [a.split(",")[0].strip() for a in (citation.get("author") or "").split(";") if a.strip()]
    in_key = KEY.match(key)
    surname = cite_match.norm(authors[0]) if authors else (
        cite_match.first_surname(acquired_for) or (cite_match.norm(in_key.group(1)) if in_key else ""))
    year = str(entry.get("year") or citation.get("year") or (in_key.group(2) if in_key else ""))[:4]
    out = {"key": key, "citation": {"author": citation.get("author"), "year": year or None, "title": title},
           "citation_from": source, "index": index, "surname": surname, "year": year}
    if source is None and not index["by_doi"]:
        out["no_title"] = ("the manifest has no title for this key and its markdown has no title heading: "
                           "only author-and-year matches are possible")
    return out


def by_entry(entry: str, paper: dict) -> dict | None:
    """How a reference-list entry names the paper: {"grade", "test", "score"}."""
    rows = cite_match.candidates(entry, paper["index"])
    if rows:
        row = rows[0]
        return {"grade": "matches" if row["accepted"] else "near_misses", "test": row["test"], "score": row["score"]}
    if paper["surname"] and paper["year"] and cite_match.first_surname(entry) == paper["surname"] \
            and paper["year"] in cite_match.years_in(entry):
        return {"grade": "near_misses", "test": "first author and year, no title test passed", "score": None}
    return None


def by_citation(printed: str, paper: dict) -> bool:
    """Whether a citation as printed gives the paper's first author and year."""
    if not (paper["surname"] and paper["year"]):
        return False
    for piece in re.split(r";", printed):
        if paper["year"] in cite_match.years_in(piece) and \
                paper["surname"] in {cite_match.norm(word) for word in WORD.findall(piece)}:
            return True
    return False


def strings(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str) and v.strip()]
    return []


def works(statement: dict, question: dict) -> list[dict]:
    """The works a statement cites: [{"citation_as_printed", "reference_entry", "entry_verbatim"}]."""
    out = []
    references = extract.work_paths(question, "reference_fields")
    citations = extract.work_paths(question, "citation_fields")
    covered = set()
    for list_name, inner, field in references:
        if list_name != statement.get("list"):
            continue
        printed_field = next((f for name, i, f in citations if (name, i) == (list_name, inner)), None)
        covered.add((list_name, inner))
        items = [statement] if inner is None else [w for w in statement.get(inner) or [] if isinstance(w, dict)]
        for item in items:
            entry = item.get(field) if isinstance(item.get(field), str) and item[field].strip() else None
            printed = strings(item.get(printed_field)) if printed_field else []
            if entry or printed:
                out.append({"citation_as_printed": "; ".join(printed) or None, "reference_entry": entry,
                            "entry_verbatim": (item.get("entry_check") or {}).get("found") if entry else None})
    for list_name, inner, field in citations:
        if list_name != statement.get("list") or (list_name, inner) in covered:
            continue
        items = [statement] if inner is None else [w for w in statement.get(inner) or [] if isinstance(w, dict)]
        out += [{"citation_as_printed": text, "reference_entry": None, "entry_verbatim": None}
                for item in items for text in strings(item.get(field))]
    if not references and not citations:
        out += [{"citation_as_printed": text, "reference_entry": None, "entry_verbatim": None}
                for field in LEGACY_CITATION_FIELDS for text in strings(statement.get(field))]
    return out


def cited_by(keys: list[str], manifest: dict, *, question: str | None = None,
             all_statuses: bool = False) -> dict:
    papers = {key: target(key, manifest) for key in keys}
    out = {key: {"key": key, "citation": paper.get("citation"), "citation_from": paper.get("citation_from"),
                 "subjects": {}, "counts": {"matches": 0, "near_misses": 0, "weak": 0}}
           for key, paper in papers.items() if "problem" not in paper}
    for key, paper in papers.items():
        if "no_title" in paper:
            out[key]["no_title"] = paper["no_title"]
    known = extract.latest()
    searched = without_entries = 0
    folders = sorted(extract.DIR.glob("*/*/result.json")) if extract.DIR.is_dir() else []
    for path in folders:
        folder = path.parent
        request = read_json(folder / "request.json", None) or {}
        ident = request.get("identity") or {}
        if not ident or (question and ident.get("question") != question):
            continue
        state = extract.status(folder, known=known)
        if state["status"] != "current" and not (all_statuses and state["status"] in ("stale", "superseded")):
            continue
        searched += 1
        has_entry = False
        asked = request.get("question") or {}
        for statement in (read_json(path, None) or {}).get("statements", []):
            if statement.get("status") == "struck":
                continue
            for work in works(statement, asked):
                has_entry = has_entry or bool(work["reference_entry"])
                for key, paper in papers.items():
                    if "problem" in paper or key == ident["key"]:
                        continue
                    if work["reference_entry"]:
                        how = by_entry(work["reference_entry"], paper)
                    elif work["citation_as_printed"] and by_citation(work["citation_as_printed"], paper):
                        how = {"grade": "weak", "test": "author and year", "score": None}
                    else:
                        how = None
                    if how is None:
                        continue
                    grade = how.pop("grade")
                    row = {"citing": ident["key"], "id": folder.name, "depth": extract.depth_of(folder),
                           "statement": statement.get("n"), "list": statement.get("list"), **work, **how}
                    if all_statuses:
                        row["status"] = state["status"]
                    subject = out[key]["subjects"].setdefault(
                        f"{ident['question']}/{ident['subject']}", {"matches": [], "near_misses": [], "weak": []})
                    subject[grade].append(row)
                    out[key]["counts"][grade] += 1
        without_entries += not has_entry
    return {"papers": list(out.values()),
            "cannot_match": [{"key": key, "reason": paper["problem"]} for key, paper in papers.items()
                             if "problem" in paper],
            "extractions_searched": searched, "extractions_without_entries": without_entries}


