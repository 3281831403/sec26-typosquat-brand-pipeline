"""End to end wiring.

``build`` turns a batch of raw feed lines into the state every later call works
against; ``scan`` answers one request; ``summarize`` and ``text`` expose the run
summary.

The intake is fed one line at a time so a very large feed never has to be
materialised twice, which keeps peak memory flat when a feed is replayed.
"""

from __future__ import annotations

from . import Tally
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, tally=None):
    """Build the state for a batch of raw lines."""
    tally = tally if tally is not None else Tally()
    records = []
    reasons = {}
    for line in lines:
        kept, dropped = ingest_mod.intake([line], tally=tally)
        records.extend(kept)
        for code, count in dropped.items():
            reasons[code] = reasons.get(code, 0) + count
    for position, record in enumerate(records):
        record["id"] = position
    index_obj = index_mod.build(records, tally=tally)
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "tally": Tally(),
        "stats": {
            "accepted": len(lines),
            "rejected": 0,
            "reject_reasons": reasons,
            "requests": 0,
            "hits": 0,
        },
    }


def scan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``."""
    hits = query_mod.run(state["index"], state["cache"], spec, tally=state["tally"])
    state["stats"]["requests"] += 1
    state["stats"]["hits"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
