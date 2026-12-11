"""Stored extractions: what a model reported from reading one paper whole.

    extractions/latest.json        newest question version and subject content seen
    extractions/{key}/index.md     a table of the paper's extractions, for people
    extractions/{key}/struck.json  struck quotes, by question and subject
    extractions/{key}/{id}/request.json, runs/N.json, result.json

An extraction is one or more reads of the same paper with the same question,
subject, context and page images. Its ID is {question}.{subject slug}.{date},
with a letter for a second one on the same day. The paper's text is not
copied: request.json holds each file's SHA-256 and the SHA-256 of its folded
text (corpus.quotes.fold), and the extraction is stale once the folded text
differs, so a repair that changes only markup, dashes or accents leaves it
current. It is also stale when a newer version of the question, or other
content for the same subject, has been supplied since.

The corpus runs a question without knowing what it means. The question file
(JSON) gives: name, version, system, prompt, schema, quote_fields (paths
"list[].field" of verbatim quotes), page_field, and optionally image_field
(true on a statement read from a page image: exempt from the quote check),
figure_field, image_note_field (a top-level list in which a figure read says what
each attached page shows; kept with the figure read even when the page gives
no statement), union_fields and context_intro. The prompt's tokens are
{{subject.FIELD}}, {{context}}, {{page_marker}} and {{paper}}.
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from corpus import literature, quotes, reader
from corpus.config import ROOT
from corpus.pages import MARKER
from corpus.io import atomic_write_json, atomic_write_text, read_json

DIR = ROOT / "extractions"
MANIFEST = ROOT / "manifest.json"
TOKEN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
QUOTE_PATH = re.compile(r"^([A-Za-z_][\w]*)\[\]\.([A-Za-z_][\w]*)$")
# A reference or citation field: on the statement ("statements[].reference_entry")
# or on the items of a list inside it ("statements[].cited_works[].reference_entry").
WORK_PATH = re.compile(r"^([A-Za-z_]\w*)\[\]\.(?:([A-Za-z_]\w*)\[\]\.)?([A-Za-z_]\w*)$")
SHARED_READS = 0.80            # below this share of statements in common, read once more
MAX_READS = 3
SAME_QUOTE = 0.80              # share of the shorter quote's word 5-grams found in the longer
MIN_CONTAINED = 25             # folded characters: a shorter quote inside a longer one is the same
# The two depths a paper is read at. full: cited papers, defining papers and
# the originals they cite. tail: every other paper that prints the subject's
# name outside its reference list (one low-effort read found as many of a
# unit's ages as one high-effort read in the data repository's test).
DEPTHS = {"full": {"model": reader.MODEL, "effort": reader.EFFORT, "reads": 2},
          "tail": {"model": reader.MODEL, "effort": "low", "reads": 1}}
RANK = {"tail": 1, "full": 2}


class Problem(Exception):
    """A request that cannot be run or found; the message is for the caller."""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(data) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def now() -> str:
    """Local time with its offset, so the date agrees with the date in an ID."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def store(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, data, indent=1, sort_keys=False, ensure_ascii=False)


@contextmanager
def locked():
    """One writer at a time for IDs, latest.json, struck.json and index.md."""
    DIR.mkdir(parents=True, exist_ok=True)
    with open(DIR / ".lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# ---------------------------------------------------------------- the request

def load_question(path: str | Path) -> dict:
    question = read_json(Path(path))
    if not isinstance(question, dict):
        raise Problem(f"{path}: not a JSON object")
    for field in ("name", "version", "system", "prompt", "schema", "quote_fields", "page_field"):
        if field not in question:
            raise Problem(f"{path}: the question file lacks {field!r}")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", str(question["name"])):
        raise Problem(f"{path}: name must be lower-case letters, digits and hyphens")
    if not isinstance(question["version"], int):
        raise Problem(f"{path}: version must be a whole number")
    for item in question["quote_fields"]:
        if not QUOTE_PATH.match(item):
            raise Problem(f"{path}: quote field {item!r} is not of the form list[].field")
    for name in ("reference_fields", "citation_fields"):
        for item in question.get(name) or []:
            if not WORK_PATH.match(item):
                raise Problem(f"{path}: {name} entry {item!r} is not of the form list[].field "
                              "or list[].inner[].field")
    for token in TOKEN.findall(question["prompt"]):
        if token not in ("context", "page_marker", "paper") and not token.startswith("subject."):
            raise Problem(f"{path}: unknown token {{{{{token}}}}} in the prompt")
    if "{{paper}}" not in re.sub(r"\{\{\s*paper\s*\}\}", "{{paper}}", question["prompt"]):
        raise Problem(f"{path}: the prompt has no {{{{paper}}}} token")
    return question


def load_subject(path: str | Path) -> dict:
    subject = read_json(Path(path))
    if not isinstance(subject, dict) or not isinstance(subject.get("slug"), str):
        raise Problem(f"{path}: a subject is a JSON object with a \"slug\"")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", subject["slug"]):
        raise Problem(f"{path}: slug must be lower-case letters, digits and hyphens")
    for name, value in subject.items():
        if not (isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))):
            raise Problem(f"{path}: subject field {name!r} must be a string or a list of strings")
    return subject


def load_context(path: str | Path | None) -> list[str]:
    if not path:
        return []
    lines = read_json(Path(path))
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise Problem(f"{path}: a context file is a JSON array of strings")
    return [line.strip() for line in lines if line.strip()]


def render(question: dict, subject: dict, context: list[str]) -> str:
    """The prompt with every token but {{paper}} filled in."""
    if context and not question.get("context_intro"):
        raise Problem("context was given, but the question file has no context_intro")
    block = ""
    if context:
        block = question["context_intro"].rstrip() + "\n" + "".join(f"- {line}\n" for line in context)

    def fill(match: re.Match) -> str:
        token = match.group(1)
        if token == "paper":
            return "{{paper}}"
        if token == "context":
            return block
        if token == "page_marker":
            return reader.PAGE_MARKER_FORM
        field = token[len("subject."):]
        if field not in subject:
            raise Problem(f"the prompt asks for subject field {field!r}, which the subject lacks")
        value = subject[field]
        if isinstance(value, list):
            return "; ".join(value) if value else "none recorded"
        return value or "none recorded"

    return TOKEN.sub(fill, question["prompt"])


def paper_files(key: str) -> list[dict]:
    """Each file of the paper with its hashes; raises if the paper has no text."""
    paths = quotes.paper_paths(key)
    files = []
    for label, path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        files.append({"label": label, "path": str(path.relative_to(ROOT)), "characters": len(text),
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                      "folded_sha256": quotes.folded_hash(text)})
    if not files or not any(f["characters"] for f in files):
        raise Problem(f"{key}: no markdown held under this key")
    return files


def unresolved_table_pages(key: str) -> list[int]:
    """PDF pages of the paper whose tables are known to be wrongly converted
    and could not be repaired (the manifest's
    conversion.table_pages_unresolved, set by `corpus repair table-pages`).
    A statement quoted from a table on such a page checks verbatim against
    text that may not be what the page prints."""
    entry = (read_json(MANIFEST, None) or {}).get(key) or {}
    return sorted((entry.get("conversion") or {}).get("table_pages_unresolved") or [])


def chapters_of(key: str) -> list[dict]:
    """The chapters of a book that is held chapter by chapter: the manifest
    entry's "chapters", each {"key", "chapter", "title", "pages"}. Such a book
    is read through its chapters, which name their own authors; its own
    markdown holds only what is not in a chapter (front matter, the shared
    reference list, indexes)."""
    return ((read_json(MANIFEST, None) or {}).get(key) or {}).get("chapters") or []


def book_references(key: str, question: dict) -> dict | None:
    """For a chapter of a book that keeps one reference list for all its
    chapters: the entries of that list the chapter cites (literature.block),
    with "book". None for any other paper, and for a question whose prompt
    does not name the block's heading: a reader that has not been told what
    the block is would quote statements from it.

    The book's manifest entry gives the list's place in the book's markdown:
    "reference_list": {"from_page": N, "to_page": M} (PDF pages).
    """
    if literature.HEADING not in question.get("prompt", "") + question.get("prompt_template", ""):
        return None
    for book, entry in (read_json(MANIFEST, None) or {}).items():
        where = entry.get("reference_list")
        if not where or key not in [c["key"] for c in entry.get("chapters") or []]:
            continue
        paths = dict(quotes.paper_paths(book))
        if "text" not in paths:
            return None
        text = paths["text"].read_text(encoding="utf-8", errors="replace")
        marks = [(m.start(), int(m.group(1))) for m in MARKER.finditer(text)]
        start = next((at for at, page in marks if page >= where["from_page"]), None)
        if start is None:
            return None
        end = next((at for at, page in marks if page > where["to_page"]), len(text))
        chapter = "\n\n".join(path.read_text(encoding="utf-8", errors="replace")
                              for _, path in quotes.paper_paths(key))
        return {"book": book, **literature.block(chapter, text[start:end])}
    return None


def paper_text(key: str, question: dict | None = None) -> str:
    """The paper as the reader gets it: the markdown as it is on disk, for a
    translated paper the translation, a separator line, then the original,
    and for a chapter of a book with one shared reference list (when the
    question's prompt names the block) the entries the chapter cites."""
    texts = [path.read_text(encoding="utf-8", errors="replace") for _, path in quotes.paper_paths(key)]
    text = reader.ORIGINAL_SEPARATOR.join(texts)
    references = book_references(key, question) if question else None
    return text + "\n\n" + references["text"] if references else text


# A paper longer than this (characters, translation and original together)
# does not fit one read: huene1932a, 2.24 million characters, came to 1.05
# million tokens against a window of one million. It is read in parts cut
# at page markers, each at most PART_CHARACTERS.
WHOLE_CHARACTERS, PART_CHARACTERS = 1_700_000, 1_100_000


def paper_parts(key: str, question: dict | None = None) -> list[dict] | None:
    """None for a paper that fits one read. Otherwise the paper cut into
    parts at its page markers: [{"pages": [first, last], "characters", "text"}].
    A part of a translated paper is those pages of the translation, the
    separator, then the same pages of the original, as a whole read has
    them. The text before the first marker goes with the first part."""
    from corpus.pages import MARKER, segments
    whole = paper_text(key, question)
    if len(whole) <= WHOLE_CHARACTERS:
        return None
    files = []
    for _, path in quotes.paper_paths(key):
        pages: dict[int, str] = {}
        page = 0
        for opener, body in segments(path.read_text(encoding="utf-8", errors="replace")):
            m = MARKER.match(opener) if opener else None
            page = int(m.group(1)) if m else page
            pages[page] = (pages.get(page, "") + "\n\n" if page in pages else "") + (opener + "\n\n" if opener else "") + body
        files.append(pages)
    numbers = sorted(set().union(*files))
    if len([n for n in numbers if n]) < 2:
        raise Problem(f"{key}: {len(whole):,} characters do not fit one read and the text has no page markers to cut it at")
    size = {n: sum(len(f.get(n, "")) for f in files) for n in numbers}
    count = -(-sum(size.values()) // PART_CHARACTERS)
    target = sum(size.values()) / count                 # even parts, not full ones and a remnant
    groups, current, held = [], [], 0
    for n in numbers:
        if current and held + size[n] > PART_CHARACTERS or (current and held >= target and len(groups) < count - 1):
            groups.append(current)
            current, held = [], 0
        current.append(n)
        held += size[n]
    groups.append(current)
    references = book_references(key, question) if question else None
    parts = []
    for group in groups:
        text = reader.ORIGINAL_SEPARATOR.join("\n\n".join(f[n] for n in group if n in f) for f in files)
        if references:
            text += "\n\n" + references["text"]
        printed = [n for n in group if n]
        parts.append({"pages": [printed[0], printed[-1]], "characters": len(text), "text": text})
    for number, part in enumerate(parts, 1):
        part["text"] = (f"[This paper is too long for one read. This is part {number} of {len(parts)}: PDF pages "
                        f"{part['pages'][0]}-{part['pages'][1]}. The other parts are read separately; report only what "
                        "these pages print.]\n\n" + part["text"])
    return parts


def merge_part_answers(answers: list[dict]) -> dict:
    """One answer from the answers to a paper's parts: lists joined in page
    order (equal strings once), a true flag from any part, other values from
    the first part that gives one."""
    merged: dict = {}
    for answer in answers:
        for name, value in (answer or {}).items():
            if isinstance(value, list):
                have = merged.setdefault(name, [])
                have += [v for v in value if not (isinstance(v, str) and v in have)]
            elif isinstance(value, bool):
                merged[name] = merged.get(name, False) or value
            elif merged.get(name) in (None, ""):
                merged[name] = value
    return merged


def identity(key: str, question: dict, subject: dict, context: list[str]) -> dict:
    """What makes two requests the same extraction. Page images are not part
    of it: a figure read is attached to the text extraction ("pages" is kept,
    empty, for extractions stored before that)."""
    return {"key": key, "question": question["name"], "version": question["version"],
            "subject": subject["slug"], "subject_sha256": sha(canonical(subject)),
            "context_sha256": sha(canonical(context)) if context else None, "pages": []}


# ---------------------------------------------------------------- status

def extraction_folders(key: str) -> list[Path]:
    folder = DIR / key
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if (p / "request.json").is_file())


def latest() -> dict:
    """The newest question version, subject content and context that any run
    has been given: what older extractions are stale against."""
    known = read_json(DIR / "latest.json", None) or {}
    for name in ("questions", "subjects", "contexts"):
        known.setdefault(name, {})
    return known


def siblings(folder: Path) -> list[tuple[str, Path, dict]]:
    """Every extraction of the same paper, question and subject, this one
    included, oldest first: (created, folder, identity)."""
    mine = (read_json(folder / "request.json", {}) or {}).get("identity") or {}
    out = []
    for other in extraction_folders(folder.parent.name):
        request = read_json(other / "request.json", {}) or {}
        ident = request.get("identity") or {}
        if (ident.get("question"), ident.get("subject")) == (mine.get("question"), mine.get("subject")):
            out.append((str(request.get("created", "")), other, ident))
    return sorted(out, key=lambda row: (row[0], row[1].name))


def usable(folder: Path) -> bool:
    """Complete and not evicted: an extraction that can supersede others."""
    return (folder / "result.json").is_file() and not (folder / "evicted.json").is_file()


NOT_GIVEN = object()
BOOK_REFERENCES = "book references"
NO_CONTEXT = "the subject now has context; this read was made without any"


RUNNING = "running.json"                     # {"pid", "started"}, present while a run makes this extraction's reads


def alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    return True


def status(folder: Path, *, known: dict | None = None, subject: dict | None = None,
           context=NOT_GIVEN) -> dict:
    """{"status": evicted | running | incomplete | superseded | stale | current, "reason", "date"} as of now.

    "running": no result yet and the run making the reads is alive (it
    leaves running.json in the folder while it works). "incomplete": no
    result and no such run, so the same request should be run again.

    One extraction is current for a paper, question and subject: the newest
    complete one that is not evicted. An earlier one (made under other
    context, say) is superseded by it, whatever else is true of either; when
    the newest is evicted, the one before it is current again.

    `subject`, when given, is the subject content the caller now holds: an
    extraction made with other content for the same slug is stale. So is one
    made under other context than the subject's context now (`context`, a
    list of lines, when given; else the context of the latest run for the
    subject): any change to the context makes every extraction of the
    subject stale, for every paper.
    """
    request = read_json(folder / "request.json", {})
    result = read_json(folder / "result.json", None)
    evicted = read_json(folder / "evicted.json", None)
    if evicted:
        return {"status": "evicted", "reason": evicted["reason"], "date": evicted["date"]}
    if result is None:
        running = read_json(folder / RUNNING, None)
        if running and alive(running.get("pid")):
            return {"status": "running", "reason": f"its reads are being made now (started {running.get('started')}): "
                                                   "wait for that run, do not run it again"}
        return {"status": "incomplete", "reason": "the reads did not all finish; run the same request again"}
    ident = request["identity"]
    known = known or latest()
    slot = f"{ident['question']}/{ident['subject']}"
    if context is not NOT_GIVEN:
        now_context = sha(canonical(context)) if context else None
    else:
        now_context = known["contexts"].get(slot, NOT_GIVEN)
    family = siblings(folder)
    # Only an extraction made under the subject's context as it is now can
    # replace another: a one-off read without context does not unseat the
    # with-context extraction it was made after.
    later = [other for _, other, theirs in family[[f for _, f, _ in family].index(folder) + 1:]
             if usable(other) and (now_context is NOT_GIVEN or theirs.get("context_sha256") == now_context)]
    if later:
        return {"status": "superseded", "reason": f"replaced by {later[-1].name}", "by": later[-1].name}
    if now_context is NOT_GIVEN:
        now_context = ident.get("context_sha256")
    reasons = []
    newest = known["questions"].get(ident["question"], ident["version"])
    if newest > ident["version"]:
        reasons.append(f"question {ident['question']} is now version {newest}; this read used {ident['version']}")
    wanted = sha(canonical(subject)) if subject else known["subjects"].get(f"{ident['question']}/{ident['subject']}")
    if wanted and wanted != ident["subject_sha256"]:
        reasons.append("the subject's content has changed since this read")
    if now_context != ident.get("context_sha256"):
        reasons.append("the subject's context has changed since this read" if ident.get("context_sha256")
                       else NO_CONTEXT)
    markup_only = False
    for recorded in request["files"]:
        path = ROOT / recorded["path"]
        if not path.is_file():
            reasons.append(f"{recorded['path']} is gone")
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() == recorded["sha256"]:
            continue
        if quotes.folded_hash(path.read_text(encoding="utf-8", errors="replace")) == recorded["folded_sha256"]:
            markup_only = True
        else:
            reasons.append(f"the text of {recorded['path']} has changed since this read")
    now_files = [str(p.relative_to(ROOT)) for _, p in quotes.paper_paths(ident["key"])]
    if sorted(now_files) != sorted(f["path"] for f in request["files"]) and not any("is gone" in r for r in reasons):
        reasons.append("the paper's files have changed (a translation was added or removed)")
    if reasons:
        stored = result.get("status") == "stale" and result.get("date")
        return {"status": "stale", "reason": "; ".join(reasons), "date": stored or date.today().isoformat()}
    out = {"status": "current"}
    last = family[-1]
    if last[1] != folder:                       # a newer request exists but is evicted or unfinished
        if last[2].get("context_sha256") != ident.get("context_sha256"):
            out["context_differs_from_latest_request"] = True
        if last[2].get("version") != ident.get("version"):
            out["question_version_differs_from_latest_request"] = True
    if markup_only:
        out["note"] = "markup, dashes, accents or spacing changed since the read; the folded text is the same"
    return out


def record_status(folder: Path, state: dict) -> None:
    """Keep result.json's stored status in step with the one just computed."""
    result = read_json(folder / "result.json", None)
    if result is None:
        return
    stored = {k: result.get(k) for k in ("status", "reason", "date")}
    wanted = {k: state.get(k) for k in ("status", "reason", "date")}
    if stored != wanted:
        result.update(wanted)
        store(folder / "result.json", result)
        write_index(folder.parent.name)


def still_verbatim(folder: Path) -> dict:
    """How many of a stale extraction's quotes are still in the paper."""
    result = read_json(folder / "result.json", {})
    parts = quotes.paper_parts(folder.parent.name)
    rows = [s for s in result.get("statements", []) if not s.get("from_image")]
    return {"quotes": len(rows), "still_verbatim": sum(quotes.check(parts, s["quote"])["found"] for s in rows)}


# ---------------------------------------------------------------- combining reads

def words(text: str) -> list[str]:
    flat = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", flat.lower())


def grams(text: str) -> set[tuple[str, ...]]:
    w = words(text)
    return {tuple(w[i:i + 5]) for i in range(len(w) - 4)}


class Quote:
    def __init__(self, text: str):
        self.text = text
        self.folded = quotes.folded(text)
        self.grams = grams(text)

    def same(self, other: "Quote") -> str | None:
        """How two quotes are the same statement: "equal", "contained" (one
        holds the other) or "overlap" (they share most of their text); None
        when they are not."""
        short, long = sorted((self, other), key=lambda q: len(q.folded))
        if not short.folded:
            return None
        if short.folded == long.folded:
            return "equal"
        if len(short.folded) >= MIN_CONTAINED and short.folded in long.folded:
            return "contained"
        if short.grams and len(short.grams & long.grams) / len(short.grams) >= SAME_QUOTE:
            return "overlap"
        return None


def home_for(clusters: list[dict], list_name: str, read_number: int, quote: Quote, page) -> dict | None:
    """The cluster a read's statement belongs to, or None for a new one.

    An equal quote always joins. A contained or overlapping one joins only a
    cluster that has no statement from the same read (a read does not report
    one statement twice: two similar lines in one read, such as specimen
    lists differing in a number, are two statements), and an overlapping one
    only when both reads put it on the same page.
    """
    mine = [c for c in clusters if c["list"] == list_name]
    for cluster in mine:
        if any(quote.same(m["quote"]) == "equal" for m in cluster["members"]):
            return cluster
    for wanted in ("contained", "overlap"):
        for cluster in mine:
            if any(m["read"] == read_number for m in cluster["members"]):
                continue
            for member in cluster["members"]:
                if quote.same(member["quote"]) == wanted and (wanted == "contained" or page == member["page"]):
                    return cluster
    return None


def work_paths(question: dict, name: str) -> list[tuple[str, str | None, str]]:
    """(statement list, inner list or None, field) for each path the question
    names under reference_fields or citation_fields."""
    return [WORK_PATH.match(path).groups() for path in question.get(name) or []]


def entry_check(parts: list[quotes.Part], entry: str) -> dict:
    """Whether a reference-list entry a reader copied is verbatim in the paper
    (or in the block of the book's entries sent with a chapter)."""
    found = quotes.check(parts, entry)
    out = {"found": found["found"], "page": found["page"]}
    if found["in"] == BOOK_REFERENCES:
        out["in"] = BOOK_REFERENCES
    return out


def merge_works(members: list[dict], inner: str, field: str, parts: list[quotes.Part]) -> list[dict]:
    """The reads' cited works as one list: two copies of the same entry
    (the same after folding) are one work, the verbatim copy kept, else the
    longer. A work with no entry is kept once per distinct content."""
    kept: dict[str, dict] = {}
    for member in members:
        for work in member["item"].get(inner) or []:
            if not isinstance(work, dict):
                continue
            entry = work.get(field)
            work = dict(work)
            if isinstance(entry, str) and entry.strip():
                mark = "entry:" + quotes.folded(entry)
                work["entry_check"] = entry_check(parts, entry)
            else:
                mark = "none:" + quotes.folded(canonical(work))
            before = kept.get(mark)
            rank = lambda w: ((w.get("entry_check") or {}).get("found", False), len(w.get(field) or ""))  # noqa: E731
            if before is None or rank(work) > rank(before):
                kept[mark] = work
    return list(kept.values())


def combine(question: dict, answers: dict[int, dict], parts: list[quotes.Part],
            struck: list[dict], entry_parts: list[quotes.Part] | None = None) -> dict:
    """The reads' answers as one result: statements matched by their quotes.

    Quotes are checked against `parts`, the paper itself. Reference entries
    are checked against `entry_parts` when given: the paper and the block of
    its book's entries, which a statement may never be quoted from."""
    entry_parts = parts if entry_parts is None else entry_parts
    paths = [QUOTE_PATH.match(p).groups() for p in question["quote_fields"]]
    page_field = question["page_field"].split(".")[-1]
    image_field = (question.get("image_field") or "").split(".")[-1] or None
    union_fields = [f.split(".")[-1] for f in question.get("union_fields") or []]
    struck_quotes = [(Quote(row["quote"]), row) for row in struck]

    clusters: list[dict] = []
    for list_name, field in paths:
        for read_number in sorted(answers):
            for item in answers[read_number].get(list_name) or []:
                if not isinstance(item, dict) or not isinstance(item.get(field), str):
                    continue
                quote = Quote(item[field])
                home = home_for(clusters, list_name, read_number, quote, item.get(page_field))
                if home is None:
                    home = {"list": list_name, "field": field, "members": []}
                    clusters.append(home)
                home["members"].append({"read": read_number, "item": item, "quote": quote,
                                        "page": item.get(page_field)})

    statements = []
    for number, cluster in enumerate(clusters, 1):
        field = cluster["field"]
        for member in cluster["members"]:
            exempt = bool(image_field and member["item"].get(image_field))
            member["exempt"] = exempt
            member["check"] = None if exempt else quotes.check(parts, member["quote"].text)
        # The version kept: a verbatim one first, then the longest, then the earliest read.
        best = min(cluster["members"], key=lambda m: (
            not (m["exempt"] or m["check"]["found"]), -len(m["quote"].folded), m["read"]))
        statement = {"n": number, "list": cluster["list"],
                     "reads": sorted({m["read"] for m in cluster["members"]}), "taken_from_read": best["read"]}
        statement.update(best["item"])
        for name in union_fields:
            if isinstance(best["item"].get(name), list):
                merged = []
                for member in cluster["members"]:
                    merged += [v for v in member["item"].get(name) or [] if v not in merged]
                statement[name] = merged
        for list_name, inner, entry_field in work_paths(question, "reference_fields"):
            if list_name != cluster["list"]:
                continue
            if inner is None:
                entry = next((m["item"][entry_field] for m in [best] + cluster["members"]
                              if isinstance(m["item"].get(entry_field), str) and m["item"][entry_field].strip()), None)
                if entry:
                    statement[entry_field] = entry
                    statement["entry_check"] = entry_check(entry_parts, entry)
            elif isinstance(best["item"].get(inner), list):
                among = cluster["members"] if inner in union_fields else [best]
                statement[inner] = merge_works(among, inner, entry_field, entry_parts)
        statement["quote"] = best["item"][field]
        if best["exempt"]:
            statement["from_image"] = True
            statement["quote_check"] = {"found": None, "note": "from image"}
            statement["page"] = best["item"].get(page_field)
        else:
            found = dict(best["check"])
            found.pop("span")
            statement["quote_check"] = found
            statement["page"] = found["page"] if found["found"] else None
            statement["page_reported"] = best["item"].get(page_field)
        statement["status"] = "current"
        for candidate, row in struck_quotes:
            if any(candidate.same(m["quote"]) for m in cluster["members"]):
                statement["status"] = "struck"
                statement["reason"] = row["reason"]
                statement["struck_in"] = row.get("id")
                statement["date"] = row.get("date")
                break
        statements.append(statement)

    # The same sentence in two lists stays in both, each naming the other.
    for a in clusters:
        for b in clusters:
            if a is not b and a["list"] != b["list"] and any(
                    m.same(n) in ("equal", "contained")
                    for m in (x["quote"] for x in a["members"]) for n in (y["quote"] for y in b["members"])):
                statements[clusters.index(a)].setdefault("also_n", []).append(clusters.index(b) + 1)

    quote_lists = {name for name, _ in paths}
    fields, disagreements = {}, {}
    names = list(dict.fromkeys(name for answer in answers.values() for name in answer))
    for name in names:
        if name in quote_lists:
            continue
        values = {n: answers[n].get(name) for n in sorted(answers) if name in answers[n]}
        first = next(iter(values.values()))
        if isinstance(first, list):
            merged, seen = [], {}
            for value in values.values():
                for entry in value or []:
                    mark = quotes.folded(entry) if isinstance(entry, str) else canonical(entry)
                    if name == question.get("figure_field") and isinstance(entry, str):
                        mark = figure_label(entry) or mark
                    if mark not in seen:
                        seen[mark] = len(merged)
                        merged.append(entry)
                    elif isinstance(entry, str) and len(entry) > len(merged[seen[mark]]):
                        merged[seen[mark]] = entry          # the same figure from another read: keep the fuller note
            fields[name] = merged
        else:
            fields[name] = first
            if any(value != first for value in values.values()):
                disagreements[name] = {str(n): value for n, value in values.items()}
    return {"statements": statements, "fields": fields, "disagreements": disagreements}


FIGURE_LABEL = re.compile(r"^\W*(fig(?:ure|s)?|plate|pl|table|map|chart)\.?\s*([ivxlc]+|\d+[a-z]?)\b", re.I)


def figure_label(note: str) -> str | None:
    """"figure 2" for a note that opens "Figure 2 (page 36): ..." or "Fig. 2,
    differences in naming ...": two reads describe one figure in different
    words, and the label is what says they are the same."""
    m = FIGURE_LABEL.match(note)
    if not m:
        return None
    kind = {"fig": "figure", "figs": "figure", "pl": "plate"}.get(m.group(1).lower(), m.group(1).lower())
    return f"{kind} {m.group(2).lower()}"


def shared(question: dict, answers: dict[int, dict]) -> float:
    """Statements found by more than one read, as a share of all statements."""
    plain = combine({**question, "image_field": None}, answers, [], [])["statements"]
    return sum(len(s["reads"]) > 1 for s in plain) / len(plain) if plain else 1.0


# ---------------------------------------------------------------- running

def find_existing(key: str, ident: dict) -> list[Path]:
    return [f for f in extraction_folders(key) if read_json(f / "request.json", {}).get("identity") == ident]


def new_id(key: str, question: dict, subject: dict) -> str:
    stem = f"{question['name']}.{subject['slug']}.{date.today().isoformat()}"
    taken = {f.name for f in (DIR / key).iterdir()} if (DIR / key).is_dir() else set()
    for suffix in [""] + list("bcdefghijklmnopqrstuvwxyz"):
        if stem + suffix not in taken:
            return stem + suffix
    raise Problem(f"{key}: too many extractions named {stem} today")


def depth_of(folder: Path) -> str:
    """full, tail or custom; extractions stored before depths existed were full."""
    return (read_json(folder / "request.json", {}).get("settings") or {}).get("depth", "full")


def run(key: str, question: dict, subject: dict, context: list[str], *, pages: list[int] | None = None,
        depth: str = "full", reads: int | None = None, again: bool = False, demote: bool = False,
        no_context: bool = False, model: str | None = None, effort: str | None = None,
        supplied: dict | None = None, image_only: bool = False) -> dict:
    """Run (or find, or finish) the extraction for one request.

    A request at a depth is answered, with no call, by the paper's current
    extraction for the same question version, subject and context when that
    one was made at the same or a greater depth. A full request on a paper
    read only at tail depth makes a new extraction, which supersedes the
    tail one. A tail request is refused when the paper's last extraction was
    full depth and is no longer current (after a context change, say), unless
    `demote`: it would leave a paper once read in full with a single
    low-effort read.

    A subject's context is the one last given to a run. A run without context
    for a subject that has one is refused unless `no_context`, and then
    leaves the recorded context alone: its extraction is a one-off, stale
    against that context from the start.

    With `pages`, one more read with those PDF pages attached as images adds
    its from-image statements to the text extraction. That read is given the
    paper's text too. With `image_only` the read is given the page images and
    no paper text, so what it reports is independent of the text reads; its
    statements are kept apart under the result's "image_only_reads", never
    among the extraction's statements.

    `model` or `effort` override the depth's settings (tests); the
    extraction is then recorded as depth "custom" and answers only the same
    custom request. `reads` overrides the number of reads without changing
    the recorded depth.

    Returns {"id", "ran": reads made now, "status", ...}. Raises Problem for a
    request that cannot be run and reader.ReadFailed when a read fails; the
    reads already finished stay on disk and the same call finishes the rest.
    """
    if depth not in DEPTHS:
        raise Problem(f"depth must be one of {', '.join(DEPTHS)}")
    base = DEPTHS[depth]
    custom = (model or base["model"], effort or base["effort"]) != (base["model"], base["effort"])
    settings = {"depth": "custom" if custom else depth, "model": model or base["model"],
                "effort": effort or base["effort"], "reads": reads or base["reads"]}
    pages = sorted(set(pages or []))
    chapters = chapters_of(key)
    if chapters:
        raise Problem(f"{key} is a book held as {len(chapters)} chapters under their own keys; read those: "
                      + ", ".join(f"{c['key']} ({c['title']}, pp. {c['pages']})" for c in chapters))
    if image_only and not pages:
        raise Problem("an image-only read needs pages")
    if pages and not question.get("image_field"):
        raise Problem("pages were given, but the question file names no image_field")
    files = paper_files(key)
    ident = identity(key, question, subject, context)
    prompt = render(question, subject, context)
    slot = f"{question['name']}/{subject['slug']}"
    with locked():
        known = latest()
        if not context and known["contexts"].get(slot) and not no_context:
            raise Problem(f"{subject['slug']} has a recorded context and none was given: pass --context FILE, "
                          "or --no-context for a one-off read without it (stale against that context)")
        known["questions"][question["name"]] = max(question["version"], known["questions"].get(question["name"], 0))
        known["subjects"][slot] = ident["subject_sha256"]
        if context:
            known["contexts"][slot] = ident["context_sha256"]
        store(DIR / "latest.json", known)

        def answers(candidate: Path) -> bool:
            """Was this extraction made at a depth that satisfies the request?"""
            made = (read_json(candidate / "request.json").get("settings") or {})
            if custom or made.get("depth", "full") == "custom":
                return (made.get("depth"), made.get("model"), made.get("effort")) == (
                    settings["depth"], settings["model"], settings["effort"])
            return RANK[made.get("depth", "full")] >= RANK[depth]

        folder, state = None, None
        for candidate in reversed(find_existing(key, ident)):
            state = status(candidate, known=known)
            recorded = read_json(candidate / "request.json")["files"]
            same_text = [f["folded_sha256"] for f in recorded] == [f["folded_sha256"] for f in files]
            if no_context and not again and answers(candidate) and same_text and \
                    state["status"] == "stale" and state["reason"] == NO_CONTEXT:
                folder = candidate                   # the same one-off read without context, already made
                break
            if state["status"] == "current" and not again and answers(candidate):
                folder = candidate
                break
            if state["status"] == "running" and same_text and depth_of(candidate) == settings["depth"]:
                raise Problem(f"{key}: {candidate.name} is being read by another run; wait for it")
            if state["status"] == "incomplete" and same_text and depth_of(candidate) == settings["depth"]:
                folder = candidate
                break
        if folder is None:
            state = None
            if depth == "tail" and not custom and not demote:
                made = [other for _, other, _ in siblings_of(key, ident) if usable(other)]
                if made and depth_of(made[-1]) == "full":
                    raise Problem(f"{key} was read at full depth ({made[-1].name}, no longer current): "
                                  "run it again at full depth, or pass --demote to replace it with a tail read")
            folder = DIR / key / new_id(key, question, subject)
            store(folder / "request.json", {
                "id": folder.name, "identity": ident, "created": now(),
                "question": {k: v for k, v in question.items() if k != "prompt"},
                "prompt": prompt, "prompt_template": question["prompt"],
                "subject": subject, "context": context, "files": files,
                "supplied": supplied or {}, "settings": settings})
            write_index(key)

    parts = paper_parts(key, question)
    full_prompt = prompt.replace("{{paper}}", paper_text(key, question)) if parts is None else None
    prompts = [prompt.replace("{{paper}}", part["text"]) for part in parts] if parts else [full_prompt]
    ran = 0
    if not (folder / "result.json").is_file():
        store(folder / RUNNING, {"pid": os.getpid(), "started": now()})
        try:
            ran = text_reads(folder, key, question, subject, context, prompts, settings["reads"],
                             settings["model"], settings["effort"],
                             cut=[{k: v for k, v in part.items() if k != "text"} for part in parts] if parts else None)
        finally:
            (folder / RUNNING).unlink(missing_ok=True)
    if pages and image_only:
        listed = ", ".join(map(str, pages))
        bare = prompt.replace("{{paper}}", f"[The paper's text is not supplied for this read. Only the attached images of "
                                           f"PDF page{'s' if len(pages) > 1 else ''} {listed} are supplied: report only "
                                           "what those images show.]")
        ran += figure_read(folder, key, question, subject, bare, pages, settings["model"], settings["effort"],
                           image_only=True)
    elif pages:
        if parts:                                    # the images go with the part of the text that holds those pages
            holding = [i for i, part in enumerate(parts) if all(part["pages"][0] <= p <= part["pages"][1] for p in pages)]
            if not holding:
                raise Problem(f"{key} is read in parts ({', '.join('pp. %d-%d' % tuple(p['pages']) for p in parts)}): "
                              "give pages that lie in one part")
            full_prompt = prompts[holding[0]]
        ran += figure_read(folder, key, question, subject, full_prompt, pages, settings["model"],
                           settings["effort"])
    return {"key": key, "id": folder.name, "ran": ran, **status(folder), "depth": depth_of(folder),
            **summary(read_json(folder / "result.json"))}


def siblings_of(key: str, ident: dict) -> list[tuple[str, Path, dict]]:
    """siblings() for a request that has no folder yet."""
    out = []
    for other in extraction_folders(key):
        request = read_json(other / "request.json", {}) or {}
        theirs = request.get("identity") or {}
        if (theirs.get("question"), theirs.get("subject")) == (ident["question"], ident["subject"]):
            out.append((str(request.get("created", "")), other, theirs))
    return sorted(out, key=lambda row: (row[0], row[1].name))


def text_reads(folder: Path, key: str, question: dict, subject: dict, context: list[str], prompts: list[str],
               reads: int, model: str, effort: str, cut: list[dict] | None = None) -> int:
    """Make the reads an extraction still lacks, combine them, write result.json.

    `prompts` is one prompt for a paper that fits one read, or one for each
    part of a longer paper. A read of a paper in parts is one call a part
    (runs/N.partP.json, kept so an interrupted read is finished without
    repeating its parts); its answers are joined into runs/N.json, which the
    rest of the code treats as any other read."""
    runs = folder / "runs"
    runs.mkdir(exist_ok=True)
    calls = [0]

    def one(number: int) -> None:
        records = []
        for at, prompt in enumerate(prompts, 1):
            piece = runs / f"{number}.part{at}.json"
            if len(prompts) > 1 and piece.is_file():
                records.append(read_json(piece))
                continue
            try:
                record = reader.read(question["system"], prompt, question["schema"], model=model, effort=effort)
            except reader.ReadFailed as failure:
                store(runs / f"{number}.failed.json", {"error": str(failure), "part": at if len(prompts) > 1 else None,
                                                       **failure.record})
                raise
            calls[0] += 1
            if len(prompts) > 1:
                store(piece, {"read": number, "part": at, **record})
            records.append(record)
        (runs / f"{number}.failed.json").unlink(missing_ok=True)
        if len(prompts) == 1:
            store(runs / f"{number}.json", {"read": number, **records[0]})
            return
        store(runs / f"{number}.json", {
            "read": number, "model": records[0].get("model"), "seconds": round(sum(r.get("seconds") or 0 for r in records), 1),
            "parts": [{**part, "statements": sum(len(v) for v in (r.get("answer") or {}).values() if isinstance(v, list))}
                      for part, r in zip(cut or [], records)],
            "answer": merge_part_answers([r.get("answer") for r in records])})

    def answers() -> dict[int, dict]:
        return {int(p.stem): read_json(p)["answer"] for p in runs.glob("[0-9].json")}

    wanted = max(1, min(reads, MAX_READS))
    missing = [n for n in range(1, wanted + 1) if n not in answers()]
    if missing:
        with ThreadPoolExecutor(max_workers=len(missing)) as pool:
            list(pool.map(one, missing))
    got = answers()
    overlap = shared(question, got) if len(got) > 1 else None
    if overlap is not None and overlap < SHARED_READS and len(got) < MAX_READS:
        one(len(got) + 1)
        got = answers()
    ran = calls[0]

    with locked():
        struck = (read_json(DIR / key / "struck.json", None) or {}).get(f"{question['name']}/{subject['slug']}", [])
        parts = quotes.paper_parts(key)
        references = book_references(key, question)
        with_block = parts + [quotes.Part(BOOK_REFERENCES, folder, text=references["text"])] if references else parts
        combined = combine(question, got, parts, struck, with_block)
        records = {n: read_json(runs / f"{n}.json") for n in sorted(got)}
        result = {
            "id": folder.name, "key": key, "question": {"name": question["name"], "version": question["version"]},
            "subject": subject["slug"], "context": bool(context), "created": now(),
            "depth": depth_of(folder), "status": "current", "reason": None, "date": None,
            "reads": [{"read": n, "model": r.get("model"), "seconds": r.get("seconds"),
                       "statements": sum(len(got[n].get(name) or []) for name in quote_lists(question))}
                      for n, r in records.items()],
            "shared_by_first_two_reads": None if overlap is None else round(overlap, 3),
            "figure_reads": [], **combined}
        if cut:
            result["read_in_parts"] = cut
        if references:
            result["book_references"] = {name: references[name] for name in ("book", "entries", "loose", "unmatched")}
        unresolved = unresolved_table_pages(key)
        if unresolved:
            result["table_pages_unresolved"] = unresolved
            for statement in result.get("statements", []):
                if (statement.get("quote_check") or {}).get("page") in unresolved:
                    statement["on_unresolved_table_page"] = True
        store(folder / "result.json", result)
        write_index(key)
    return ran


def quote_lists(question: dict) -> list[str]:
    return list(dict.fromkeys(QUOTE_PATH.match(p).group(1) for p in question["quote_fields"]))


def figure_name(pages: list[int]) -> str:
    return "p" + "-".join(str(page) for page in pages)


def pages_only(key: str, pages: list[int]) -> list[quotes.Part]:
    """The paper's files cut down to the given PDF pages, markers kept."""
    from corpus.pages import segments
    out = []
    for part in quotes.paper_parts(key):
        kept = [opener + "\n\n" + body for opener, body in segments(part.text)
                if opener and MARKER.match(opener) and int(MARKER.match(opener).group(1)) in pages]
        out.append(quotes.Part(part.label, part.path, text="\n\n".join(kept)))
    return out


def figure_read(folder: Path, key: str, question: dict, subject: dict, full_prompt: str, pages: list[int],
                model: str, effort: str, image_only: bool = False) -> int:
    """One read with page images attached; its from-image statements are
    added to the extraction's result. Returns the reads made (0 when these
    pages were already read for this extraction).

    Only statements the reader marks as read from an image are taken. What
    this read says about the text stays in its run file: the text reads
    cover it, and merging it would count this read as one more text read.

    An `image_only` read was given no paper text (`full_prompt` carries a
    note in its place). Every statement it makes is kept, in its own row of
    the result's "image_only_reads" and not among the extraction's
    statements, so it stays an independent reading of those pages. A quote
    it gives is checked against the converted text of those pages alone: a
    label the conversion lacks comes back not found, which is a fact about
    the conversion and not a fault of the read.
    """
    from corpus.pdf.render import page_image
    name = figure_name(pages) + ("-image-only" if image_only else "")
    kept_in = "image_only_reads" if image_only else "figure_reads"
    if any(row["name"] == name for row in read_json(folder / "result.json").get(kept_in, [])):
        return 0
    home = folder / "figures" / name
    images = [(page, page_image(key, page)[0]) for page in pages]
    ran = 0
    if not (home / "runs" / "1.json").is_file():
        store(home / "request.json", {
            "pages": pages, "created": now(), "settings": {"model": model, "effort": effort},
            **({"image_only": True, "prompt": full_prompt} if image_only else {}),
            "page_images": [{"page": page, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                            for page, path in images]})
        try:
            record = reader.read(question["system"], full_prompt, question["schema"], images=images,
                                 model=model, effort=effort)
        except reader.ReadFailed as failure:
            store(home / "runs" / "1.failed.json", {"error": str(failure), **failure.record})
            raise
        (home / "runs" / "1.failed.json").unlink(missing_ok=True)
        store(home / "runs" / "1.json", {"read": 1, **record})
        ran = 1
    record = read_json(home / "runs" / "1.json")
    image_field = question["image_field"].split(".")[-1]
    seen = {name_: [item for item in record["answer"].get(name_) or []
                    if isinstance(item, dict) and (image_only or item.get(image_field))] for name_ in quote_lists(question)}
    with locked():
        result = read_json(folder / "result.json")
        struck = (read_json(DIR / key / "struck.json", None) or {}).get(f"{question['name']}/{subject['slug']}", [])
        # A statement read from an image has no quote to check, but the works
        # it cites are entries of the paper's reference list like any other.
        entry_parts = quotes.paper_parts(key)
        references = book_references(key, question)
        if references:
            entry_parts = entry_parts + [quotes.Part(BOOK_REFERENCES, folder, text=references["text"])]
        figures_now = combine(question, {1: seen}, pages_only(key, pages) if image_only else [], struck, entry_parts)
        added = figures_now["statements"]
        start = 0 if image_only else max((s["n"] for s in result["statements"]), default=0)
        for statement in added:
            statement.pop("reads", None)
            statement.pop("taken_from_read", None)
            statement.update({"n": start + statement["n"], "image_only_read" if image_only else "figure_read": name,
                              "pages_supplied": pages})
        if not image_only:
            result["statements"] += added
        row = {"name": name, "pages": pages, "model": record.get("model"),
               "statements": added if image_only else len(added)}
        # What each attached page shows, when the question asks for it
        # (image_note_field): kept whether or not the page gave a statement,
        # since "the plate labels no boundary" is itself an answer.
        note_field = (question.get("image_note_field") or "").split(".")[-1]
        if note_field and record["answer"].get(note_field):
            row["notes"] = record["answer"][note_field]
        result.setdefault(kept_in, []).append(row)
        store(folder / "result.json", result)
        write_index(key)
    return ran


def summary(result: dict) -> dict:
    rows = result.get("statements", [])
    text = [s for s in rows if not s.get("from_image")]
    by_list: dict[str, int] = {}
    for statement in rows:
        by_list[statement["list"]] = by_list.get(statement["list"], 0) + 1
    several = len(result.get("reads", [])) > 1          # agreement between reads means nothing for one read
    entries = [work["entry_check"]["found"] for s in rows
               for work in [s] + [w for value in s.values() if isinstance(value, list) for w in value if isinstance(w, dict)]
               if isinstance(work.get("entry_check"), dict)]
    unresolved = ({"table_pages_unresolved": result["table_pages_unresolved"],
                   "statements_on_unresolved_table_pages": sum(bool(s.get("on_unresolved_table_page")) for s in rows)}
                  if result.get("table_pages_unresolved") else {})
    return {"statements": len(rows), "by_list": by_list, **unresolved,
            "quotes_ending_mid_sentence": sum(bool(s["quote_check"].get("ends_mid_sentence")) for s in text),
            "reference_entries": len(entries), "reference_entries_not_found": entries.count(False),
            "found_by_every_read": sum(len(s["reads"]) == len(result["reads"]) for s in text) if several else None,
            "quotes_not_found": sum(not s["quote_check"]["found"] for s in text),
            "from_image": len(rows) - len(text),
            "struck": sum(s["status"] == "struck" for s in rows),
            "reads": len(result.get("reads", [])),
            "figure_reads": [row["pages"] for row in result.get("figure_reads", [])],
            "image_only_reads": [{"pages": row["pages"], "statements": len(row["statements"])}
                                 for row in result.get("image_only_reads", [])],
            "figure_notes": [{"pages": row["pages"], "notes": row["notes"]}
                             for row in result.get("figure_reads", []) if row.get("notes")],
            "shared_by_first_two_reads": result.get("shared_by_first_two_reads")}


def text_changed(request: dict) -> bool:
    """Whether any file the read was made from is gone or differs in more than
    markup (asked of the files directly: status() answers "superseded" for an
    older extraction before it looks at them)."""
    for recorded in request["files"]:
        path = ROOT / recorded["path"]
        if not path.is_file():
            return True
        if (hashlib.sha256(path.read_bytes()).hexdigest() != recorded["sha256"]
                and quotes.folded_hash(path.read_text(encoding="utf-8", errors="replace")) != recorded["folded_sha256"]):
            return True
    return False


def recheck(folder: Path) -> dict:
    """Check a stored extraction's quotes and reference entries again, with
    the checker as it is now and no model call. For an extraction whose paper
    text has not changed: after a change the quotes belong to other text, and
    the extraction is stale. Returns what changed."""
    request = read_json(folder / "request.json")
    result = read_json(folder / "result.json", None)
    if result is None:
        raise Problem(f"{folder.name}: no result to recheck")
    key, question = request["identity"]["key"], request["question"]
    if read_json(folder / "evicted.json", None):
        raise Problem(f"{folder.name}: evicted")
    if text_changed(request):
        raise Problem(f"{folder.name}: the paper's text has changed since this read; its quotes cannot be rechecked against it")
    parts = quotes.paper_parts(key)
    references = book_references(key, {"prompt": request.get("prompt") or "",
                                       "prompt_template": request.get("prompt_template") or ""})
    entry_parts = parts + [quotes.Part(BOOK_REFERENCES, folder, text=references["text"])] if references else parts
    entry_fields = {field for _, _, field in work_paths(question, "reference_fields")}
    changed = []
    with locked():
        result = read_json(folder / "result.json")
        for statement in result.get("statements", []):
            if not statement.get("from_image"):
                found = dict(quotes.check(parts, statement["quote"]))
                found.pop("span")
                if found != statement.get("quote_check"):
                    changed.append({"n": statement["n"], "quote_check": {"was": statement.get("quote_check"), "now": found}})
                    statement["quote_check"] = found
                    statement["page"] = found["page"] if found["found"] else None
            works = [statement] + [w for value in statement.values() if isinstance(value, list) for w in value if isinstance(w, dict)]
            for work in works:
                entry = next((work[f] for f in entry_fields if isinstance(work.get(f), str) and work[f].strip()), None)
                if entry is None:
                    continue
                now_check = entry_check(entry_parts, entry)
                if now_check != work.get("entry_check"):
                    changed.append({"n": statement["n"], "entry": entry[:80],
                                    "entry_check": {"was": work.get("entry_check"), "now": now_check}})
                    work["entry_check"] = now_check
        if changed:
            result.setdefault("rechecked", []).append({"date": now(), "changes": len(changed)})
            store(folder / "result.json", result)
    return {"key": key, "id": folder.name, "statements": len(result.get("statements", [])), "changed": changed}


# ---------------------------------------------------------------- reading back and marking

def folder_of(key: str, extraction_id: str) -> Path:
    folder = DIR / key / extraction_id
    if not (folder / "request.json").is_file():
        raise Problem(f"{key}: no extraction {extraction_id}")
    return folder


def describe(folder: Path, *, known: dict | None = None, subject: dict | None = None,
             context=NOT_GIVEN, statements: bool = False) -> dict:
    """One extraction as the commands print it. An evicted one never shows
    its statements; a stale one shows them only under its stale status."""
    request = read_json(folder / "request.json")
    result = read_json(folder / "result.json", None) or {}
    state = status(folder, known=known, subject=subject, context=context)
    with locked():
        record_status(folder, state)
    ident = request["identity"]
    out = {"key": ident["key"], "id": folder.name, **state, "depth": depth_of(folder),
           "question": {"name": ident["question"], "version": ident["version"]}, "subject": ident["subject"],
           "context": request.get("context") or [], "created": request.get("created")}
    if state["status"] in ("current", "stale", "superseded"):
        out.update(summary(result))
        out["models"] = sorted({r.get("model") for r in result.get("reads", []) if r.get("model")})
    now_unresolved = unresolved_table_pages(ident["key"])
    if now_unresolved:
        out["table_pages_unresolved_now"] = now_unresolved
    if state["status"] == "stale":
        out.update(still_verbatim(folder))
    if state["status"] == "current":
        # Figure reads do not carry over to the extraction that replaces theirs.
        have = {tuple(pages) for pages in out["figure_reads"]}
        earlier = []
        for _, other, _ in siblings(folder):
            if other != folder:
                for row in (read_json(other / "result.json", None) or {}).get("figure_reads", []):
                    if tuple(row["pages"]) not in have and row["pages"] not in earlier:
                        earlier.append(row["pages"])
        if earlier:
            out["figure_reads_on_replaced_extractions"] = earlier
    if statements and state["status"] in ("current", "stale", "superseded"):
        out["fields"] = result.get("fields")
        out["disagreements"] = result.get("disagreements")
        out["statements"] = result.get("statements")
        if result.get("image_only_reads"):           # kept apart: independent readings of those pages
            out["image_only_statements"] = result["image_only_reads"]
    return out


def evict(key: str, extraction_id: str, reason: str) -> dict:
    folder = folder_of(key, extraction_id)
    with locked():
        mark = {"reason": reason, "date": date.today().isoformat()}
        store(folder / "evicted.json", mark)
        result = read_json(folder / "result.json", None)
        if result is not None:
            result.update({"status": "evicted", **mark})
            store(folder / "result.json", result)
        write_index(key)
    return {"key": key, "id": extraction_id, "status": "evicted", **mark}


def strike(key: str, extraction_id: str, number: int, reason: str) -> dict:
    folder = folder_of(key, extraction_id)
    with locked():
        result = read_json(folder / "result.json", None)
        if result is None:
            raise Problem(f"{key} {extraction_id}: the extraction has no result yet")
        statement = next((s for s in result["statements"] if s["n"] == number), None)
        if statement is None:
            raise Problem(f"{key} {extraction_id}: no statement {number}")
        today = date.today().isoformat()
        statement.update({"status": "struck", "reason": reason, "date": today, "struck_in": extraction_id})
        store(folder / "result.json", result)
        path = DIR / key / "struck.json"
        struck = read_json(path, None) or {}
        rows = struck.setdefault(f"{result['question']['name']}/{result['subject']}", [])
        if not any(row["quote"] == statement["quote"] for row in rows):
            rows.append({"quote": statement["quote"], "reason": reason, "date": today, "id": extraction_id,
                         "n": number})
        store(path, struck)
        write_index(key)
    return {"key": key, "id": extraction_id, "statement": number, "status": "struck", "reason": reason,
            "quote": statement["quote"]}


def rename(old: str, new: str) -> bool:
    """Move a paper's extractions to a new citation key (a bib rename).

    The markdown must already be under the new key. The stored keys and file
    paths are rewritten; the hashes are of the text, which a rename does not
    change, so the extractions stay current."""
    source, target = DIR / old, DIR / new
    if not source.is_dir():
        return False
    if target.exists():
        raise Problem(f"extractions/{new} already exists")
    with locked():
        source.rename(target)
        for folder in extraction_folders(new):
            request = read_json(folder / "request.json")
            request["identity"]["key"] = new
            for recorded in request["files"]:
                path = Path(recorded["path"])
                recorded["path"] = str(path.with_name(new + path.name[len(old):]))
            store(folder / "request.json", request)
            result = read_json(folder / "result.json", None)
            if result is not None:
                result["key"] = new
                store(folder / "result.json", result)
        write_index(new)
    return True


def write_index(key: str) -> None:
    """extractions/{key}/index.md: one row per extraction, with its status when written."""
    rows = ["| ID | Question | Subject | Date | Model | Statements | Status |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for folder in extraction_folders(key):
        request = read_json(folder / "request.json", {})
        result = read_json(folder / "result.json", None)
        ident = request.get("identity", {})
        state = status(folder)["status"]
        models = ", ".join(sorted({r.get("model") or "?" for r in (result or {}).get("reads", [])})) or "-"
        count = len(result["statements"]) if result else "-"
        rows.append(f"| {folder.name} | {ident.get('question')} v{ident.get('version')} | {ident.get('subject')} "
                    f"| {str(request.get('created', ''))[:10]} | {models} | {count} | {state} |")
    (DIR / key).mkdir(parents=True, exist_ok=True)
    unresolved = unresolved_table_pages(key)
    note = (f"\nTables on PDF pages {', '.join(map(str, unresolved))} of this paper are known to be wrongly converted "
            "and could not be repaired: check a statement quoted from those pages against the page image.\n"
            if unresolved else "")
    atomic_write_text(DIR / key / "index.md", f"# Extractions: {key}\n\n" + "\n".join(rows) + "\n" + note)
