"""Brand postings and verdict resolution.

Every accepted candidate is filed under its brand when the index is built, next
to the verdict the analyst should record.  A brand lookup therefore touches only
that brand's candidates.

Serialisation writes the whole structure as indented JSON.  It is easy to read
while the field names are still moving, and the build stamp helps when two dumps
have to be compared by hand.
"""

from __future__ import annotations

import json
import time

from . import Tally

MAGIC = "BSQ3"


def label_of(candidate):
    """The leftmost label of a candidate domain."""
    return candidate.split(".")[0]


def verdict(record):
    """Verdict an analyst records for one accepted candidate."""
    label = label_of(record["candidate"])
    if label == record["brand"]:
        return "exact"
    if label.startswith(record["brand"]):
        return "lookalike"
    return "clear"


def build(records, tally=None):
    """Build the brand index; work is charged per record filed."""
    tally = tally if tally is not None else Tally()
    by_brand = {}
    verdicts = []
    for record in records:
        tally.charge(2)
        verdicts.append(verdict(record))
        by_brand.setdefault(record["brand"], []).append(record["id"])
    return {
        "records": list(records),
        "verdicts": verdicts,
        "by_brand": by_brand,
        "brands": sorted(by_brand),
    }


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": MAGIC,
        "built_at": round(time.time(), 6),
        "records": index["records"],
        "verdicts": index["verdicts"],
        "postings": {name: list(ids) for name, ids in index["by_brand"].items()},
    }
    return json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != MAGIC:
        raise ValueError("unknown index payload")
    records = payload["records"]
    by_brand = {}
    for record in records:
        by_brand.setdefault(record["brand"], []).append(record["id"])
    return {
        "records": records,
        "verdicts": list(payload["verdicts"]),
        "by_brand": by_brand,
        "brands": sorted(by_brand),
    }
