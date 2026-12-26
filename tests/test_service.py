import hashlib
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from shortener.service import BadRequest, Handler, process
from shortener.text import utf8_len
from tests.test_shorten import FIRE


def request(text, max_parts=None, **constraints):
    limits = {"max_utf8_bytes": 200, "reserved_utf8_bytes": 20, "language": "de-DE", "allow_new_facts": False, **constraints}
    if max_parts is not None:
        limits["max_parts"] = max_parts
    return {
        "schema_version": "1.0", "job_id": "0b6c1f0e-1111-4222-8333-444455556666",
        "alert": {"revision": 3, "warning": {"original_text": text}},
        "input_sha256": hashlib.sha256((text or "").encode("utf-8")).hexdigest(), "constraints": limits,
    }  # fmt: skip


def test_one_message_allowed_and_two_needed_is_said_openly():
    answer = process(request(FIRE))
    assert answer["status"] == "over_budget" and answer["incomplete"] and answer["parts_needed"] == 2
    assert answer["summary"] == answer["parts"][0] and len(answer["parts"]) == 1
    assert answer["summary_utf8_bytes"] == utf8_len(answer["summary"]) <= 180
    assert answer["critical_omissions"] and answer["critical_omissions"][0].startswith("FREE@[")
    assert answer["job_id"] == "0b6c1f0e-1111-4222-8333-444455556666" and answer["input_revision"] == 3
    assert answer["method"] == "block_table" and answer["ruleset_version"] and answer["model_id"] is None


def test_two_messages_allowed_gives_a_complete_candidate():
    answer = process(request(FIRE, max_parts=2))
    assert answer["status"] == "candidate" and not answer["incomplete"] and answer["critical_omissions"] == []
    assert len(answer["parts"]) == 2 and answer["summary"] == answer["parts"][0]
    assert all(utf8_len(part) <= 180 for part in answer["parts"])
    for span in answer["evidence_spans"]:
        assert 0 <= span["start"] < span["end"] <= len(FIRE) and span["label"] in ("LEAD", "ACTION", "CALM", "MEDIA", "FREE")
    assert "BBK-ISC-087" in answer["applied_rules"] and answer["schema_version"] == "1.1"
    # The aim of the operator is known and a miss is said, not hidden.
    missed = process(request(FIRE, max_parts=4, target_parts=1))
    assert missed["status"] == "candidate" and any("Ziel von 1 Nachrichten verfehlt: 2 nötig" in note for note in missed["diagnostics"]["notes"])
    assert not any("Ziel" in note for note in process(request(FIRE, max_parts=4, target_parts=2))["diagnostics"]["notes"])
    # What was left out is named with its reason and its wording, for the person who reads the result.
    assert "Weggelassen – sagt nichts zu tun (R-INFO-DROPPED): „Wir informieren Sie, wenn die Gefahr vorüber ist.“" in missed["diagnostics"]["notes"]


def test_text_from_dynamic_labels_is_put_together_again():
    from tests.test_shorten import wrapped

    text = "Lage in Musterstadt\n" + "Die Feuerwehr bittet alle Anwohner der Hauptstraße, die Fenster zu schließen und im Haus zu bleiben. " * 3
    plain = process(request(text, max_parts=4))
    labels = request(wrapped(text), max_parts=4)
    labels["alert"]["warning"]["text_origin"] = "dls"
    assert process(labels)["parts"] == plain["parts"] and "; " not in " ".join(plain["parts"])
    # The same pieces without the word of the gateway that they are pieces: breaks count as meant.
    assert process(request(wrapped(text), max_parts=4))["parts"] != plain["parts"]


def test_what_cannot_be_handled_is_named():
    assert process(request(""))["status"] == "unsupported"
    assert process(request(FIRE, language="en"))["status"] == "unsupported"
    assert process(request(FIRE, max_utf8_bytes=50, reserved_utf8_bytes=20))["status"] == "over_budget"
    wrong = request(FIRE)
    wrong["input_sha256"] = "0" * 64
    assert process(wrong)["status"] == "error"
    only_info = process(request("Wir informieren Sie, wenn die Gefahr vorüber ist.\n" * 6))
    assert only_info["status"] == "no_summary" and only_info["summary"] is None and only_info["summary_utf8_bytes"] == 0
    with pytest.raises(BadRequest):
        process({"job_id": "nope"})


def test_the_answer_matches_the_schema_of_the_gateway():
    jsonschema = pytest.importorskip("jsonschema")
    from pathlib import Path

    schema = json.loads((Path(__file__).parent.parent / "contracts" / "processor-response-v1.schema.json").read_text(encoding="utf-8"))
    for answer in (process(request(FIRE)), process(request(FIRE, max_parts=3)), process(request("")), process(request("Kurz."))):
        jsonschema.Draft202012Validator(schema).validate(answer)


def test_over_http():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        health = json.loads(urllib.request.urlopen(base + "/healthz", timeout=5).read())
        assert health["status"] == "ok" and health["blocks"] >= 100
        body = json.dumps(request(FIRE, max_parts=2)).encode("utf-8")
        call = urllib.request.Request(base + "/api/v1/process", data=body, headers={"Content-Type": "application/json"})
        answer = json.loads(urllib.request.urlopen(call, timeout=5).read())
        assert answer["status"] == "candidate" and len(answer["parts"]) == 2
        bad = urllib.request.Request(base + "/api/v1/process", data=b"{not json", headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(bad, timeout=5)
        assert error.value.code == 400
    finally:
        server.shutdown()
