"""Every real warning of the corpus, if it is there: the budget holds and nothing vanishes."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus" / "mowas-2021-2026.jsonl"
sys.path.insert(0, str(ROOT / "tools"))


@pytest.mark.skipif(not CORPUS.exists(), reason="corpus not present (tools/collect_corpus.py)")
@pytest.mark.parametrize("layout", ["lines", "paragraph"])
def test_real_warnings_keep_the_budget_and_lose_nothing_unreported(layout):
    import evaluate
    from shortener.shorten import shorten

    rows = [json.loads(line) for line in CORPUS.open(encoding="utf-8")]
    assert len(rows) > 1000
    problems, cancels = [], []
    for row in rows:
        text = evaluate.compose(row, layout)
        outcome = shorten(text, 180)
        problems += [f"{row['id']}: {p}" for p in evaluate.check(text, outcome, 180)]
        if row["msg_type"] == "cancel":
            cancels.append(outcome)
    assert problems == []
    # An all-clear is one message that says so and carries no instruction of the warning.
    assert all(len(o.parts) == 1 and o.parts[0].lower().startswith("entwarnung") for o in cancels)
    assert not any("meiden" in o.parts[0].lower().split(": ", 2)[-1] for o in cancels if o.parts[0].count(": ") >= 2)
