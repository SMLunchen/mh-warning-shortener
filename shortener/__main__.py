"""``python -m shortener``            start the service (AUX processor of the gateway)
``python -m shortener try [BYTES] [WRAP]``  read a warning text from standard input, print the
                                     messages; WRAP: the text came in pieces of that many
                                     bytes (128 for DAB dynamic labels)
"""

from __future__ import annotations

import sys

from .service import serve
from .shorten import shorten
from .text import utf8_len


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "try":
        budget = int(sys.argv[2]) if len(sys.argv) > 2 else 180
        for stream in (sys.stdin, sys.stdout):
            stream.reconfigure(encoding="utf-8")
        wrap = int(sys.argv[3]) if len(sys.argv) > 3 else None
        outcome = shorten(sys.stdin.read(), budget, wrap_bytes=wrap)
        for number, part in enumerate(outcome.parts, 1):
            print(f"({number}/{len(outcome.parts)}) [{utf8_len(part)} B] {part}")
        print("rules:", ", ".join(outcome.rules) or "-")
        return
    serve()


if __name__ == "__main__":
    main()
