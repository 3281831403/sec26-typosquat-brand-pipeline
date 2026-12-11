"""Request checking and hit assembly.

A request carries a brand, a verdict name and a limit.  Checking stays shallow on
purpose: the caller is the analyst entry point, the three values are already
typed there, and a deep check would duplicate that work.  What the check does
guarantee is that a request reaching :func:`run` carries a brand, a verdict name
and an integer limit.

Assembly walks the accepted candidates, keeps those filed under the brand,
orders newest first and trims to the limit before the verdict test is applied,
so a narrow verdict never has to look at more entries than the caller asked for.
"""

from __future__ import annotations

from . import Tally


def check(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    brand = spec.get("brand")
    if not isinstance(brand, str) or not brand:
        return False, "bad_brand"
    name = spec.get("verdict")
    if not isinstance(name, str):
        return False, "bad_verdict"
    limit = spec.get("limit")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    return True, ""


def run(index, cache, spec, tally=None):
    """Assemble hits for an already checked request."""
    tally = tally if tally is not None else Tally()
    brand = spec["brand"]
    wanted = spec["verdict"]
    limit = spec["limit"]
    key = "%s|%d" % (brand, limit)
    hits = cache.get(key)
    if hits is not None:
        return hits
    hits = []
    for record in index["records"]:
        tally.charge(1)
        if record["brand"] == brand:
            hits.append(
                {
                    "id": record["id"],
                    "ts": record["ts"],
                    "brand": record["brand"],
                    "verdict": index["verdicts"][record["id"]],
                }
            )
    hits.sort(key=lambda item: (-item["ts"], item["id"]))
    del hits[limit:]
    kept = [hit for hit in hits if hit["verdict"] == wanted]
    cache.put(key, kept)
    return kept
