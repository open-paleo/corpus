#!/usr/bin/env python3
# corpus-command: convert retranslate | translate again only the pages of a translated paper whose original changed
"""
Bring a translation up to date with its original, page by page
(`corpus convert retranslate --key K [--pages SPEC] [--apply]`). Spends the
API balance: about $0.02 a page, more for Chinese and Japanese.

A translated paper is two files with the same page markers: K.original.md
(the conversion) and K.md (its translation). When pages of the original are
repaired (`corpus repair table-pages` does it on the original), only those
pages need translating again. The translator already works one page at a
time, so a page translated here reads like the rest.

Without --pages this lists the pages of the original that have no cached
translation of their present text, and translates nothing. With --pages a
dry run says what would be sent; --apply translates those pages and replaces
exactly those pages in K.md. A page is left as it was, and named, when K.md
has no marker for it, the model declines it, or the translation comes back
under 80% of its source (not measured for Chinese, Japanese and Korean).
--fresh discards those pages' earlier page translations first, for a page
`corpus qc translations` flags (a false start, a doubled page, a paragraph
left untranslated).

The new translations are cached as chunk-pNNNN-J.json beside the paper's
other chunks, where `corpus qc translations` finds them by their text.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import sys
from datetime import date
from pathlib import Path

from corpus import manifest
from corpus.config import MD_DIR, require_env
from corpus.io import atomic_write_text, read_json
from corpus.keys import nfc
from corpus.models import PRICES, SONNET
from corpus.pages import MARKER, segments
from corpus.translate import (CACHE_DIR, CJK_LANGS, MAX_CHARS_PER_CHUNK, MAX_CHARS_PER_CHUNK_CJK,
                              chunk_cache_key, chunk_markdown)


def translator():
    """scripts/convert_translate.py as a module: its model call, cache test and opening clean-up."""
    spec = importlib.util.spec_from_file_location("convert_translate", Path(__file__).parent / "convert_translate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["convert_translate"] = module
    spec.loader.exec_module(module)
    return module


def page_spec(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        if a:
            out += range(int(a), int(b or a) + 1)
    return sorted(set(out))


def pages_of(text: str, max_chars: int) -> dict[int, list[str]]:
    """{PDF page: the chunks of its text, as the translator would cut them}."""
    out: dict[int, list[str]] = {}
    for opener, body in segments(text):
        m = MARKER.match(opener) if opener else None
        if m:
            out[int(m.group(1))] = chunk_markdown(body, max_chars) if body.strip() else []
    return out


def cached_hashes(key: str) -> set[str]:
    folder = CACHE_DIR / key
    return {(read_json(f) or {}).get("hash") for f in folder.glob("chunk-*.json") if f.name.count(".") == 1} if folder.is_dir() else set()


def splice(text: str, page: int, new: str) -> str | None:
    """`text` with the page's content replaced; None when it has no marker for the page."""
    marks = list(MARKER.finditer(text))
    for i, m in enumerate(marks):
        if int(m.group(1)) == page:
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            return text[:m.end()] + "\n\n" + (new.strip() + "\n\n" if new.strip() else "") + text[end:]
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True)
    ap.add_argument("--pages", help='PDF pages to translate again, e.g. "10-14, 24"')
    ap.add_argument("--src-lang", help="source language; default the one the manifest records")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore these pages' cached page translations (for a page whose translation itself is faulty)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    key = nfc(args.key)
    original, translation = MD_DIR / f"{key}.original.md", MD_DIR / f"{key}.md"
    if not original.is_file() or not translation.is_file():
        sys.exit(f"{key}: not a translated paper (needs {key}.md and {key}.original.md)")
    conv = (manifest.load(track=False).get(key) or {}).get("conversion") or {}
    lang = args.src_lang or conv.get("translated_from")
    if not lang:                            # translated before the manifest recorded the language
        lang = translator().detect_source_lang(original.read_text(encoding="utf-8"))
    if not lang:
        sys.exit(f"{key}: the manifest records no source language and none is detected; give --src-lang")
    cjk = lang in CJK_LANGS
    source = pages_of(original.read_text(encoding="utf-8"), MAX_CHARS_PER_CHUNK_CJK if cjk else MAX_CHARS_PER_CHUNK)
    known = cached_hashes(key)
    stale = [p for p, chunks in source.items() if any(chunk_cache_key(c) not in known for c in chunks)]
    if not args.pages:
        print(f"{key}: {len(stale)} of {len(source)} pages of the original have no cached translation of their present text"
              + (f": {stale[:40]}" + (" ..." if len(stale) > 40 else "") if stale else ""))
        if len(stale) > len(source) / 2:
            print("  (most pages: the translation was probably cut differently, or the original was edited since; "
                  "this does not by itself mean the translation is wrong)")
        print("  nothing translated: name the pages with --pages")
        return 0
    pages = [p for p in page_spec(args.pages) if p in source]
    missing = [p for p in page_spec(args.pages) if p not in source]
    if missing:
        print(f"  the original has no marker for pages {missing}")
    size = sum(len(c) for p in pages for c in source[p])
    if not args.apply:
        print(f"{key}: {len(pages)} pages, {size:,} characters to translate from {lang} (dry run: --apply translates and writes)")
        return 0
    require_env("ANTHROPIC_API_KEY")
    tr = translator()
    model = tr.CJK_MODEL if cjk else tr.DEFAULT_MODEL
    folder = CACHE_DIR / key
    folder.mkdir(parents=True, exist_ok=True)
    if args.fresh:
        for page in pages:
            for old in folder.glob(f"chunk-p{page:04d}-*.json"):
                old.unlink()

    async def run() -> dict[int, list[dict]]:
        client = tr.make_client()
        gate = asyncio.Semaphore(3)

        async def one(page: int, j: int, chunk: str):
            async with gate:
                try:
                    return page, j, await tr.translate_chunk(client, model, chunk, lang, folder / f"chunk-p{page:04d}-{j}.json")
                except Exception as error:                       # noqa: BLE001 - name the page, go on
                    return page, j, {"error": str(error)[:200]}
        done = await asyncio.gather(*(one(p, j, c) for p in pages for j, c in enumerate(source[p])))
        await client.close()
        out: dict[int, list[dict]] = {p: [] for p in pages}
        for page, _, result in sorted(done, key=lambda r: (r[0], r[1])):
            out[page].append(result)
        return out

    results = asyncio.run(run())
    text, written, left, spent = translation.read_text(encoding="utf-8"), [], [], 0.0
    price = PRICES.get(model, PRICES[SONNET])
    for page in sorted(pages, reverse=True):
        pieces, why = [], ""
        for chunk, r in zip(source[page], results[page]):
            if "error" in r:
                why = r["error"]
                break
            if not r.get("cached_hit"):
                spent += (r["input_tokens"] * price["in"] + r["cache_read"] * price["cache_r"]
                          + r["cache_write"] * price["cache_w"] + r["output_tokens"] * price["out"]) / 1_000_000
            if tr.is_refusal(r["translated"]):
                why = "the model declined the page"
            elif r.get("stop_reason") == "max_tokens":
                why = "the translation was cut off"
            elif not cjk and len(chunk) > 2000 and len(r["translated"]) < tr.MIN_CHUNK_RATIO * len(chunk):
                why = f"the translation is {len(r['translated']) / len(chunk):.0%} of its source"
            if why:
                break
            pieces.append(tr.clean_chunk_opening(chunk, r["translated"])[0])
        new = None if why else splice(text, page, "\n\n".join(pieces))
        if new is None:
            left.append(page)
            print(f"  p. {page}: NOT WRITTEN ({why or 'the translation has no marker for this page'})")
        else:
            text = new
            written.append(page)
    written.sort()
    if written:
        atomic_write_text(translation, text)

        def note(m: dict) -> None:
            c = m[key].setdefault("conversion", {})
            c["notes"] = "; ".join(x for x in (c.get("notes"), f"pages {', '.join(map(str, written))} translated again "
                                               + ("(faulty translation) " if args.fresh else "from the repaired original ")
                                               + f"({date.today().isoformat()})") if x)
        manifest.update(note)
    print(f"{key}: retranslated {len(written)} pages, {len(left)} left as they were {sorted(left) if left else ''}; spent ${spent:.2f}")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
