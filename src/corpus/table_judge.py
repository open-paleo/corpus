"""A model's verdict on one converted table: does it match the printed page?

judge() sends the page image and the markdown table and returns
{"verdict": "matches" | "minor" | "damaged", "reason", tokens, model}. It is
a triage for the tables `corpus.tables.signs` nominates, not a repair: a
"damaged" page is re-read by vision OCR, the rest are left alone. The measured
error rates of each model against hand labels are in docs/notes/conversion.md.
"""
from __future__ import annotations

import base64
import re

from corpus.models import request_extras

PROMPT_ID = "table-judge-v2"
SYSTEM = """You check a conversion. You are given the image of one printed page and, as Markdown, one table that a converter produced from that page. Decide whether a reader of the Markdown alone would get the same facts as a reader of the page.

Find the table's region on the page, then compare several rows cell by cell, including rows in the middle and at the end, and every row whose cells hold "<br>".

DAMAGED: any of these.
- A value stands against the wrong row label or under the wrong column (a number shifted a column or a row, a value inside a neighbouring cell).
- Several printed rows are packed into one Markdown row so that it is unclear which value belongs to which row label, or the lines inside a cell are in a different order from the page.
- The Markdown "table" is not a table on the page: running text, two text columns, an index or a reference list, boxed into cells so that a row pairs unrelated text.
- Rows, columns or cell values printed on the page are missing from the Markdown, or values are fused into other text ("canal116").
- Numbers or names differ from the page in more than an isolated character.

MINOR: the facts are all attributable, but the layout differs: a printed row split over two Markdown rows where the continuation is obvious, header lines merged or reordered, a caption or footnote inside the table, an isolated wrong character, a list legitimately laid out as a table.

The page may hold other tables, and this table may begin or continue on another page: other tables and rows outside the span from this Markdown's first row to its last row are not missing, and are not your concern. Before calling a value shifted or a row missing, read that row on the page a second time; do not report a fault you cannot point to.

MATCHES: none of the above. A cell whose text wraps over lines ("<br>" inside one cell of one printed row) is normal and is not damage.

End your answer with one word alone on a line: DAMAGED, MINOR or MATCHES. On the line after it give one sentence naming the row and what is wrong, or "ok"."""
LIMIT = 24000


def compact(table: str) -> str:
    return re.sub(r"-{4,}", "---", re.sub(r"[ \t]{2,}", " ", table))[:LIMIT]


VERDICT = re.compile(r"^[\s*#>]*(DAMAGED|MINOR|MATCHES)\b[\s*.:]*$", re.M)


def parse(text: str) -> tuple[str, str]:
    """(verdict, reason): the last line that is a verdict word alone, and the
    text after it (a model may reason before it answers)."""
    found = list(VERDICT.finditer(text))
    if not found:
        return "unclear", text[-400:]
    return found[-1].group(1).lower(), text[found[-1].end():].strip()[:600]


async def judge(client, model: str, jpeg: bytes, table: str, *, think: bool = False) -> dict:
    """think=True leaves the model's default thinking on (Haiku 5.5 thinks by
    default; the OCR scripts turn that off, a comparison may want it)."""
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(jpeg).decode("ascii")}},
               {"type": "text", "text": "The Markdown table to check against this page:\n\n" + compact(table)}]
    msg = await client.messages.create(
        model=model, max_tokens=8000,
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": content}], **({} if think else request_extras(model)))
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    verdict, reason = parse(text)
    usage = msg.usage
    return {"verdict": verdict, "reason": reason, "text": text, "model": model, "prompt_id": PROMPT_ID,
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
            "cache_read": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0}


def cache_path(key: str, page: int, table: str, model: str, think: bool):
    import hashlib

    from corpus.config import CACHE_ROOT
    digest = hashlib.sha256(table.encode("utf-8")).hexdigest()[:16]
    name = f"p{page:04d}-{digest}-{model}{'-think' if think else ''}-{PROMPT_ID}.json"
    return CACHE_ROOT / "table_judge" / key / name


def judge_all(items: list[dict], model: str, *, think: bool = False, concurrency: int = 4,
              progress=None) -> list[dict]:
    """A verdict for each {"key", "page", "table"}; cached on disk by the
    table's text, so a table that has not changed is never judged twice.
    Each result is the item plus the verdict fields; "cached" says whether
    the call was saved. A failed call gives the verdict "error"."""
    import asyncio
    import json

    from corpus.config import load_env
    from corpus.io import atomic_write_text
    from corpus.pdf.render import page_turn_file, pdf_path, render_jpeg_file

    load_env()
    import anthropic

    async def run() -> list[dict]:
        client = anthropic.AsyncAnthropic()
        gate = asyncio.Semaphore(concurrency)
        done = 0

        async def one(item: dict) -> dict:
            nonlocal done
            # A verdict given on a sideways page is worth nothing: it agreed with slipped rows
            # (gilmore1936z). Such a page is judged upright, under a cache name of its own.
            try:
                turn = page_turn_file(pdf_path(item["key"]), item["page"] - 1)
            except Exception:                                        # noqa: BLE001 - the judging below reports it
                turn = 0
            path = cache_path(item["key"], item["page"], item["table"] + ("\nturned upright" if turn else ""), model, think)
            if path.is_file():
                out = {**json.loads(path.read_text(encoding="utf-8")), "cached": True}
            else:
                async with gate:
                    try:
                        # rendered on the event loop: PDFium cannot be used from two threads at once
                        jpeg = render_jpeg_file(pdf_path(item["key"]), item["page"] - 1, dpi=150, turn=turn)
                        if jpeg is None:
                            raise ValueError(f"the PDF has no page {item['page']}")
                        out = await judge(client, model, jpeg, item["table"], think=think)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        atomic_write_text(path, json.dumps(out, ensure_ascii=False, indent=1))
                        out["cached"] = False
                    except Exception as error:                       # noqa: BLE001 - one bad page must not end the run
                        out = {"verdict": "error", "reason": str(error)[:300], "model": model, "cached": False,
                               "input_tokens": 0, "output_tokens": 0, "cache_read": 0, "cache_write": 0}
            done += 1
            if progress and done % 50 == 0:
                progress(done, len(items))
            return {**{k: v for k, v in item.items() if k != "table"}, **out}

        try:
            return await asyncio.gather(*(one(item) for item in items))
        finally:
            await client.close()         # before the loop ends, or a second call in one process prints errors

    return asyncio.run(run())


def spent(results: list[dict]) -> float:
    """USD of the calls actually made (cached verdicts cost nothing)."""
    from corpus.models import cost
    return sum(cost(r["model"], r["input_tokens"], r["output_tokens"], r["cache_read"], r["cache_write"])
               for r in results if not r.get("cached"))
