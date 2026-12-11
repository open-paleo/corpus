"""The passage index: where in which paper a name is printed.

index/passages.db holds one row per paragraph of every markdown file
(papers, the originals of translated papers, supplements): the file, the PDF
page and the paragraph's character offsets, with a full-text index over the
paragraph's words. The index stores no text (a contentless FTS5 table); a
passage is read back from the markdown at its offsets, so there is no second
copy of any paper. refresh() re-indexes files whose size or modification time
changed, and every query refreshes first.

Words are matched whole, case and accents ignored, with no stemming, since
the index is for names. A word broken by a hyphen at a line end ("Kirt- land")
is indexed joined and as printed ("Aptian- Albian" is a real hyphen), in two
columns, so a phrase matches across the break either way. A name with a
misread letter in it ("Kirtlancl") is not found.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path

from corpus.config import INDEX_DIR, MD_DIR, SUPP_MD_DIR
from corpus.keys import nfc
from corpus.pages import MARKER
from corpus.quotes import REMOVED

DB = INDEX_DIR / "passages.db"
VERSION = "2"
BREAK = re.compile(r"(?<=\w)[-‐‑­]\s+(?=\w)")
MARKUP = re.compile(r"[\[\]*_`\\#|]")
# A passage: a block of text between blank lines, except that each item of a
# list ("- ", "* ", "12. " at a line start) is a passage of its own, so a
# reference list is one passage per entry and not one for the whole list.
PARAGRAPH = re.compile(r"[^\n](?:[^\n]|\n(?!\s*\n)(?![ \t]*(?:[-*•]|\[?\d{1,3}[\].)])[ \t]))*")
# A paper longer than this (characters of markdown, original included) is
# read in parts cut at its page markers (corpus.extract.paper_parts): 2.24
# million characters came to 1.05 million tokens against a window of one
# million.
WHOLE_CHARACTERS = 1_700_000


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS files (
            path TEXT PRIMARY KEY, key TEXT NOT NULL, label TEXT NOT NULL,
            mtime REAL NOT NULL, size INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS spans (
            id INTEGER PRIMARY KEY, path TEXT NOT NULL, page INTEGER,
            start INTEGER NOT NULL, end INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS spans_path ON spans (path);
        CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
            joined, printed, content='', contentless_delete=1,
            tokenize = 'unicode61 remove_diacritics 2');
    """)
    row = con.execute("SELECT value FROM meta WHERE name = 'version'").fetchone()
    if row is None:
        con.execute("INSERT INTO meta VALUES ('version', ?)", (VERSION,))
    elif row[0] != VERSION:
        con.close()
        path.unlink()
        return connect(path)
    return con


def markdown_files() -> list[tuple[Path, str, str]]:
    """(path, key, label) of every markdown file the index covers."""
    out = []
    for path in sorted(MD_DIR.glob("*.md")):
        stem = nfc(path.name[:-3])
        if stem.endswith(".original"):
            out.append((path, stem[:-len(".original")], "original"))
        else:
            out.append((path, stem, "text"))
    if SUPP_MD_DIR.is_dir():
        out += [(p, nfc(p.name[:-3]), "supplement") for p in sorted(SUPP_MD_DIR.glob("*.md"))]
    return out


def plain(text: str) -> str:
    """Paragraph text with markup removed, for indexing."""
    return MARKUP.sub("", REMOVED.sub(" ", text))


def rows_of(text: str):
    """(page, start, end, joined, printed) for each paragraph of a file."""
    marker_at = [(m.start(), int(m.group(1))) for m in MARKER.finditer(text)]
    at, page = 0, None
    for m in PARAGRAPH.finditer(text):
        body = m.group(0)
        if MARKER.fullmatch(body.strip()) or not re.search(r"\w", body) or body.strip() == "---":
            continue
        while at < len(marker_at) and marker_at[at][0] <= m.start():
            page = marker_at[at][1]
            at += 1
        words = plain(body)
        broken = BREAK.search(words) is not None
        yield (page, m.start(), m.end(), BREAK.sub("", words),
               BREAK.sub(" ", words) if broken else "")


def refresh(con: sqlite3.Connection, *, quiet: bool = True) -> dict:
    """Bring the index up to date with the markdown on disk."""
    known = {row[0]: row[1:] for row in con.execute("SELECT path, mtime, size FROM files")}
    counts = {"indexed": 0, "removed": 0, "unchanged": 0}
    seen = set()
    for path, key, label in markdown_files():
        name = str(path)
        seen.add(name)
        st = path.stat()
        before = known.get(name)
        if before and abs(before[0] - st.st_mtime) < 0.001 and before[1] == st.st_size:
            counts["unchanged"] += 1
            continue
        _forget(con, name)
        text = path.read_text(encoding="utf-8", errors="replace")
        for page, start, end, joined, printed in rows_of(text):
            cur = con.execute("INSERT INTO spans (path, page, start, end) VALUES (?,?,?,?)",
                              (name, page, start, end))
            con.execute("INSERT INTO passages (rowid, joined, printed) VALUES (?,?,?)",
                        (cur.lastrowid, joined, printed))
        con.execute("INSERT INTO files VALUES (?,?,?,?,?)", (name, key, label, st.st_mtime, st.st_size))
        counts["indexed"] += 1
        if counts["indexed"] % 200 == 0:
            con.commit()
            if not quiet:
                print(f"  indexed {counts['indexed']} files", flush=True)
    for name in set(known) - seen:
        _forget(con, name)
        counts["removed"] += 1
    con.commit()
    return counts


def _forget(con: sqlite3.Connection, name: str) -> None:
    ids = [r[0] for r in con.execute("SELECT id FROM spans WHERE path = ?", (name,))]
    con.executemany("DELETE FROM passages WHERE rowid = ?", ((i,) for i in ids))
    con.execute("DELETE FROM spans WHERE path = ?", (name,))
    con.execute("DELETE FROM files WHERE path = ?", (name,))


def words_of(name: str) -> list[str]:
    """The words of a name as the index tokenizes them."""
    flat = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return [w.lower() for w in re.findall(r"\w+", flat.replace("_", " "))]


def pattern_of(name: str) -> re.Pattern:
    """A pattern that finds the name in a passage's text, for counting."""
    gap = r"(?:[\W_]|</?[A-Za-z][^<>\n]*>)*"
    letters = []
    for word in words_of(name):
        letters.append("".join(re.escape(ch) + r"[̀-ͯ]*" for ch in word))
    return re.compile(r"(?<!\w)" + gap.join(letters) + r"(?!\w)", re.I)


def search(con: sqlite3.Connection, names: list[str]) -> dict:
    """{path: {"key", "label", "passages": {span id: (page, start, end, [names])}}}"""
    found: dict[str, dict] = {}
    for name in names:
        words = words_of(name)
        if not words:
            continue
        phrase = '"' + " ".join(words) + '"'
        query = ("SELECT s.id, s.path, s.page, s.start, s.end, f.key, f.label FROM passages "
                 "JOIN spans s ON s.id = passages.rowid JOIN files f ON f.path = s.path "
                 "WHERE passages MATCH ? ORDER BY s.path, s.start")
        for span, path, page, start, end, key, label in con.execute(query, (phrase,)):
            entry = found.setdefault(path, {"key": key, "label": label, "passages": {}})
            entry["passages"].setdefault(span, (page, start, end, []))[3].append(name)
    return found


def whole_read(characters: int) -> str:
    """"yes", or "parts" for a paper `extract run` reads in several calls."""
    return "parts" if characters > WHOLE_CHARACTERS else "yes"


REFERENCE_HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*(?:\d+\.?\s*|[IVX]+\.\s*)?(?:references?(?: cited)?|literature(?: cited)?|bibliograph(?:y|ie)|"
    r"works cited|cited references|selected references|références(?: bibliographiques)?|ouvrages cités|"
    r"literatur(?:verzeichnis)?|schriften(?:verzeichnis)?|schrifttum|bibliograf[ií]a|referencias(?: bibliográficas)?|"
    r"obras citadas|referências(?: bibliográficas)?|литература|список литературы|参考文献|參考文獻|文献|引用文献)"
    r"\s*:?\s*(?:\*\*|__)?\s*:?\s*$", re.I | re.M)
HEADING = re.compile(r"^\s*#{1,6}\s+\S.*$", re.M)
BACK_MATTER = re.compile(r"appendi|supplement|plate|explanation|table|figure|index|anhang|tafel|annexe|ap[ée]ndice", re.I)
# The opening of a reference-list entry: a list mark, then "Surname, I." or
# "SURNAME I." (or a long dash for a repeated author), and a year soon after.
# "Smith (1990)" opens an entry; "Kirtland Formation (Gilmore 1916" is an
# item of a locality list, with a citation in the brackets.
ENTRY_START = re.compile(
    r"^\s*(?:[-•*]\s+|\[?\d{1,3}[\].)]\s+)?(?:<[^>]+>)*\**"
    r"(?:[—–_-]{2,}|[A-ZÀ-ÞŁŠŽ][\w'’\-]+(?: [A-Z][\w'’\-]+){0,2},? (?:[A-Z]\.|[A-Z]\b|et al|and |& |\((?:1[6-9]|20)\d\d))")
CAPTION = re.compile(r"^\s*(?:<[^>]+>)*[*_]*(?:fig(?:ure|s)?\b|table\b|plate\b|abb\b|tabelle\b|tafel\b)", re.I)
YEAR_SOON = re.compile(r"\b(?:1[6-9]\d\d|20[0-2]\d)[a-z]?\b")
# An entry in the style that puts initials unpunctuated and the year last:
# "Albright LB, Titus AL. Magnetostratigraphy of ... 2016;63: 77–94."
INITIALS_ENTRY = re.compile(r"^\s*(?:[-•*]\s+|\[?\d{1,3}[\].)]\s+)?\**[A-ZÀ-ÞŁŠŽ][\w'’\-]+(?: [\w'’\-]+)? [A-Z]{1,3}[,.]")
# A file is a reference list as a whole (a supplement that only lists the
# sources of a chart) when it has this many entries and they are this share
# of its paragraphs of 40 characters or more. At 0.7 it took in papers
# with long reference lists (pittman2020c 0.80, titus2013y 0.80); the real
# lists measure 0.99.
LIST_FILE_ENTRIES, LIST_FILE_SHARE = 10, 0.9


class ReferenceFinder:
    """Whether a passage of one file lies in the paper's reference list.

    Three signals, any is enough: the file as a whole is a reference list
    (a supplement listing a chart's sources, with no heading); the passage comes after a heading that
    names the reference list and before a later heading for back matter
    (appendix, plates, tables); or the paragraph itself opens like an entry
    (surname and initials, a year within its first 160 characters) and so
    does at least one of its two neighbours.
    """

    def __init__(self, text: str):
        self.text = text
        self.spans = []
        headings = [m.start() for m in HEADING.finditer(text)]
        for m in REFERENCE_HEADING.finditer(text):
            if m.start() < len(text) * 0.25:
                continue                             # a contents page, not the list
            end = next((h for h in headings if h > m.end() and BACK_MATTER.search(text[h:h + 80])), len(text))
            self.spans.append((m.end(), end))
        self.paragraphs = [(m.start(), m.end()) for m in PARAGRAPH.finditer(text)]
        self.starts = [a for a, _ in self.paragraphs]
        long = [(a, b) for a, b in self.paragraphs if b - a >= 40]
        entries = [(a, b) for a, b in long if (ENTRY_START.match(text[a:a + 200]) or INITIALS_ENTRY.match(text[a:a + 200]))
                   and YEAR_SOON.search(text[a:b])]
        self.list_file = len(entries) >= LIST_FILE_ENTRIES and len(entries) >= LIST_FILE_SHARE * len(long)
        if self.list_file:                          # no heading to go by: everything from the first entry on
            self.spans.append((entries[0][0], len(text)))

    def entry_like(self, start: int, end: int) -> bool:
        body = self.text[start:min(end, start + 200)]
        return bool(ENTRY_START.match(body) and YEAR_SOON.search(body[:160]))

    def __call__(self, start: int, end: int) -> bool:
        if CAPTION.match(self.text[start:start + 40]):
            return False                             # captions printed after the list (Science, Nature)
        if any(a <= start < b for a, b in self.spans):
            return True
        if not self.entry_like(start, end):
            return False
        import bisect
        i = bisect.bisect_left(self.starts, start)
        around = [self.paragraphs[j] for j in (i - 1, i + 1) if 0 <= j < len(self.paragraphs)]
        return any(self.entry_like(a, b) for a, b in around)
