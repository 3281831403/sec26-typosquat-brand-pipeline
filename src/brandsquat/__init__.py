"""Brand lookalike triage pipeline.

Stages exchange plain dicts.  The shapes below are the public contract::

    Record = {"id": int, "ts": int, "brand": str, "candidate": str, "source": str}
    Hit    = {"id": int, "ts": int, "brand": str, "verdict": str}
    Spec   = {"brand": str, "verdict": str, "limit": int}

Verdict names are exact, lookalike and clear.  Abstract work is counted by the
caller supplied Tally object: a stage charges one unit per item it touches, and
no module keeps a module level counter, so accounting stays reproducible.
"""

__all__ = ["Tally", "__version__"]

__version__ = "1"


class Tally:
    """Accumulates abstract work units."""

    __slots__ = ("cost",)

    def __init__(self):
        self.cost = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.cost += amount

    def reset(self):
        self.cost = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(cost=%d)" % self.cost
