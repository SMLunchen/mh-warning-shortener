"""The table of standard sentences and their short forms."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .text import normalise, split

DATA = Path(__file__).with_name("data") / "blocks.json"
KINDS = ("action", "calm", "media", "info")


@dataclass(frozen=True)
class Block:
    id: str
    kind: str  # action | calm | media | info
    text: str
    short: str  # "" for kind info: the sentence says nothing to do and is left out
    sentences: tuple[str, ...]  # the text cut into sentences, in the form they are compared in


@dataclass(frozen=True)
class Table:
    version: str
    blocks: tuple[Block, ...]
    by_first: dict[str, tuple[Block, ...]]  # first sentence -> blocks beginning with it, longest first


def build(document: dict) -> Table:
    blocks: list[Block] = []
    seen: dict[tuple[str, ...], str] = {}
    for entry in document["blocks"]:
        kind, text, short = entry["kind"], entry["text"], entry["short"]
        if kind not in KINDS:
            raise ValueError(f"{entry['id']}: unknown kind {kind!r}")
        if (kind == "info") != (short == ""):
            raise ValueError(f"{entry['id']}: only a block of kind info has no short form")
        sentences = tuple(normalise(segment.of(text)) for segment in split(text))
        if not sentences:
            raise ValueError(f"{entry['id']}: empty text")
        if sentences in seen:
            raise ValueError(f"{entry['id']}: same wording as {seen[sentences]}")
        seen[sentences] = entry["id"]
        blocks.append(Block(entry["id"], kind, text, short, sentences))
    by_first: dict[str, list[Block]] = {}
    for block in blocks:
        by_first.setdefault(block.sentences[0], []).append(block)
    return Table(
        version=str(document["version"]),
        blocks=tuple(blocks),
        by_first={first: tuple(sorted(found, key=lambda b: -len(b.sentences))) for first, found in by_first.items()},
    )


@lru_cache(maxsize=1)
def table() -> Table:
    return build(json.loads(DATA.read_text(encoding="utf-8")))
