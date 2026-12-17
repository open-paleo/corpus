#!/usr/bin/env python3
# corpus-command: pdf reencode-jpx | re-encode a PDF's JPEG 2000 images as JPEG, keeping text and everything else; checked page by page
"""Re-encode the JPEG 2000 images in a PDF as JPEG, and change nothing else.

For a viewer that decodes JPEG 2000 slowly: PDF.js's packaged
`openjpeg.wasm` uses relaxed SIMD, which macOS's WebKit refuses, and its
JavaScript fallback takes about 1.4 s a page. The reader vendors a rebuilt
module that WebKit runs (0.16-0.19 s a page), so the corpus does not need
this; a full run grew 99 PDFs 1.43 times and was reverted (docs/notes/code.md).
A JPEG image draws at once everywhere. Only the image streams
are rewritten: the text layer, the page contents, links and outlines stay as
they are, so the markdown, the vision cache and every extraction (which hash
the markdown, not the PDF) remain valid.

    corpus pdf reencode-jpx --key K [--key K2 ...]    dry run: candidates only
    corpus pdf reencode-jpx --keys-file F --apply     replace the PDFs
    corpus pdf reencode-jpx --all --workers 4         every converted paper whose PDF uses JPEG 2000

What is re-encoded, per image whose filter is JPXDecode:
  - RGB and grey images (DeviceRGB, DeviceGray, CalGray, CalRGB, ICCBased
    with a matching number of components, or no colour space) -> JPEG at
    --quality (default 80), without chroma subsampling, so text edges stay
    sharp. An ICC profile or calibrated colour space is kept.
    An image without a mask is first scaled down by the largest factor (8,
    6, 4, 3 or 2) that loses nothing visible: scaled down and back up, it
    differs from the decoded image by at most 1 grey level on average and
    at most 4 in any 32-pixel square. The square limit matters: a page scan
    that is mostly blank passes the average at 8x with its one line of text
    destroyed (bartholomai1981a p. 28). Photographs and plates keep their
    size. The PDF draws the image at the same place and size either way.
    An image with a soft or stencil mask is never scaled: Quartz (Preview)
    and PDF.js resample the mask to the image's size, so a smaller image
    blurs the letters the mask draws (owen1842a, whose layers pdfium drew
    sharp). This makes layered scans (archive.org: a full-size text-colour
    layer shown through a JBIG2 mask) grow 4 to 5 times, because their
    JPEG 2000 layers are about 15 KB a page and a JPEG of the same size is
    over 300 KB. --max-growth refuses them unless --no-size-cap.
  - An image another image uses as its soft mask -> lossless Flate.
Left as JPEG 2000, and counted in the report: Indexed, Separation, DeviceN,
CMYK and Lab images, images with a colour-key /Mask (exact colours matter),
alpha carried inside the codestream (/SMaskInData), anything Pillow does not
decode to 8-bit L or RGB, and images whose decoded size is not the size the
PDF declares.

Each candidate is written to .runtime/tmp/reencode-jpx/{key}.pdf and checked
against the original: the same number of pages, the same text on every page
(pdfium), and every page rendered at --check-dpi (100) differing by no more than
--max-diff on average (grey levels 0-255) and --max-tile-diff in any
32-pixel square. A dry run stops there, leaving the
candidate to look at. --apply then replaces pdfs/{key}.pdf, unless a check
failed (and then deletes the candidate), and records what was done in the manifest under
acquisition.reencoded_jpx.

JPEG compresses scans less well than JPEG 2000, so most files grow (1.3 to
2.9 times in the trial, at quality 80). A file that would grow more than
--max-growth times (default 2) is refused; --no-size-cap converts them all.
A result over --soft-limit-mb (90, the Git LFS soft limit) that is larger
than the original is always refused. The original stays in git
history (Git LFS), and the log is .runtime/logs/reencode_jpx.jsonl.
"""
from __future__ import annotations

import argparse
import io
import mmap
import os
import sys
import time
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from corpus import manifest
from corpus.config import LOG_DIR, MD_DIR, PDF_DIR, TMP_DIR
from corpus.io import jsonl_append
from corpus.keys import add_key_args, key_from_path, resolve_keys

OUT_DIR = TMP_DIR / "reencode-jpx"
LOG = LOG_DIR / "reencode_jpx.jsonl"
COMPONENTS = {"L": 1, "RGB": 3}
# Colour spaces whose samples a JPEG of the same components can carry.
PLAIN = {"/DeviceRGB": 3, "/DeviceGray": 1, "/CalRGB": 3, "/CalGray": 1}


def uses_jpx(path: Path) -> bool:
    """True when the PDF has a JPEG 2000 image. Image XObjects are streams,
    and streams never sit inside object streams, so their dictionaries are
    always plain bytes in the file."""
    with open(path, "rb") as fh:
        if os.fstat(fh.fileno()).st_size == 0:
            return False
        with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return data.find(b"/JPXDecode") != -1


def _filters(obj) -> list[str]:
    import pikepdf
    f = obj.get("/Filter")
    if f is None:
        return []
    return [str(x) for x in f] if isinstance(f, pikepdf.Array) else [str(f)]


def _components(cs) -> int | None | str:
    """Components of a colour space this command can keep, None for no colour
    space, or a reason string when it leaves the image alone."""
    import pikepdf
    if cs is None:
        return None
    if isinstance(cs, pikepdf.Name):
        return PLAIN.get(str(cs), f"colour space {cs}")
    if isinstance(cs, pikepdf.Array) and len(cs) >= 1:
        family = str(cs[0])
        if family in PLAIN:
            return PLAIN[family]
        if family == "/ICCBased" and len(cs) >= 2:
            return int(cs[1].get("/N", 0)) or "ICCBased without /N"
        return f"colour space {family}"
    return "unreadable colour space"


TILE = 32


def tile_means(diff):
    """Mean of `diff` over each TILE x TILE square."""
    import numpy as np
    h, w = diff.shape[0] // TILE * TILE, diff.shape[1] // TILE * TILE
    if not h or not w:
        return np.zeros(1)
    return diff[:h, :w].astype(np.float64).reshape(h // TILE, TILE, w // TILE, TILE).mean(axis=(1, 3))


def reduction(image, mean_limit: float = 1.0, tile_limit: float = 4.0) -> int:
    """The largest factor the image can be scaled down by and back up while
    differing from itself by at most `mean_limit` grey levels on average and
    `tile_limit` in any square."""
    import numpy as np
    from PIL import Image
    w, h = image.size
    grey = np.asarray(image.convert("L"), dtype=np.int16)
    for factor in (8, 6, 4, 3, 2):
        if w // factor < 64 or h // factor < 64:
            continue
        back = image.resize((w // factor, h // factor), Image.LANCZOS).resize((w, h), Image.BICUBIC)
        diff = np.abs(np.asarray(back.convert("L"), dtype=np.int16) - grey)
        if float(diff.mean()) <= mean_limit and float(tile_means(diff).max()) <= tile_limit:
            return factor
    return 1


def convert(src: Path, dst: Path, quality: int = 80) -> dict:
    """Write src with its JPEG 2000 images re-encoded to dst. Returns counts."""
    import pikepdf
    from PIL import Image
    done, kept = Counter(), Counter()
    with pikepdf.open(src) as pdf:
        images = [o for o in pdf.objects
                  if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"]
        masks = {o.SMask.objgen for o in images if isinstance(o.get("/SMask"), pikepdf.Stream)}
        for obj in images:
            if "/JPXDecode" not in _filters(obj):
                continue
            if len(_filters(obj)) > 1:
                kept["chained filters"] += 1
                continue
            if isinstance(obj.get("/Mask"), pikepdf.Array):
                kept["colour-key mask"] += 1
                continue
            if int(obj.get("/SMaskInData", 0)):
                kept["alpha in the codestream"] += 1
                continue
            is_mask = obj.objgen in masks
            want = 1 if is_mask else _components(obj.get("/ColorSpace"))
            if isinstance(want, str):
                kept[want] += 1
                continue
            try:
                image = Image.open(io.BytesIO(obj.read_raw_bytes()))
                image.load()
            except Exception:
                kept["not decodable"] += 1
                continue
            if image.mode not in COMPONENTS or (want is not None and COMPONENTS[image.mode] != want):
                kept[f"decodes as {image.mode}"] += 1
                continue
            if image.size != (int(obj.get("/Width", 0)), int(obj.get("/Height", 0))):
                kept["size differs from the PDF's"] += 1
                continue
            if is_mask:
                obj.write(zlib.compress(image.tobytes(), 9), filter=pikepdf.Name.FlateDecode)
                obj.ColorSpace = pikepdf.Name.DeviceGray
                done["mask, Flate"] += 1
            else:
                if isinstance(obj.get("/SMask"), pikepdf.Stream) or isinstance(obj.get("/Mask"), pikepdf.Stream):
                    factor = 1
                    done["masked, full size"] += 1
                else:
                    factor = reduction(image)
                if factor > 1:
                    image = image.resize((image.width // factor, image.height // factor), Image.LANCZOS)
                    obj.Width, obj.Height = image.width, image.height
                    done[f"scaled down {factor}x"] += 1
                buf = io.BytesIO()
                image.save(buf, "JPEG", quality=quality, subsampling=0, optimize=True)
                obj.write(buf.getvalue(), filter=pikepdf.Name.DCTDecode)
                if obj.get("/ColorSpace") is None:
                    obj.ColorSpace = pikepdf.Name.DeviceRGB if image.mode == "RGB" else pikepdf.Name.DeviceGray
                done["JPEG"] += 1
            obj.BitsPerComponent = 8
            if "/DecodeParms" in obj:
                del obj["/DecodeParms"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        pdf.save(dst, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.preserve)
    return {"converted": dict(done), "left": dict(kept)}


def compare(src: Path, dst: Path, dpi: float = 100) -> dict:
    """Pages, text and rendering of dst against src."""
    import numpy as np
    import pypdfium2 as pdfium
    a, b = pdfium.PdfDocument(str(src)), pdfium.PdfDocument(str(dst))
    try:
        if len(a) != len(b):
            return {"pages": [len(a), len(b)], "ok": False, "why": "page count differs"}
        worst, worst_page, worst_tile, tile_page, text_pages = 0.0, None, 0.0, None, []
        for i in range(len(a)):
            pa, pb = a[i], b[i]
            ta, tb = pa.get_textpage(), pb.get_textpage()
            if ta.get_text_bounded() != tb.get_text_bounded():
                text_pages.append(i + 1)
            ia = np.asarray(pa.render(scale=dpi / 72).to_pil().convert("L"), dtype=np.int16)
            ib = np.asarray(pb.render(scale=dpi / 72).to_pil().convert("L"), dtype=np.int16)
            if ia.shape == ib.shape:
                d = np.abs(ia - ib)
                diff, tile = float(d.mean()), float(tile_means(d).max())
            else:
                diff = tile = 255.0
            if diff > worst:
                worst, worst_page = diff, i + 1
            if tile > worst_tile:
                worst_tile, tile_page = tile, i + 1
            for obj in (ta, tb, pa, pb):
                obj.close()
        return {"pages": len(a), "text_differs_on": text_pages[:10],
                "max_mean_diff": round(worst, 2), "worst_page": worst_page,
                "max_tile_diff": round(worst_tile, 1), "worst_tile_page": tile_page}
    finally:
        a.close()
        b.close()


def process(key: str, quality: int, dpi: float) -> dict:
    """Convert and compare one key; runs in a worker process."""
    src = PDF_DIR / f"{key}.pdf"
    dst = OUT_DIR / f"{key}.pdf"
    started = time.monotonic()
    record = {"key": key, "bytes_before": src.stat().st_size}
    try:
        record.update(convert(src, dst, quality))
        record["bytes_after"] = dst.stat().st_size
        record.update(compare(src, dst, dpi))
    except Exception as e:  # one bad PDF must not stop a batch
        record["error"] = f"{type(e).__name__}: {e}"
    record["seconds"] = round(time.monotonic() - started, 1)
    return record


def verdict(r: dict, max_diff: float, max_tile: float, soft_limit: int,
            max_growth: float | None) -> str | None:
    """Why this candidate must not replace the PDF, or None."""
    if "error" in r:
        return r["error"]
    if not r["converted"].get("JPEG", 0) + r["converted"].get("mask, Flate", 0):
        return "nothing re-encoded"
    if r.get("ok") is False:
        return r.get("why", "check failed")
    if r["text_differs_on"]:
        return f"text differs on pages {r['text_differs_on']}"
    if r["max_mean_diff"] > max_diff:
        return f"page {r['worst_page']} differs by {r['max_mean_diff']} on average"
    if r["max_tile_diff"] > max_tile:
        return f"page {r['worst_tile_page']} differs by {r['max_tile_diff']} in one square"
    if r["bytes_after"] > soft_limit and r["bytes_after"] > r["bytes_before"]:
        return f"{r['bytes_after'] / 1048576:.0f} MB, over the soft limit"
    growth = r["bytes_after"] / r["bytes_before"]
    if max_growth and growth > max_growth:
        return f"{growth:.1f} times larger (--no-size-cap to convert it anyway)"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="corpus pdf reencode-jpx", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    add_key_args(ap, all_=True, all_help="every converted paper (markdown/{key}.md exists) whose PDF has a "
                 "JPEG 2000 image; PDFs not yet through intake are left alone")
    ap.add_argument("--apply", action="store_true", help="replace the PDFs that pass the checks")
    ap.add_argument("--quality", type=int, default=80, help="JPEG quality (default 80)")
    ap.add_argument("--max-growth", type=float, default=2.0,
                    help="refuse a file that would grow more than this many times (default 2)")
    ap.add_argument("--no-size-cap", action="store_true",
                    help="convert every file however much it grows (the soft limit still applies)")
    ap.add_argument("--max-diff", type=float, default=5.0,
                    help="largest average grey-level difference allowed on any page (default 5)")
    ap.add_argument("--max-tile-diff", type=float, default=12.0,
                    help="largest average difference allowed in any 32-pixel square of a page (default 12)")
    # Not lower: below about 100 dpi pdfium draws a JPEG 2000 image at reduced
    # resolution, and the page appears to differ where nothing changed
    # (vedder1984a p. 124: 4.13 at 50 dpi, 0.34 at 100).
    ap.add_argument("--check-dpi", type=float, default=100, help="rendering resolution of the check (default 100)")
    ap.add_argument("--soft-limit-mb", type=int, default=90,
                    help="refuse a result over this size that is larger than the original (default 90)")
    ap.add_argument("--workers", type=int, default=1, help="PDFs processed at once")
    args = ap.parse_args(argv)

    keys = resolve_keys(args)
    if args.all:
        keys += [key_from_path(p) for p in sorted(PDF_DIR.glob("*.pdf"))
                 if (MD_DIR / f"{key_from_path(p)}.md").is_file() and uses_jpx(p)]
    keys = list(dict.fromkeys(keys))
    if not keys:
        ap.error("give --key, --keys-file or --all")
    missing = [k for k in keys if not (PDF_DIR / f"{k}.pdf").is_file()]
    if missing:
        print(f"no PDF for: {', '.join(missing)}", file=sys.stderr)
        return 2
    keys = [k for k in keys if uses_jpx(PDF_DIR / f"{k}.pdf")]
    print(f"{len(keys)} PDFs with JPEG 2000 images; candidates in {OUT_DIR}")

    soft_limit = args.soft_limit_mb * 1048576
    replaced, refused = 0, 0
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(process, k, args.quality, args.check_dpi) for k in keys]
        for future in futures:
            r = future.result()
            why = verdict(r, args.max_diff, args.max_tile_diff, soft_limit,
                          None if args.no_size_cap else args.max_growth)
            mb = f"{r['bytes_before'] / 1048576:.1f}" + (
                f" -> {r['bytes_after'] / 1048576:.1f} MB" if "bytes_after" in r else " MB")
            line = (f"{r['key']}: {mb}, {r.get('converted', {})} re-encoded, "
                    f"left {r.get('left', {})}, worst page {r.get('worst_page')} "
                    f"({r.get('max_mean_diff')}), worst square p{r.get('worst_tile_page')} "
                    f"({r.get('max_tile_diff')}), {r['seconds']} s")
            print(line + (f"  REFUSED: {why}" if why else ""))
            r["refused"] = why
            if why:
                refused += 1
                if args.apply:   # a dry run keeps refused candidates to look at
                    (OUT_DIR / f"{r['key']}.pdf").unlink(missing_ok=True)
            elif args.apply:
                os.replace(OUT_DIR / f"{r['key']}.pdf", PDF_DIR / f"{r['key']}.pdf")
                note = {"at": manifest.now(), "quality": args.quality, "images": r["converted"],
                        "left": r["left"], "bytes_before": r["bytes_before"],
                        "bytes_after": r["bytes_after"], "max_mean_diff": r["max_mean_diff"]}
                manifest.update(lambda m, k=r["key"], n=note:
                                m[k].setdefault("acquisition", {}).update(reencoded_jpx=n) if k in m else None)
                r["applied"] = True
                replaced += 1
            jsonl_append(LOG, r)
    print(f"{replaced} replaced, {refused} refused, {len(keys) - replaced - refused} left as candidates"
          + ("" if args.apply else " (dry run: --apply to replace)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
