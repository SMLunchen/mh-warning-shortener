"""Shortening an official warning text for radio messages, without a language model.

What happens, in this order:

1. A text that fits one message as it is stays as it is.
2. Standard sentences are replaced by their short forms from the table (blocks.json).
   Sentences of the table that say nothing to do are left out.
3. A few fixed openings are left out (announcement of the sender, notes for editors,
   bare pointers to further information).
4. An all-clear keeps its heading and what reassures; the instructions of the warning it
   ends are not repeated.
5. The result is laid out in the order heading - instructions - everything else and cut
   into messages at sentence borders.

Everything that is not in the table stays word for word. Nothing is rephrased here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .blocks import Table, table as default_table
from .text import Segment, normalise, split, utf8_len

LEAD, ACTION, CALM, MEDIA, FREE = "LEAD", "ACTION", "CALM", "MEDIA", "FREE"
_LABEL = {"action": ACTION, "calm": CALM, "media": MEDIA}

R_UNCHANGED = "R-FITS-UNCHANGED"
R_INFO = "R-INFO-DROPPED"
R_MEDIA = "R-MEDIA-DROPPED"
R_CANCEL_ACTIONS = "R-CANCEL-ACTIONS-DROPPED"
R_CANCEL_TEXT = "R-CANCEL-TEXT-DROPPED"
R_CANCEL_OPENING = "R-CANCEL-OPENING-DROPPED"
R_EDITORIAL = "R-EDITORIAL-DROPPED"
R_ANNOUNCEMENT = "R-ANNOUNCEMENT-DROPPED"
R_MORE_INFO = "R-MORE-INFO-DROPPED"
R_DUPLICATE = "R-DUPLICATE-DROPPED"
R_MEDIA_ONCE = "R-MEDIA-POINTER-ONCE"
R_ORDER = "R-INSTRUCTIONS-FIRST"
R_SPLIT = "R-SPLIT-INTO-PARTS"

# 'Dies ist die Entwarnung zur Warnung "<title>" vom 11.09.2025 10:59:55 gesendet durch <sender>. Die Warnung ist aufgehoben.'
_CANCEL_OPENING = re.compile(
    r"Dies ist die Entwarnung zur Warnung\s+[\"„“»](?P<title>[^\n]{1,300}?)[\"“”«]\s+vom\s+\d[\s\S]{0,300}?Die Warnung ist aufgehoben\.",
)
_ANNOUNCEMENT = re.compile(r"^es folgt eine\b[^.!?]{0,200}[.:]?$")
_MORE_INFO = re.compile(r"^(weitere|nähere|aktuelle|zusätzliche) (informationen|infos|hinweise)\b")
_EDITORIAL = re.compile(r"^(redaktioneller hinweis|hinweis für die redaktion)\b")
_PHONE = re.compile(r"\d[\d /-]{4,}\d")


@dataclass(frozen=True)
class Piece:
    """One piece of a message and the place in the original it stands for."""

    label: str
    text: str
    start: int
    end: int
    rule: str | None = None  # id of the table entry the text was replaced by


@dataclass
class Outcome:
    parts: list[str] = field(default_factory=list)
    pieces: list[list[Piece]] = field(default_factory=list)  # per part
    dropped: list[tuple[str, int, int]] = field(default_factory=list)  # rule, start, end
    rules: list[str] = field(default_factory=list)
    cancel: bool = False


def _glue(previous: Piece, following: Piece) -> str:
    last = previous.text.rstrip()[-1:]
    if previous.label == LEAD:
        return " " if last in ".!?:" else ": "
    if previous.label != FREE:
        return "; " if following.label != FREE else ". "
    return " " if last in ".!?:;," else "; "


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _chunks(piece: Piece, room: int, budget: int) -> list[Piece]:
    """A piece that is longer than a message, cut at word borders. Nothing is left out."""
    out: list[Piece] = []
    text = piece.text
    limit = room
    while text:
        if utf8_len(text) <= limit:
            out.append(Piece(piece.label, text, piece.start, piece.end, piece.rule))
            break
        cut = max(1, len(text.encode("utf-8")[:limit].decode("utf-8", "ignore")))
        space = text.rfind(" ", 0, cut + 1)
        if space > 0:
            cut = space
        # Every chunk points at the whole sentence it is cut from.
        out.append(Piece(piece.label, text[:cut].rstrip(), piece.start, piece.end, piece.rule))
        text = text[cut:].lstrip()
        limit = budget
    return out


def _pack(pieces: list[Piece], budget: int) -> tuple[list[str], list[list[Piece]]]:
    parts: list[str] = []
    held: list[list[Piece]] = []
    for piece in pieces:
        if parts and held[-1]:
            joined = parts[-1] + _glue(held[-1][-1], piece) + piece.text
            if utf8_len(joined) <= budget:
                parts[-1] = joined
                held[-1].append(piece)
                continue
        text = piece.text if piece.label in (LEAD, FREE) else _capital(piece.text)
        if utf8_len(text) <= budget:
            parts.append(text)
            held.append([piece])
            continue
        for chunk in _chunks(piece, budget, budget):
            parts.append(chunk.text)
            held.append([chunk])
    return parts, held


def _regions(text: str, segments: list[Segment]) -> tuple[list[tuple[str, int, int]], re.Match[str] | None]:
    """Stretches that are left out as a whole: the fixed opening of an all-clear, notes for editors."""
    regions: list[tuple[str, int, int]] = []
    opening = _CANCEL_OPENING.search(text)
    if opening:
        regions.append((R_CANCEL_OPENING, opening.start(), opening.end()))
    # "Redaktioneller Hinweis: ... Text:" - instructions to broadcasters, closed by a line "Text:".
    lines: dict[int, list[Segment]] = {}
    for segment in segments:
        lines.setdefault(segment.line, []).append(segment)
    numbers = sorted(lines)
    for index, number in enumerate(numbers):
        if not _EDITORIAL.match(normalise(lines[number][0].of(text))):
            continue
        for later in numbers[index : index + 7]:
            closing = normalise(lines[later][-1].of(text))
            if later != number and closing in ("text:", "text"):
                regions.append((R_EDITORIAL, lines[number][0].start, lines[later][-1].end))
                break
    return regions, opening


def shorten(text: str, budget: int, media: str = "keep", cancel: str = "lead", table: Table | None = None,
            wrap_bytes: int | None = None) -> Outcome:  # fmt: skip
    """The messages a warning text becomes. ``budget``: UTF-8 bytes one message may hold.

    ``media``: "keep" or "drop" the standard pointers to radio and other media.
    ``cancel``: what an all-clear keeps of its free text - "lead" (heading only) or "all".
    ``wrap_bytes``: the text came in pieces of this size and its line breaks may sit in the
    middle of a sentence (DAB dynamic labels: 128); None if line breaks are meant.
    """
    table = table or default_table()
    outcome = Outcome()
    segments = split(text, wrap_bytes)
    if not segments or budget <= 0:
        return outcome

    regions, opening = _regions(text, segments)
    # A sentence that reaches into such a stretch keeps what lies outside of it (a heading
    # without a full stop runs straight into the opening when the line breaks are gone).
    live: list[Segment] = []
    for segment in segments:
        spans = [(segment.start, segment.end)]
        for _, a, b in regions:
            spans = [piece for x, y in spans for piece in (((x, y),) if y <= a or x >= b else ((x, a), (b, y))) if piece[0] < piece[1]]
        for x, y in spans:
            while x < y and text[x].isspace():
                x += 1
            while y > x and text[y - 1].isspace():
                y -= 1
            if any(ch.isalnum() for ch in text[x:y]):
                live.append(Segment(x, y, segment.line))
    outcome.dropped += [(rule, a, b) for rule, a, b in regions]
    # "Es folgt eine Information der Leitstelle ...:" in front of everything names the sender, not the matter.
    while live and _ANNOUNCEMENT.match(normalise(live[0].of(text))):
        outcome.dropped.append((R_ANNOUNCEMENT, live[0].start, live[0].end))
        live = live[1:]

    # The heading: the first line if the text has several, else the first sentence.
    lead: Piece | None = None
    body = live
    if live:
        first_line = [s for s in live if s.line == live[0].line]
        whole = Segment(first_line[0].start, first_line[-1].end, first_line[0].line).clean(text)
        standard = any(normalise(s.of(text)) in table.by_first for s in first_line)
        if len(first_line) < len(live) and len(first_line) > 1 and utf8_len(whole) <= budget and not standard:
            lead, body = Piece(LEAD, whole, first_line[0].start, first_line[-1].end), live[len(first_line) :]
        elif normalise(live[0].of(text)) not in table.by_first:
            lead, body = Piece(LEAD, live[0].clean(text), live[0].start, live[0].end), live[1:]
    outcome.cancel = bool(opening) or bool(lead and normalise(lead.text).startswith("entwarnung"))
    if opening and not (lead and normalise(lead.text).startswith("entwarnung")):
        # An all-clear without a heading of its own: its opening names the warning it ends.
        if lead:
            body = [Segment(lead.start, lead.end, -1)] + body
        lead = Piece(LEAD, "Entwarnung: " + opening.group("title").strip(), opening.start("title"), opening.end("title"), R_CANCEL_OPENING)

    # Fits one message as it is: nothing is touched.
    if not outcome.cancel and not outcome.dropped:
        verbatim = ([lead] if lead else []) + [Piece(FREE, s.clean(text), s.start, s.end) for s in body]
        parts, held = _pack(verbatim, budget)
        if len(parts) == 1:
            outcome.parts, outcome.pieces, outcome.rules = parts, held, [R_UNCHANGED]
            return outcome

    blocks: list[Piece] = []
    free: list[Piece] = []
    used: list[str] = []
    seen = {normalise(lead.text)} if lead else set()

    def drop(rule: str, start: int, end: int) -> None:
        outcome.dropped.append((rule, start, end))

    index = 0
    while index < len(body):
        segment = body[index]
        wording = normalise(segment.of(text))
        match = None
        for block in table.by_first.get(wording, ()):
            span = body[index : index + len(block.sentences)]
            if len(span) == len(block.sentences) and all(normalise(s.of(text)) == w for s, w in zip(span, block.sentences)):
                match = block
                break
        if match is not None:
            start, end = segment.start, body[index + len(match.sentences) - 1].end
            index += len(match.sentences)
            if match.kind == "info":
                drop(R_INFO, start, end)
            elif match.kind == "media" and media == "drop":
                drop(R_MEDIA, start, end)
            elif outcome.cancel and match.kind != "calm":
                drop(R_CANCEL_ACTIONS, start, end)
            elif normalise(match.short) in seen:
                drop(R_DUPLICATE, start, end)
            elif match.kind == "media" and any(piece.label == MEDIA for piece in blocks):
                drop(R_MEDIA_ONCE, start, end)  # "listen to the radio" is said once, however often the text says it
            else:
                seen.add(normalise(match.short))
                blocks.append(Piece(_LABEL[match.kind], match.short, start, end, match.id))
                used.append(match.id)
            continue
        index += 1
        if _ANNOUNCEMENT.match(wording):
            drop(R_ANNOUNCEMENT, segment.start, segment.end)
        elif _MORE_INFO.match(wording) and not _PHONE.search(wording):
            drop(R_MORE_INFO, segment.start, segment.end)
        elif outcome.cancel and cancel == "lead":
            drop(R_CANCEL_TEXT, segment.start, segment.end)
        elif wording in seen:
            drop(R_DUPLICATE, segment.start, segment.end)
        else:
            seen.add(wording)
            free.append(Piece(FREE, segment.clean(text), segment.start, segment.end))

    ordered = ([lead] if lead else []) + blocks + free
    outcome.parts, outcome.pieces = _pack(ordered, budget)
    rules = list(dict.fromkeys(used + [rule for rule, _, _ in outcome.dropped]))
    if blocks and free and any(b.start > f.start for b in blocks for f in free):
        rules.append(R_ORDER)
    if len(outcome.parts) > 1:
        rules.append(R_SPLIT)
    outcome.rules = rules
    return outcome
