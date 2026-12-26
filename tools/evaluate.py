"""What the shortener does with real warnings.

    python tools/evaluate.py [corpus.jsonl] [--budget 180] [--media keep|drop] [--cancel lead|all] [--show N]

The corpus has one warning per line: headline, description, instruction, msg_type, severity
(tools/collect_corpus.py builds it from public archives). Nobody knows yet in which form a
text arrives over DAB; two forms are tried: the three fields on lines of their own, and all
of it as one paragraph.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shortener.shorten import FREE, LEAD, shorten  # noqa: E402
from shortener.text import normalise, split, utf8_len  # noqa: E402


def compose(row: dict, layout: str) -> str:
    fields = [row["headline"], row["description"], row["instruction"]]
    if layout == "lines":
        return "\n".join(field for field in fields if field)
    return " ".join(" ".join(field.split()) for field in fields if field)


def labels(text: str, limit: int = 128) -> str:
    """The text as it arrives when it was sent in DAB dynamic labels: pieces of at most
    ``limit`` bytes, cut at word borders, a line break between them."""
    out = []
    for paragraph in text.splitlines():
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if utf8_len(candidate) <= limit:
                current = candidate
            else:
                out.append(current)
                current = word
        if current:
            out.append(current)
    return "\n".join(out)


def check(text: str, outcome, budget: int) -> list[str]:
    """What must hold for every text: the budget, and that nothing vanishes without a trace."""
    problems = []
    if any(utf8_len(part) > budget for part in outcome.parts):
        problems.append("a message is over the budget")
    accounted = [(piece.start, piece.end) for pieces in outcome.pieces for piece in pieces] + [(a, b) for _, a, b in outcome.dropped]
    for segment in split(text):
        if not any(a <= segment.start and segment.end <= b for a, b in accounted):
            if not any(a < segment.end and segment.start < b for a, b in accounted):
                problems.append(f"sentence neither kept nor reported as left out: {segment.of(text)[:60]!r}")
    joined = normalise(" ".join(outcome.parts))
    for pieces in outcome.pieces:
        for piece in pieces:
            if piece.label in (FREE, LEAD) and piece.rule is None and normalise(piece.text) not in joined:
                problems.append(f"free text changed: {piece.text[:60]!r}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus", nargs="?", default=str(Path(__file__).resolve().parent.parent / "corpus" / "mowas-2021-2026.jsonl"))
    parser.add_argument("--budget", type=int, default=180)
    parser.add_argument("--media", default="keep")
    parser.add_argument("--cancel", default="lead")
    parser.add_argument("--show", type=int, default=0, help="print this many examples")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    rows = [json.loads(line) for line in open(args.corpus, encoding="utf-8")]

    def spread(name: str, values: list[int]) -> None:
        n = len(values)
        if not n:
            return
        ordered = sorted(values)
        print(f"  {name:44} n={n:5} | 1: {100 * sum(v <= 1 for v in values) / n:3.0f} % | bis 2: {100 * sum(v <= 2 for v in values) / n:3.0f} %"
              f" | bis 3: {100 * sum(v <= 3 for v in values) / n:3.0f} % | bis 4: {100 * sum(v <= 4 for v in values) / n:3.0f} %"
              f" | Median {statistics.median(values):.0f}, p90 {ordered[int(0.9 * n)]}, max {ordered[-1]}")  # fmt: skip

    for layout in ("lines", "paragraph"):
        before = after = 0
        problems: list[str] = []
        groups: dict[str, list[int]] = {"Warnungen und Aktualisierungen": [], "  davon hohe Stufen (Severe, Extreme)": [], "Entwarnungen": []}
        plain: list[int] = []
        for row in rows:
            text = compose(row, layout)
            outcome = shorten(text, args.budget, media=args.media, cancel=args.cancel)
            problems += [f"{row['id']}: {p}" for p in check(text, outcome, args.budget)]
            needed = len(outcome.parts)
            if row["msg_type"] == "cancel":
                groups["Entwarnungen"].append(needed)
                continue
            groups["Warnungen und Aktualisierungen"].append(needed)
            if row["severity"] in ("Severe", "Extreme"):
                groups["  davon hohe Stufen (Severe, Extreme)"].append(needed)
            before += utf8_len(" ".join(text.split()))
            after += sum(utf8_len(part) for part in outcome.parts)
            plain.append(len(shorten(text, args.budget, table=EMPTY).parts))
        print(f"\nForm: {'drei Felder auf eigenen Zeilen' if layout == 'lines' else 'alles als ein Absatz'}"
              f" - Budget {args.budget} B, Medienhinweis {args.media}, Entwarnung {args.cancel}")  # fmt: skip
        spread("ohne Kürzen, nur aufgeteilt", plain)
        for name, values in groups.items():
            spread(name, values)
        print(f"  Bytes: {before} -> {after} = {100 * after / max(1, before):.0f} % | Verstöße gegen die Grundregeln: {len(problems)}")
        for problem in problems[:5]:
            print("   !", problem)

    # The same texts cut into dynamic labels: do the pieces come back together?
    same = different = 0
    for row in rows:
        text = compose(row, "lines")
        if utf8_len(text) > 6000:
            continue
        expected = shorten(text, args.budget, media=args.media, cancel=args.cancel).parts
        got = shorten(labels(text), args.budget, media=args.media, cancel=args.cancel, wrap_bytes=128).parts
        same += got == expected
        different += got != expected
    print(f"\nIn Stücken von 128 Bytes übertragen (dynamische Labels) und wieder zusammengesetzt: gleiches Ergebnis bei {same} von {same + different}"
          f" = {100 * same / max(1, same + different):.1f} %")

    if args.show:
        import random

        random.seed(4)
        for row in random.sample([r for r in rows if r["msg_type"] != "cancel"], args.show):
            text = compose(row, "lines")
            outcome = shorten(text, args.budget, media=args.media, cancel=args.cancel)
            print(f"\n--- {row['severity']} {(row['sent'] or '')[:10]} | {utf8_len(text)} B -> {len(outcome.parts)} Nachricht(en)")
            for number, part in enumerate(outcome.parts, 1):
                print(f"  ({number}) [{utf8_len(part)} B] {part}")


from shortener.blocks import Table  # noqa: E402

EMPTY = Table(version="none", blocks=(), by_first={})

if __name__ == "__main__":
    main()
