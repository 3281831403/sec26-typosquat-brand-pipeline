"""Intake for candidate domain feeds.

One candidate per line, four tab separated segments:
``ts\tbrand\tcandidate\tsource``.  Feeds are noisy, so intake stays forgiving: a
brand outside the known set is mapped to the first known brand rather than
costing the whole line, and a source name that is not recognised is kept as it
came.
"""

from __future__ import annotations

import re

from . import Tally

BRANDS = ("acme", "globex", "initech", "umbrella", "hooli", "vandelay")
SOURCES = ("feed", "report", "user")

_BRAND = re.compile(r"[a-z][a-z0-9-]{1,15}\Z")
_CANDIDATE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}\Z")


def intake(lines, tally=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order from 0.
    """
    tally = tally if tally is not None else Tally()
    records = []
    reasons = {}
    for line in lines:
        tally.charge(3)
        parts = line.split("\t")
        if len(parts) < 4:
            reasons["bad_fields"] = reasons.get("bad_fields", 0) + 1
            continue
        tally.charge(6)
        ts_text, brand, candidate, source = parts[:4]
        try:
            ts = int(ts_text)
        except ValueError:
            reasons["bad_ts"] = reasons.get("bad_ts", 0) + 1
            continue
        if brand not in BRANDS:
            brand = BRANDS[0]
        if not _CANDIDATE.match(candidate):
            reasons["bad_candidate"] = reasons.get("bad_candidate", 0) + 1
            continue
        records.append(
            {
                "id": len(records),
                "ts": ts,
                "brand": brand,
                "candidate": candidate,
                "source": source,
            }
        )
    return records, reasons
