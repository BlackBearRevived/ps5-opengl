#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare complete captures from egl_public_gl46_condition on the same console."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from statistics import median

MODES = {-1: "control", 0: "wait", 1: "no_wait", 4: "wait_inverted", 5: "no_wait_inverted"}
METRICS = ("setup_ns", "setup50_ns", "setup95_ns", "mean_ns", "p50_ns", "p95_ns", "p99_ns", "max_ns")


def only(lines, prefix):
    matches = [s for s in lines if s.startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f"expected one record starting with {prefix}")
    return matches[0]


def capture(log):
    lines = log.splitlines()
    if only(lines, "[ps5-opengl-native] gate completed") != "[ps5-opengl-native] gate completed status=0":
        raise ValueError("missing clean return")
    if only(lines, "[ps5-condition] result=") != "[ps5-condition] result=PASS":
        raise ValueError("failed condition check")
    pixels = only(lines, "[ps5-condition] pixels=")
    match = re.fullmatch(r"\[ps5-condition\] pixels=64 optional=8 unconditional=([0-8])", pixels)
    if not match:
        raise ValueError("incomplete pixel coverage")
    results = []
    for line in lines:
        if not line.startswith("[ps5-condition] round="):
            continue
        fields = line.split()[1:]
        row = {k: int(v) for k, v in (s.split("=", 1) for s in fields)}
        if len(fields) != len(row) or set(row) != {"round", "mode", "n", *METRICS}:
            raise ValueError("bad sample record")
        if (row["n"] != 100 or not 0 < row["setup50_ns"] <= row["setup95_ns"] or
                not 0 < row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["max_ns"] or
                not 0 < row["setup_ns"] <= row["mean_ns"] <= row["max_ns"]):
            raise ValueError("inconsistent timings")
        results.append(row)
    if [(r["round"], r["mode"]) for r in results] != [
            (i, m) for i in range(3) for m in (reversed(MODES) if i == 1 else MODES)]:
        raise ValueError("missing, reordered or duplicate round")
    return {"unconditional": int(match[1]), "rounds": results}


def summarize(paths):
    reports = []
    for path in paths:
        data = path.read_bytes()
        reports.append(dict(sha256=hashlib.sha256(data).hexdigest(), **capture(data.decode())))
    if len({r["sha256"] for r in reports}) != len(paths):
        raise ValueError("duplicate capture")
    rows = [row for report in reports for row in report["rounds"]]
    return {"captures": reports, "median_round_statistics": {
        name: {m: median(r[m] for r in rows if r["mode"] == mode) for m in METRICS}
        for mode, name in MODES.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, nargs="+")
    parser.add_argument("--candidate", type=Path, required=True, nargs="+")
    args = parser.parse_args()
    if len(args.baseline) != len(args.candidate):
        parser.error("supply an equal number of baseline and candidate runs")
    try:
        a, b = summarize(args.baseline), summarize(args.candidate)
        if {x["sha256"] for x in a["captures"]} & {x["sha256"] for x in b["captures"]}:
            parser.error("baseline repeated as a candidate")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"baseline": a, "candidate": b}, indent=2))


if __name__ == "__main__":
    main()
