"""Public checks for the brand lookalike triage pipeline.

The batch is generated here, so a failure is reproducible.  Nothing here
measures a budget; these checks pin the contract the counted targets rest on:
what a batch reports about itself, what a hit looks like, which candidate shapes
count as lookalikes, that a malformed line never reaches the payload list, and
that the run summary carries every fixed entry.
"""

from __future__ import annotations

import json
import random

from brandsquat import pipeline

BRANDS = ("acme", "globex", "initech", "umbrella", "hooli", "vandelay")
SOURCES = ("feed", "report", "user")
CLEAR = ("store7", "portalx", "mailhub", "shopline", "dataworks", "fastlane")
VERDICTS = ("exact", "lookalike", "clear")

EXPECTED_FIELDS = {
    "kept_rows", "bad_rows", "bad_reasons", "indexed", "brand_count",
    "asked", "found", "cached", "missed", "busiest_brands", "format",
}

STAMP_MIN = 1600000000
STAMP_MAX = 1900000000


def make_lines(seed, n):
    rng = random.Random(seed)
    stamp = 1700000000
    lines = []
    for _ in range(n):
        stamp += rng.randint(9, 37)
        brand = rng.choice(BRANDS)
        roll = rng.random()
        if roll < 0.22:
            label = brand
        elif roll < 0.40:
            label = rng.choice(("login-", "secure-", "my")) + brand
        elif roll < 0.55:
            label = brand[:-1] + rng.choice("0123456789")
        elif roll < 0.70:
            label = brand + rng.choice("sx")
        elif roll < 0.85:
            label = brand[1] + brand[0] + brand[2:]
        else:
            label = rng.choice(CLEAR)
        candidate = label + ".example"
        source = rng.choices(SOURCES, weights=(0.6, 0.3, 0.1))[0]
        if rng.random() < 0.12:
            brand = brand.upper()
        if rng.random() < 0.12:
            candidate = candidate.upper()
        if rng.random() < 0.10:
            source = source.upper()
        lines.append("%d\t%s\t%s\t%s" % (stamp, brand, candidate, source))
    return lines


def bad_lines():
    """Ten malformed lines, one or more per refusal reason."""
    return [
        "no-tabs-at-all",
        "1700000000\tacme\tacme.example",
        "1700000000\tacme\tacme.example\tfeed\textra",
        "170000000\tacme\tacme.example\tfeed",
        "1550000000\tacme\tacme.example\tfeed",
        "1700000000\t\tacme.example\tfeed",
        "1700000000\tacme\tacme..example\tfeed",
        "1700000000\tacme\tacme.example\tmail",
        "1700000000\tacme\tacme.example\tFEED!",
        "1700000000\tacme\tacme example\tfeed",
    ]


def malformed_7():
    """Seven malformed lines, one per refusal reason."""
    return [
        "broken",
        "1700000000\tacme\tacme.example\tfeed\textra",
        "1550000000\tacme\tacme.example\tfeed",
        "1700000000\t\tacme.example\tfeed",
        "1700000000\tacme\tacme..example\tfeed",
        "1700000000\tacme\tacme.example\tmail",
        "1700000000\tacme\tacme.example\tFEED!",
    ]


def distance(left, right):
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, 1):
        current = [row]
        for column, right_char in enumerate(right, 1):
            current.append(min(previous[column] + 1, current[column - 1] + 1,
                               previous[column - 1] + (left_char != right_char)))
        previous = current
    return previous[-1]


def fold(label):
    return label.translate(str.maketrans("0135", "oles"))


def verdict(record):
    label = record["candidate"].split(".")[0]
    brand = record["brand"]
    if label == brand:
        return "exact"
    folded = fold(label)
    if folded == brand or brand in label or brand in folded:
        return "lookalike"
    if distance(folded, brand) <= 2:
        return "lookalike"
    return "clear"


def reference(lines):
    """Independent reading of a batch, used as ground truth."""
    import re

    brand_ok = re.compile(r"[a-z][a-z0-9-]{1,15}\Z")
    name_ok = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")
    whole = re.compile(r"-?[0-9]+\Z")
    records = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        ts_text, brand, candidate, source = parts
        if not whole.match(ts_text):
            continue
        ts = int(ts_text)
        if not STAMP_MIN <= ts <= STAMP_MAX:
            continue
        brand = brand.strip().lower()
        if not brand_ok.match(brand) or brand not in BRANDS:
            continue
        candidate = candidate.strip().lower()
        if len(candidate) > 253 or not name_ok.match(candidate):
            continue
        source = source.strip().lower()
        if source not in SOURCES:
            continue
        records.append({"id": len(records), "ts": ts, "brand": brand,
                        "candidate": candidate, "source": source})
    return records


def reference_hits(records, spec):
    wanted = [record for record in records
              if record["brand"] == spec["brand"]
              and verdict(record) == spec["verdict"]]
    wanted.sort(key=lambda record: (-record["ts"], record["id"]))
    return [{"id": record["id"], "ts": record["ts"], "brand": record["brand"],
             "verdict": spec["verdict"]} for record in wanted[: spec["limit"]]]


def busiest_brand(records):
    counts = {}
    for record in records:
        counts[record["brand"]] = counts.get(record["brand"], 0) + 1
    return max(sorted(counts), key=lambda name: counts[name])


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["kept_rows"] == 46
    assert report["bad_rows"] == 10
    assert report["indexed"] == 46
    assert sum(report["bad_reasons"].values()) == 10


def test_hit_shape_and_order():
    lines = make_lines(12, 220)
    records = reference(lines)
    state = pipeline.build(lines)
    brand = busiest_brand(records)
    spec = {"brand": brand, "verdict": "lookalike", "limit": 5}
    answer = pipeline.scan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list)
    for hit in hits:
        assert set(hit) == {"id", "ts", "brand", "verdict"}
        assert isinstance(hit["id"], int) and not isinstance(hit["id"], bool)
        assert hit["brand"] == brand
        assert hit["verdict"] == "lookalike"
    assert hits == reference_hits(records, spec)


def test_lookalike_shapes():
    lines = ["1700000000\tacme\tacme.example\tfeed",
             "1700000001\tacme\tacm3.example\tfeed",
             "1700000002\tacme\tcame.example\tfeed",
             "1700000003\tacme\tmyacme.example\tfeed",
             "1700000004\tacme\tacne.example\tfeed",
             "1700000005\tacme\tzzz.example\tfeed"]
    records = reference(lines)
    state = pipeline.build(lines)
    spec = {"brand": "acme", "verdict": "lookalike", "limit": 10}
    assert pipeline.scan(state, spec)["hits"] == reference_hits(records, spec)
    clear = {"brand": "acme", "verdict": "clear", "limit": 10}
    assert pipeline.scan(state, clear)["hits"] == reference_hits(records, clear)
    exact = {"brand": "acme", "verdict": "exact", "limit": 10}
    assert pipeline.scan(state, exact)["hits"] == reference_hits(records, exact)


def test_malformed_lines_do_not_reach_payload():
    good = make_lines(14, 24)
    lines = good[:12] + malformed_7() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["kept_rows"] == 24
    assert report["bad_rows"] == 7
    assert report["indexed"] == 24
    assert sum(report["bad_reasons"].values()) == 7


def test_summary_schema_complete():
    lines = make_lines(15, 60)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["format"] == "3"
    assert report["kept_rows"] == 60
    assert isinstance(report["busiest_brands"], list)
    assert len(report["busiest_brands"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["kept_rows"] == 60
