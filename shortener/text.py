"""Cutting a warning text into sentences, and comparing sentences.

Positions are Unicode code point indices into the text as it was received, so that every
piece of the result can be traced back to the place it came from.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_ABBREVIATIONS = (
    "z. b.", "z.b.", "bzw.", "ca.", "nr.", "u. a.", "u.a.", "d. h.", "d.h.", "ggf.", "str.", "tel.", "evtl.",
    "inkl.", "usw.", "etc.", "dr.", "st.", "o. ä.", "o.ä.", "s. o.", "s.o.", "i. d. r.", "bspw.", "vgl.", "i. a.",
    "i.a.", "a. d.", "a.d.", "b. w.", "min.", "max.", "mind.", "tgl.", "ect.",
)  # fmt: skip
_BULLET = re.compile(r"^(?:[-•*–·▪►+]+\s*(?=[^\W\d])|[-•*–·▪►+]+\s+|\d{1,2}[.)]\s+)")
_CLOSERS = "\"'”“)»"


@dataclass(frozen=True)
class Segment:
    """One sentence (or one line without a sentence end) of the original text."""

    start: int
    end: int
    line: int  # number of the line it stands in, counted from 0

    def of(self, text: str) -> str:
        """The sentence as it stands in the text - with the line break of a wrapped line."""
        return text[self.start : self.end]

    def clean(self, text: str) -> str:
        """The sentence for a message: white space, a wrapped line included, is one blank."""
        return " ".join(text[self.start : self.end].split())


def utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def normalise(sentence: str) -> str:
    """The form in which two sentences are compared: wording counts, typography does not."""
    text = unicodedata.normalize("NFC", sentence)
    text = text.replace("\u00a0", " ").replace("\u00ad", "")
    text = re.sub(r"[‐‑‒–—]", "-", text)
    text = re.sub(r"[“”„»«]", '"', text)
    text = re.sub(r"[‘’‚]", "'", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = _BULLET.sub("", text)
    return text.casefold()


def _lines(text: str, wrap_bytes: int | None) -> list[tuple[int, str]]:
    """Lines of the text with their position; wrapped lines are put together again.

    A text that came in pieces of a fixed size (DAB dynamic labels: 128 bytes) has a line
    break wherever a piece was full - in the middle of a sentence as well. Such a break is
    told from a meant one by the room that was left: if the first word of the next line would
    not have fitted, the line was full and the sentence goes on.
    """
    lines: list[tuple[int, str]] = []
    position = 0
    previous: str | None = None
    for line in text.split("\n"):
        start = position
        position += len(line) + 1
        word = line.split(None, 1)[0] if line.strip() else ""
        wrapped = (
            wrap_bytes is not None and previous is not None and previous.strip() and word
            and utf8_len(previous.strip()) + 1 + utf8_len(word) > wrap_bytes
        )  # fmt: skip
        if wrapped:
            begin, held = lines[-1]
            lines[-1] = (begin, held + "\n" + line)
        else:
            lines.append((start, line))
        previous = line
    return lines


def split(text: str, wrap_bytes: int | None = None) -> list[Segment]:
    """Sentences of the text, in order, without the white space and list marks around them.

    A line break ends a sentence - except the break of a wrapped line (``wrap_bytes``, see
    above). Inside a line a full stop, exclamation or question mark ends one - unless it
    belongs to an abbreviation, a date or an initial, or the text goes on in lower case.
    Where it is unclear, nothing is cut: two sentences that stay together lose nothing, a
    sentence cut in two could.
    """
    segments: list[Segment] = []
    for line_number, (line_start, line) in enumerate(_lines(text, wrap_bytes)):
        start = 0
        n = len(line)

        def close(end: int, start: int = 0) -> None:
            s, e = start, end
            while s < e and line[s].isspace():
                s += 1
            while e > s and line[e - 1].isspace():
                e -= 1
            mark = _BULLET.match(line[s:e])
            if mark:
                s += mark.end()
            if e > s and any(ch.isalnum() for ch in line[s:e]):
                segments.append(Segment(line_start + s, line_start + e, line_number))

        i = 0
        while i < n:
            if line[i] in ".!?":
                j = i + 1
                while j < n and line[j] in ".!?" + _CLOSERS:
                    j += 1
                at_end = j >= n
                boundary = at_end or line[j].isspace()
                if boundary and not at_end:
                    rest = line[j:].lstrip()
                    following = rest[:1]
                    # German sentences begin with a capital, a digit or a quotation mark.
                    if following and (following.islower() or following in "(,;:-–/"):
                        boundary = False
                if boundary and line[i] == "." and j == i + 1 and not at_end:
                    head = line[start:j].lower()
                    token = (re.search(r"(\S+)$", line[start:i]) or re.match("", "")).group(0)
                    if any(head.endswith(abbreviation) for abbreviation in _ABBREVIATIONS):
                        boundary = False
                    elif token.isdigit():
                        boundary = False  # "am 22. Dezember", "im 3. Stock"
                    elif len(token) == 1 and token.isalpha():
                        boundary = False  # an initial
                if boundary:
                    close(j, start)
                    start = j
                    i = j
                    continue
            i += 1
        close(n, start)
    return segments
