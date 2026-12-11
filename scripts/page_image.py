#!/usr/bin/env python3
# corpus-command: page image | render PDF page --page N of --key K to an image, print its path
"""
Render one page of a paper's PDF to a JPEG (`corpus page image --key K --page N`).

The whole page is rendered, not its embedded images: many figures are vector
drawings with no image to extract. N is the page's position in the PDF, the
number the markdown's page markers carry. The image goes to
.runtime/cache/pages/{key}/ and is reused while the PDF is unchanged.

A supplement is addressed as {parent}-{name}. Prints JSON with the path.
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus.keys import key_arg
from corpus.pdf.render import page_image


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", required=True, type=key_arg)
    ap.add_argument("--page", required=True, type=int, help="PDF page, counted from 1")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args()
    try:
        path, pages = page_image(args.key, args.page, dpi=args.dpi)
    except (FileNotFoundError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    json.dump({"key": args.key, "page": args.page, "pages_in_pdf": pages, "path": str(path)}, sys.stdout)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
