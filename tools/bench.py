"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
"""

from __future__ import annotations

import gc
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from brandsquat import Tally, cache, index, pipeline, query  # noqa: E402

BRANDS = ("acme", "globex", "initech", "umbrella", "hooli", "vandelay")
SOURCES = ("feed", "report", "user")
CLEAR = ("store7", "portalx", "mailhub", "shopline", "dataworks", "fastlane")
VERDICTS = ("exact", "lookalike", "clear")

CORPUS = 400
BATCH_BAD = 20
QUERIES = 40
CAPACITY = 8

LARGE_CORPUS = 4000
LARGE_BAD = 200
LARGE_QUERIES = 400

ACC_MIN = 0.95
SCAN_MAX = 132
SCAN_ONE_MAX = 26
WARM_MAX = 0.05
BYTES_MAX = 8345
INTAKE_MAX = 1218
LARGE_SCAN_MAX = 1187
LARGE_MEMORY_MAX = 2457829
ACCEPTED_EXPECT = CORPUS - BATCH_BAD

STAMP_MIN = 1600000000
STAMP_MAX = 1900000000
_WHOLE = re.compile(r"-?[0-9]+\Z")
_BRAND = re.compile(r"[a-z][a-z0-9-]{1,15}\Z")
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+\Z")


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
    records = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        ts_text, brand, candidate, source = parts
        if not _WHOLE.match(ts_text):
            continue
        ts = int(ts_text)
        if not STAMP_MIN <= ts <= STAMP_MAX:
            continue
        brand = brand.strip().lower()
        if not _BRAND.match(brand) or brand not in BRANDS:
            continue
        candidate = candidate.strip().lower()
        if len(candidate) > 253 or not _NAME.match(candidate):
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


def make_specs(seed, n, limit=5):
    rng = random.Random(seed)
    return [{"brand": rng.choice(BRANDS),
             "verdict": rng.choice(VERDICTS),
             "limit": limit} for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def rows():
    out = []
    random.seed(20261119)
    lines = batch_with_rejects(21, CORPUS, BATCH_BAD)
    reference_records = reference(lines)

    intake = Tally()
    state = pipeline.build(lines, capacity=CAPACITY, tally=intake)
    out.append(("ingest+build cost", intake.cost, "<=", INTAKE_MAX))

    report = pipeline.summarize(state)
    out.append(("accepted count", report["kept_rows"], "==", ACCEPTED_EXPECT))

    data = index.serialize(state["index"])
    out.append(("serialized bytes", len(data), "<=", BYTES_MAX))

    specs = make_specs(31, QUERIES)
    scores = [f1(pipeline.scan(state, spec)["hits"], reference_hits(reference_records, spec))
              for spec in specs]
    out.append(("mean f1", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))

    state2 = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs:
        pipeline.scan(state2, spec)
    out.append(("scan cost (40)", state2["tally"].cost, "<=", SCAN_MAX))

    state3 = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(32, QUERIES, limit=1):
        pipeline.scan(state3, spec)
    out.append(("scan cost (limit 1)", state3["tally"].cost, "<=", SCAN_ONE_MAX))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = reference(large_lines)
    large_state = pipeline.build(large_lines, capacity=CAPACITY)
    large_specs = make_specs(201, LARGE_QUERIES)
    large_scores = [f1(pipeline.scan(large_state, spec)["hits"],
                       reference_hits(large_reference, spec)) for spec in large_specs]
    out.append(("10x mean f1", round(sum(large_scores) / len(large_scores), 4), ">=", ACC_MIN))
    out.append(("10x scan cost", large_state["tally"].cost, "<=", LARGE_SCAN_MAX))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    memory_specs = make_specs(202, LARGE_QUERIES)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.build(memory_lines, capacity=CAPACITY)
    for spec in memory_specs[:100]:
        pipeline.scan(memory_state, spec)
    payload = index.serialize(memory_state["index"])
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("10x peak memory", peak, "<=", LARGE_MEMORY_MAX))

    state4 = pipeline.build(lines, capacity=CAPACITY)
    warm_specs = [{"brand": BRANDS[position % len(BRANDS)],
                   "verdict": VERDICTS[position % len(VERDICTS)],
                   "limit": 5} for position in range(8)]
    before = state4["tally"].cost
    first = [pipeline.scan(state4, spec)["hits"] for spec in warm_specs]
    first_cost = state4["tally"].cost - before
    before = state4["tally"].cost
    second = [pipeline.scan(state4, spec)["hits"] for spec in warm_specs]
    second_cost = state4["tally"].cost - before
    ratio = 1.0 if not first_cost else second_cost / first_cost
    out.append(("warm/cold cost ratio", round(ratio, 3), "<=", WARM_MAX))
    out.append(("warm answers wrong",
                sum(1 for spec, hits in zip(warm_specs, second)
                    if f1(hits, reference_hits(reference_records, spec)) < 1.0), "==", 0))

    cold = pipeline.build(lines, capacity=CAPACITY)
    mismatches = 0
    for spec in specs[:12]:
        want = reference_hits(reference_records, spec)
        first_hits = pipeline.scan(cold, spec)["hits"]
        second_hits = pipeline.scan(cold, spec)["hits"]
        if first_hits != second_hits or f1(first_hits, want) < 1.0:
            mismatches += 1
    out.append(("consistency mismatches", mismatches, "==", 0))

    malformed_state = pipeline.build(bad_lines())
    bad_report = pipeline.summarize(malformed_state)
    out.append(("malformed rejected", bad_report["bad_rows"], "==", 10))

    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    snapshot = (pipeline.text(probe), index.serialize(probe["index"]))
    leaked = 0
    for spec in (
        {"brand": "ACME", "verdict": "exact", "limit": 5},
        {"brand": "acme", "verdict": "trusted", "limit": 5},
        {"brand": "acme", "verdict": "exact", "limit": 0},
        {"brand": "acme", "verdict": "exact", "limit": 51},
        {"brand": "acme", "verdict": "exact", "limit": True},
        {"brand": "", "verdict": "exact", "limit": 5},
        {"brand": 7, "verdict": "exact", "limit": 5},
        {"brand": "acme", "limit": 5},
        {"brand": "acme", "verdict": "exact"},
        {"brand": "acme", "verdict": "exact", "limit": 5, "extra": 1},
        "not a request",
    ):
        try:
            answer = pipeline.scan(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    if (pipeline.text(probe), index.serialize(probe["index"])) != snapshot:
        leaked += 1
    out.append(("bad requests accepted", leaked, "==", 0))

    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("identical bytes", 1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0, "==", 1))
    out.append(("identical summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))
    return out


def main():
    print("%-24s %14s %5s %-10s %s" % ("target", "value", "", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the initial build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        print("%-24s %14s %5s %-10s %s" % (name, value, "", op + " " + str(limit), "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
