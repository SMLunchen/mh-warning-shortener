"""The shortener as an AUX processor of the MeshHessen DAB+ Warning Gateway.

Speaks the gateway's processor interface (API v1: ``POST /api/v1/process``, ``GET /healthz``).
Standard library only, no outgoing connections, no credentials, no state. The warning text is
untrusted input: it is compared with fixed sentences and patterns and never interpreted.

More than one message
---------------------
The interface of the gateway knows one text per answer (``summary``). This processor also
returns ``parts``: the messages in the order they are to be sent, each within the byte budget.

* The request allows several messages (``constraints.max_parts`` >= 2) and the result needs
  no more than that: ``status = candidate``, ``summary`` is the first message, ``parts`` are all.
  ``constraints.target_parts`` is what the result should have if it can; this service has no
  way to condense further and says so in ``diagnostics.notes`` when it misses the target.
* The result needs more messages than allowed - also when the gateway does not send
  ``max_parts`` and one message is all there is: ``status = over_budget``, ``incomplete = true``,
  ``summary`` is the first message, ``parts`` the allowed ones, ``critical_omissions`` says what
  is missing. Nothing is cut silently.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .blocks import table
from .shorten import shorten
from .text import utf8_len

PROCESSOR_ID = "mh-warning-shortener"
METHOD = "block_table"
SCHEMA_VERSION = "1.1"  # the processor interface with results of several messages (parts)
MAX_BODY_BYTES = 512 * 1024
MAX_TEXT_CHARS = 20000
MIN_BUDGET = 40  # bytes: below this no message says anything
MAX_PARTS_LIMIT = 10
# Why something was left out, in the words of the person who reads the result.
REASONS = {
    "R-INFO-DROPPED": "sagt nichts zu tun",
    "R-MEDIA-DROPPED": "Verweis auf die Medien, abgeschaltet",
    "R-MEDIA-POINTER-ONCE": "Verweis auf die Medien ist schon genannt",
    "R-CANCEL-ACTIONS-DROPPED": "Anweisung der beendeten Warnung",
    "R-CANCEL-TEXT-DROPPED": "Text der beendeten Warnung",
    "R-CANCEL-OPENING-DROPPED": "Vorspann der Entwarnung",
    "R-EDITORIAL-DROPPED": "Hinweis für Redaktionen",
    "R-ANNOUNCEMENT-DROPPED": "Ankündigung des Absenders",
    "R-MORE-INFO-DROPPED": "bloßer Verweis auf weitere Informationen",
    "R-DUPLICATE-DROPPED": "Wiederholung",
}
DLS_LABEL_BYTES = 128  # what one DAB dynamic label holds; the gateway puts a line break between labels

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class BadRequest(ValueError):
    pass


def _check(request: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(request, dict):
        raise BadRequest("request body must be a JSON object")
    if not isinstance(request.get("job_id"), str) or not _UUID.match(request["job_id"]):
        raise BadRequest("job_id must be a UUID")
    alert = request.get("alert")
    if not isinstance(alert, dict) or not isinstance(alert.get("revision"), int):
        raise BadRequest("alert with an integer revision is required")
    warning = alert.get("warning")
    if not isinstance(warning, dict):
        raise BadRequest("alert.warning is required")
    constraints = request.get("constraints")
    if not isinstance(constraints, dict):
        raise BadRequest("constraints are required")
    for key in ("max_utf8_bytes", "reserved_utf8_bytes"):
        value = constraints.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise BadRequest(f"constraints.{key} must be a non-negative integer")
    if not isinstance(request.get("input_sha256"), str):
        raise BadRequest("input_sha256 is required")
    text = warning.get("original_text")
    if text is not None and not isinstance(text, str):
        raise BadRequest("original_text must be a string or null")
    return text or "", constraints


def process(request: Any, media: str = "keep", cancel: str = "lead") -> dict[str, Any]:
    """Pure function: request object in, response object out."""
    started = time.perf_counter()
    text, constraints = _check(request)
    notes: list[str] = []
    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "job_id": request["job_id"],
        "input_revision": request["alert"]["revision"],
        "input_sha256": request["input_sha256"],
        "status": "error",
        "method": METHOD,
        "processor_id": PROCESSOR_ID,
        "processor_version": __version__,
        "model_id": None,
        "model_version": None,
        "ruleset_version": table().version,
        "applied_rules": [],
        "summary": None,
        "summary_utf8_bytes": 0,
        "parts": [],
        "parts_needed": 0,
        "language": None,
        "incomplete": False,
        "critical_omissions": [],
        "evidence_spans": [],
        "diagnostics": {"runtime_ms": 0, "confidence": None, "notes": notes},
    }

    def done(status: str) -> dict[str, Any]:
        result["status"] = status
        result["summary_utf8_bytes"] = utf8_len(result["summary"]) if result["summary"] is not None else 0
        result["diagnostics"]["runtime_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return result

    if hashlib.sha256(text.encode("utf-8")).hexdigest() != request["input_sha256"]:
        notes.append("input_sha256 passt nicht zu alert.warning.original_text")
        return done("error")
    if not text.strip():
        notes.append("Kein Originaltext: nur Signal")
        return done("unsupported")
    if len(text) > MAX_TEXT_CHARS:
        notes.append("Text länger, als dieser Processor annimmt")
        return done("unsupported")
    language = constraints.get("language")
    if isinstance(language, str) and not language.lower().startswith("de"):
        notes.append(f"Die Tabelle der Standardsätze ist deutsch, verlangt ist {language}")
        return done("unsupported")
    result["language"] = language if isinstance(language, str) else None

    budget = constraints["max_utf8_bytes"] - constraints["reserved_utf8_bytes"]
    if budget < MIN_BUDGET:
        notes.append(f"Ein Budget von {budget} Bytes ist für eine Nachricht zu klein (mindestens {MIN_BUDGET})")
        return done("over_budget")
    allowed = constraints.get("max_parts")
    allowed = allowed if isinstance(allowed, int) and not isinstance(allowed, bool) and allowed >= 1 else 1
    allowed = min(allowed, MAX_PARTS_LIMIT)
    target = constraints.get("target_parts")
    target = min(allowed, target) if isinstance(target, int) and not isinstance(target, bool) and target >= 1 else allowed

    # Text from dynamic labels comes in pieces of 128 bytes with a line break between them.
    wrap = DLS_LABEL_BYTES if request["alert"]["warning"].get("text_origin") == "dls" else None
    outcome = shorten(text, budget, media=media, cancel=cancel, wrap_bytes=wrap)
    result["applied_rules"] = outcome.rules[:100]
    result["parts_needed"] = len(outcome.parts)
    for rule, start, end in outcome.dropped[:40]:
        quote = " ".join(text[start:end].split())
        quote = quote if len(quote) <= 90 else quote[:87].rstrip() + " …"
        notes.append(f"Weggelassen – {REASONS.get(rule, rule)} ({rule}): „{quote}“")
    if not outcome.parts:
        notes.append("Nach dem Entfernen der Standardsätze ohne Inhalt bleibt nichts übrig")
        return done("no_summary")

    sent = outcome.parts[:allowed]
    result["summary"] = sent[0]
    result["parts"] = sent
    result["evidence_spans"] = [
        {"start": piece.start, "end": piece.end, "label": piece.label} for pieces in outcome.pieces[:allowed] for piece in pieces
    ][:500]  # fmt: skip
    if len(outcome.parts) > target:
        # Said, not hidden: this service cannot condense the free text of a warning.
        notes.append(f"Ziel von {target} Nachrichten verfehlt: {len(outcome.parts)} nötig. Der freie Text bleibt im Wortlaut.")
    if len(outcome.parts) <= allowed:
        return done("candidate")
    result["incomplete"] = True
    result["critical_omissions"] = [
        f"{piece.label}@[{piece.start},{piece.end})" for pieces in outcome.pieces[allowed:] for piece in pieces
    ][:100]  # fmt: skip
    notes.append(f"Braucht {len(outcome.parts)} Nachrichten zu je {budget} Bytes, erlaubt sind {allowed}.")
    return done("over_budget")


# --------------------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = f"{PROCESSOR_ID}/{__version__}"
    protocol_version = "HTTP/1.1"
    media = "keep"
    cancel = "lead"

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            self._send(200, {"status": "ok", "processor_id": PROCESSOR_ID, "processor_version": __version__, "method": METHOD,
                             "ruleset_version": table().version, "blocks": len(table().blocks),
                             "media": self.media, "cancel": self.cancel})  # fmt: skip
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/v1/process":
            self._send(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send(411, {"error": "Content-Length required"})
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._send(413, {"error": "request too large"})
            return
        try:
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            self._send(200, process(request, self.media, self.cancel))
        except (UnicodeDecodeError, ValueError) as exc:
            self._send(400, {"error": str(exc)[:200]})
        except Exception:  # noqa: BLE001 - never leak details of untrusted input handling
            self._send(500, {"error": "internal error"})

    def log_message(self, fmt: str, *args: Any) -> None:
        # No request bodies and no warning texts in the log.
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))


def _choice(name: str, allowed: tuple[str, ...], default: str) -> str:
    value = os.environ.get(name, default)
    if value not in allowed:
        raise SystemExit(f"{name} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def serve() -> None:
    port = int(os.environ.get("PROCESSOR_PORT", "8080"))
    Handler.media = _choice("SHORTENER_MEDIA", ("keep", "drop"), "keep")
    Handler.cancel = _choice("SHORTENER_CANCEL", ("lead", "all"), "lead")
    Handler.timeout = 15  # seconds per socket operation
    table()  # a broken table stops the start, not the first warning
    server = ThreadingHTTPServer((os.environ.get("PROCESSOR_BIND", "0.0.0.0"), port), Handler)
    server.daemon_threads = True
    sys.stderr.write(f"{PROCESSOR_ID} {__version__} table={table().version} blocks={len(table().blocks)} "
                     f"media={Handler.media} cancel={Handler.cancel} listening on :{port}\n")  # fmt: skip
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
