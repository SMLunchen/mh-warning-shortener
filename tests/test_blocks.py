import json
import re

import pytest

from shortener.blocks import DATA, build, table
from shortener.text import utf8_len


def test_table_loads_and_every_entry_is_usable():
    found = table()
    assert len(found.blocks) >= 100 and found.version
    assert len({block.id for block in found.blocks}) == len(found.blocks)
    for block in found.blocks:
        assert block.kind in ("action", "calm", "media", "info")
        assert (block.short == "") == (block.kind == "info"), block.id
        assert utf8_len(block.short) <= 120, block.id  # a short form always fits a message
        assert block.kind == "info" or utf8_len(block.short) < utf8_len(block.text), block.id


def test_short_forms_keep_what_must_not_get_lost():
    # A negation, a restriction and every number of the instruction itself survive.
    for block in table().blocks:
        if block.kind == "info":
            continue
        # What follows "damit" is the reason for an instruction, not the instruction.
        instruction, short = re.sub(r",\s*damit\b[^.!?]*", "", block.text.casefold()), block.short.casefold()
        if re.search(r"\b(nicht|kein|keine|keinen)\b", instruction) and "ohne sich selbst" not in instruction:
            assert re.search(r"\b(nicht|kein|keine|meiden|vermeiden|fernbleiben)\b", short), (block.id, block.short)
        if re.search(r"\bohne sich selbst\b", instruction):
            assert "ohne" in short, block.id
        if re.search(r"\bnur\b", instruction):
            assert "nur" in short, (block.id, block.short)
        for number in re.findall(r"\d+", block.text):
            assert number in block.short, (block.id, number)


def test_a_broken_table_is_refused():
    good = json.loads(DATA.read_text(encoding="utf-8"))
    entry = dict(good["blocks"][0])
    with pytest.raises(ValueError):
        build({"version": "x", "blocks": [entry, dict(entry, id="again")]})  # same wording twice
    with pytest.raises(ValueError):
        build({"version": "x", "blocks": [dict(entry, kind="action", short="")]})
    with pytest.raises(ValueError):
        build({"version": "x", "blocks": [dict(entry, kind="whatever")]})
