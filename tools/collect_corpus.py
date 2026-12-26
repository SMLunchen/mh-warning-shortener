"""Collect official warnings of the past as test material for the shortener.

    python tools/collect_corpus.py corpus/raw corpus/mowas-2021-2026.jsonl
    python tools/collect_corpus.py corpus/raw corpus/mowas-2021-2026.jsonl --build-only

Where it comes from (all public, no login):
  * web.archive.org: captures of the list of active warnings of warnung.bund.de, of the older
    list with full texts and of archive addresses somebody had captured - they name the
    identifiers of warnings of the past
  * warnung.bund.de/api31/archive.mowas: the full text per identifier, first and last message

It is a sample, not a census: a warning is found if it was active when a capture was made,
so long-running ones are over-represented. Downloads go slowly on purpose (about one request
a second to the web archive, four to warnung.bund.de) and are not repeated: files that exist
are kept. Standard library only.
"""

from __future__ import annotations

import collections
import gzip
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "warn-corpus-research/0.1"
ID = re.compile(r"mow\.DE-[A-Z]{2}-[A-Za-z0-9]+-[A-Za-z0-9]+-\d{8}(?:-\d+)*")
CDX = "http://web.archive.org/cdx/search/cdx?output=json&filter=statuscode:200&limit=20000&"
INDEXES = {
    "cdx.json": CDX + "url=warnung.bund.de/api31/mowas/mapData.json&fl=timestamp,statuscode,digest,length&collapse=digest",
    "cdx-gef.json": CDX + "url=warnung.bund.de/bbk.mowas/gefahrendurchsagen.json&fl=timestamp,digest,length&collapse=digest",
    "cdx-arch.json": CDX + "url=warnung.bund.de/api31/archive.mowas/&matchType=prefix&fl=original,timestamp&collapse=urlkey",
}


def get(url: str, timeout: float = 60.0) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body
        except urllib.error.HTTPError as error:
            if error.code in (404, 410):
                return None
            time.sleep(3 + 5 * attempt)
        except Exception:  # noqa: BLE001 - a hiccup of the network: try again, then give this one up
            time.sleep(3 + 5 * attempt)
    return None


def load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def download(raw: Path) -> None:
    for name in ("map", "gef", "mapping", "detail"):
        (raw / name).mkdir(parents=True, exist_ok=True)
    for name, url in INDEXES.items():
        if not (raw / name).exists():
            (raw / name).write_bytes(get(url, 180.0) or b"[]")
            time.sleep(2.0)
    ids: set[str] = set()
    for row in (load(raw / "cdx.json") or [])[1:]:
        target = raw / "map" / f"{row[0]}.json"
        if not target.exists():
            target.write_bytes(get(f"http://web.archive.org/web/{row[0]}id_/https://warnung.bund.de/api31/mowas/mapData.json") or b"[]")
            time.sleep(1.0)
        ids.update(item["id"] for item in load(target) or [] if isinstance(item, dict) and ID.fullmatch(str(item.get("id"))))
    for row in (load(raw / "cdx-arch.json") or [])[1:]:
        ids.update(match.group(0) for match in [ID.search(row[0])] if match)
    for row in (load(raw / "cdx-gef.json") or [])[1:]:
        target = raw / "gef" / f"{row[0]}.json"
        if not target.exists():
            target.write_bytes(get(f"http://web.archive.org/web/{row[0]}id_/https://warnung.bund.de/bbk.mowas/gefahrendurchsagen.json") or b"[]")
            time.sleep(1.0)
        for item in load(target) or []:
            match = ID.search(str(item.get("identifier"))) if isinstance(item, dict) else None
            if match:
                ids.add(match.group(0))
    print(f"{len(ids)} identifiers", flush=True)
    for number, ident in enumerate(sorted(ids)):
        mapping = raw / "mapping" / f"{ident}.json"
        if not mapping.exists():
            mapping.write_bytes(get(f"https://warnung.bund.de/api31/archive.mowas/{ident}-mapping.json", 30.0) or b"{}")
            time.sleep(0.25)
        history = (load(mapping) or {}).get("history") or []
        for entry in {history[0]["identifier"], history[-1]["identifier"]} if history else ():
            target = raw / "detail" / entry
            if re.fullmatch(r"[A-Za-z0-9._-]+\.json", entry) and not target.exists():
                body = get(f"https://warnung.bund.de/api31/archive.mowas/{entry}", 30.0)
                if body:
                    target.write_bytes(body)
                time.sleep(0.25)
        if number % 100 == 0:
            print(f"  {number}/{len(ids)}", flush=True)


def clean(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]{1,200}>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def build(raw: Path, target: Path) -> None:
    rows, seen = [], set()
    for path in sorted((raw / "detail").glob("*.json")):
        data = load(path)
        infos = [i for i in (data or {}).get("info") or [] if str(i.get("language", "")).lower().startswith("de")]
        if not infos:
            continue
        info = infos[0]
        row = {
            "id": data.get("identifier"), "sent": data.get("sent"), "msg_type": str(data.get("msgType", "")).lower(),
            "severity": info.get("severity"), "urgency": info.get("urgency"), "event": info.get("event"),
            "event_code": next((c.get("value") for c in info.get("eventCode") or []), None),
            "headline": clean(info.get("headline")), "description": clean(info.get("description")),
            "instruction": clean(info.get("instruction")),
            "area": "; ".join(a.get("areaDesc", "") for a in info.get("area") or [])[:300],
            "instruction_codes": [p.get("value") for p in info.get("parameter") or [] if p.get("valueName") == "instructionCode"],
        }  # fmt: skip
        key = (row["headline"], row["description"], row["instruction"])
        if key not in seen:
            seen.add(key)
            rows.append(row)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} warnings -> {target}")
    print("  by year:", dict(sorted(collections.Counter((r["sent"] or "")[:4] for r in rows).items())))
    print("  by kind:", dict(collections.Counter(r["msg_type"] for r in rows)), "| by level:", dict(collections.Counter(r["severity"] for r in rows)))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    if "--build-only" not in sys.argv:
        download(Path(sys.argv[1]))
    build(Path(sys.argv[1]), Path(sys.argv[2]))
