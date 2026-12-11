#!/usr/bin/env python3
# corpus-command: convert doc | .doc/.docx -> markdown
"""
Convert .doc / .docx files (typically translator-supplied versions of
older papers) directly to Markdown via textutil + markdownify. macOS only:
textutil is a program of the system, run as a separate process.

Word for Macintosh 3-5 files (no OLE container; they begin with bytes
FE 32 to FE 37) go through libmwaw's mwaw2html instead (`brew install
libmwaw`). textutil reads their raw text stream, so a fast-saved file comes
out with its edits out of order (inserted words strung together, deleted
text kept) and ends in a dump of the formatting tables; libmwaw follows the
file's piece list.

These are text-only documents — no embedded images that need OCR — so
we skip the PDF + marker pipeline entirely and treat the .doc as the
canonical source.

Output:
  markdown/{key}.md          (the converted text)
  manifest.json updated with:
    acquisition: source=manual, pdf_path=pdfs/{key}.doc (note .doc ext)
    conversion: tool=textutil-markdownify, or libmwaw-markdownify for
    Word for Macintosh files

A Word SUPPLEMENT (`--stem {parent}-{name}`, the file in supplementary/)
is converted with its heading levels and given page markers. textutil's HTML
has no headings, but a heading style keeps its own font: paragraph classes in
a font family other than the body's are headings, their sizes largest first
being levels 1 to 3. A Word file has no fixed pages, so a page marker goes at
each level 1 and level 2 heading and "page N" is the Nth such section; a note
at the top of the markdown says so. Dry run unless --apply.

Usage:
  ./.runtime/venv/bin/python scripts/convert_doc.py [--key K]... [--force]
  ./.runtime/venv/bin/python scripts/convert_doc.py --stem PARENT-NAME [--apply]
"""

from __future__ import annotations
import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from markdownify import markdownify as md
from corpus.io import atomic_write_text
from corpus.config import PDF_DIR, MD_DIR
from corpus.manifest import commit as manifest_commit, load as manifest_load
from corpus.keys import key_from_path
from corpus.keys import key_arg

def find_doc_files() -> list[Path]:
    return sorted(list(PDF_DIR.glob("*.doc")) + list(PDF_DIR.glob("*.docx")))


def is_word_mac(doc_path: Path) -> bool:
    """Word for Macintosh 3.0-5.x: a bare file whose first byte is FE and
    second 32-37 (5.0 writes FE 37), not an OLE container (D0 CF) or a zip."""
    head = doc_path.read_bytes()[:2]
    return len(head) == 2 and head[0] == 0xFE and 0x32 <= head[1] <= 0x37


def converter(doc_path: Path) -> str:
    return "libmwaw" if is_word_mac(doc_path) else "textutil"


def program(name: str) -> str:
    """The converter program, or a plain refusal where it is not installed:
    textutil ships with macOS only; mwaw2html comes with libmwaw."""
    import shutil
    if not shutil.which(name):
        raise SystemExit(f"{name} is not installed: " + ("textutil is part of macOS; on another system convert the Word file "
                                                         "to PDF first and use `corpus convert marker`"
                                                         if name == "textutil" else "install libmwaw (`brew install libmwaw`)"))
    return name


def doc_to_markdown(doc_path: Path) -> str:
    """textutil (or libmwaw for Word for Mac) → HTML (preserves italics +
    structure) → markdownify."""
    if is_word_mac(doc_path):
        cmd = [program("mwaw2html"), str(doc_path)]
    else:
        cmd = [program("textutil"), "-convert", "html", "-stdout", str(doc_path)]
    result = subprocess.run(cmd, capture_output=True, check=True, text=True)
    html = result.stdout
    if is_word_mac(doc_path):
        # mwaw2html puts each formatting run on its own source line; that
        # line break is markup whitespace, not text ("vol. </span>\n<span>63").
        html = re.sub(r">[ \t]*\n\s*<", "><", html)
    text = md(html, heading_style="ATX", strip=["span", "div"])
    # textutil tends to insert lots of single-line breaks within paragraphs;
    # collapse blank-line runs and strip trailing whitespace per line.
    text = "\n".join(line.rstrip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Strip leading binary/OLE cruft that textutil sometimes emits for old
    # .doc files. Find the first paragraph that looks like real prose: at
    # least 5 ASCII letters in a row, and >50% of chars in the line are
    # plain ASCII letters/digits/spaces/punctuation.
    lines = text.split("\n")
    keep_from = 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        printable = sum(1 for c in line if ord(c) < 128 and (c.isalnum() or c in " .,;:'\"-()[]"))
        if (re.search(r"[A-Za-z]{5,}", line)
                and len(line) > 0
                and printable / len(line) > 0.5):
            keep_from = i
            break
    text = "\n".join(lines[keep_from:])
    return text.strip() + "\n"


CLASS = re.compile(r"p\.(p\d+) \{([^}]*)\}")
FONT = re.compile(r"font: ([\d.]+)px (?:'([^']+)'|([^;}]+))")
PARAGRAPH = re.compile(r'<p class="(p\d+)">(.*?)</p>', re.S)


def heading_classes(html: str) -> dict[str, int]:
    """textutil paragraph class -> heading level (1-3). The body family is
    the one holding most of the text; classes in another family are headings."""
    fonts = {}
    for cls, css in CLASS.findall(html):
        m = FONT.search(css)
        if m:
            fonts[cls] = (float(m.group(1)), (m.group(2) or m.group(3)).strip())
    weight: dict[str, int] = {}
    for cls, body in PARAGRAPH.findall(html):
        if cls in fonts:
            weight[fonts[cls][1]] = weight.get(fonts[cls][1], 0) + len(re.sub(r"<[^>]+>", "", body))
    if not weight:
        return {}
    body_family = max(weight, key=weight.get)
    sizes = sorted({size for size, family in fonts.values() if family != body_family}, reverse=True)[:3]
    return {cls: sizes.index(size) + 1 for cls, (size, family) in fonts.items()
            if family != body_family and size in sizes}


def sectioned_markdown(doc_path: Path) -> tuple[str, int, dict[int, int]]:
    """(markdown with headings and a page marker per level 1-2 heading,
    number of pages, headings found per level). textutil files only."""
    from corpus.pages import marker
    html = subprocess.run([program("textutil"), "-convert", "html", "-stdout", str(doc_path)],
                          capture_output=True, check=True, text=True).stdout
    level = heading_classes(html)

    def heading(m: re.Match) -> str:
        n = level.get(m.group(1))
        return f"<h{n}>{m.group(2)}</h{n}>" if n and re.sub(r"<[^>]+>|\s|&nbsp;", "", m.group(2)) else m.group(0)

    text = md(PARAGRAPH.sub(heading, html), heading_style="ATX", strip=["span", "div"])
    lines = [line.rstrip() for line in text.splitlines()]
    counts: dict[int, int] = {}
    out, page = [marker(1), ""], 1
    for line in lines:
        m = re.match(r"(#{1,3}) (.*)", line)
        if m:
            line = m.group(1) + " " + " ".join(m.group(2).replace("*", "").split())
            counts[len(m.group(1))] = counts.get(len(m.group(1)), 0) + 1
            if len(m.group(1)) <= 2 and any(l.strip() for l in out[2:]):
                page += 1
                out += ["", marker(page), ""]
            out += [line, ""]
            continue
        out.append(line)
    note = ("[Converted from the Word file with its heading levels kept. The file has no fixed pages: a page "
            "marker is placed at each level 1 and level 2 heading, so \"page N\" here is the Nth such section, "
            f"{page} in all.]")
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out[:2] + [note, ""] + out[2:])).strip() + "\n"
    return body, page, counts


def convert_supplement(stem: str, apply: bool) -> int:
    from corpus.manifest import update as manifest_update
    from corpus.supplementary import SUPP_MD_DIR, SUPP_PDF_DIR as SUPP_DIR, resolve_parent
    doc_path = next((SUPP_DIR / f"{stem}{ext}" for ext in (".doc", ".docx") if (SUPP_DIR / f"{stem}{ext}").is_file()), None)
    if doc_path is None:
        print(f"no supplementary/{stem}.doc or .docx")
        return 1
    parent = resolve_parent(stem, manifest_load(track=False).keys())
    if not parent:
        print(f"{stem}: no manifest key is a prefix of this name")
        return 1
    text, pages, counts = sectioned_markdown(doc_path)
    plain = doc_to_markdown(doc_path)
    letters = lambda t: len(re.sub(r"<!--.*?-->|\[Converted from the Word file[^\]]*\]|[#*\s]", "", t))
    print(f"{stem}: {len(text)} characters, {pages} sections as pages; headings by level {dict(sorted(counts.items()))}; "
          f"text apart from markup {letters(text)} (plain conversion {letters(plain)})")
    if not apply:
        print("dry run: --apply writes the markdown and the manifest record")
        return 0
    atomic_write_text(SUPP_MD_DIR / f"{stem}.md", text)

    def record(m):
        m[parent[0]].setdefault("supplementary", {})[parent[1]] = {
            "pdf_path": f"supplementary/{doc_path.name}",
            "markdown_path": f"markdown/supplementary/{stem}.md",
            "tool": "textutil-markdownify",
            "page_count": pages,
            "converted_at": datetime.now(timezone.utc).isoformat(),
            "notes": ("Word file converted with textutil -> markdownify, heading levels restored from the paragraph "
                      "styles; a page marker at each level 1 and 2 heading (a page is a section, not a printed page)."),
        }
    manifest_update(record)
    print(f"wrote markdown/supplementary/{stem}.md")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", type=key_arg, action="append", default=[])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stem", help="a supplement, supplementary/{parent}-{name}.doc: headings and section page markers")
    ap.add_argument("--apply", action="store_true", help="with --stem: write (dry run otherwise)")
    args = ap.parse_args()
    if args.stem:
        return convert_supplement(args.stem, args.apply)

    docs = find_doc_files()
    if args.key:
        wanted = set(args.key)
        docs = [d for d in docs if key_from_path(d) in wanted]

    print(f"Found {len(docs)} .doc/.docx file(s)")
    if not docs:
        return 0

    manifest = manifest_load()
    now = datetime.now(timezone.utc).isoformat()
    n_ok = n_err = n_skip = 0

    for doc_path in docs:
        key = key_from_path(doc_path)
        md_path = MD_DIR / f"{key}.md"
        if not args.force and md_path.exists() and md_path.stat().st_size > 0:
            n_skip += 1
            print(f"  [skip] {key} (already converted)")
            continue
        if key not in manifest:
            print(f"  [skip] {key} not in manifest")
            n_skip += 1
            continue
        tool = converter(doc_path)
        try:
            text = doc_to_markdown(doc_path)
        except FileNotFoundError:
            print(f"  [err]  {key}: Word for Macintosh file; needs mwaw2html (brew install libmwaw)")
            n_err += 1
            continue
        except subprocess.CalledProcessError as e:
            print(f"  [err]  {key}: {tool} failed: {e.stderr or e}")
            n_err += 1
            continue
        atomic_write_text(md_path, text)
        # Keep what an earlier acquisition recorded (source, url, notes).
        acq = dict(manifest[key].get("acquisition") or {})
        acq.setdefault("source", "manual")
        acq.setdefault("url", None)
        acq["pdf_path"] = f"pdfs/{doc_path.name}"
        acq.setdefault("fetched_at", now)
        manifest[key]["acquisition"] = acq
        manifest[key]["conversion"] = {
            "tool": f"{tool}-markdownify",
            "markdown_path": f"markdown/{key}.md",
            "page_count": None,
            "converted_at": now,
            "notes": f"converted from {doc_path.suffix} via {tool} → HTML → markdownify",
        }
        n_ok += 1
        print(f"  [ok]   {key}: {len(text)} chars")

    manifest_commit(manifest)
    print(f"\nDone — ok={n_ok}, skip={n_skip}, err={n_err}")
    return 0 if n_err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
