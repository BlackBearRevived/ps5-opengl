#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare matched CPU and GPU timer runs from one PS5 in CPU, GPU, GPU, CPU order."""

import argparse
import importlib
import json
from pathlib import Path
from statistics import median

from benchmark_log import queue_profile, summary

clock = importlib.import_module("check-gpu-clock")
timers = importlib.import_module("check-timers")


def summarize(runs):
    result = {}
    for flag, name in enumerate(("off", "on")):
        rows = [r for run in runs for r in run["measurements"] if r["timers"] == flag]
        # These medians pool round statistics, never individual draws.
        result[name] = dict(rounds=len(rows), pending=sum(r["pending"] for r in rows),
                            groups=sum(r["groups"] for r in rows),
                            **{k: median(r[k] for r in rows) for k in
                               ("total_ns", "issue_p50_ns", "issue_p95_ns", "issue_p99_ns")})
    return result


def compare(logs):
    if len(logs) != 7 or len(set(logs)) != len(logs):
        raise ValueError("expected seven distinct captures")
    probes = [clock.check(logs[i]) for i in (0, 1, 6)]
    if [p["timer_source"]["gpu"] for p in probes] != [0, 0, 1]:
        raise ValueError("expected two unscaled controls and one GPU-enabled confirmation")
    low = max(p["minimum_hz"] for p in probes)
    high = min(p["maximum_hz"] for p in probes)
    hz = probes[-1]["timer_source"]["frequency_hz"]
    if not low <= hz <= high:
        raise ValueError("no common interval containing the configured rate")
    for i in (0, 1, 6):
        q = summary(logs[i], "[ps5-queue-summary]",
                    ("batches", "entries", "submissions", "retired", "blocking", "wait_ns"))
        if any(q[k] != 21 for k in ("batches", "entries", "submissions", "retired", "blocking")):
            raise ValueError("expected one warmup and twenty completed raw clock reads")

    cpu, gpu, queues = [], [], []
    for i, text in enumerate(logs[2:6]):
        enabled = i in (1, 2)
        report = timers.check(text, require_profile=enabled)
        if report["timer_source"] != probes[-1 if enabled else 0]["timer_source"]:
            raise ValueError("wrong comparison order or timer frequency")
        profile = queue_profile(text)
        q, descriptors = profile["queue"], profile["descriptors"]
        # 4,096 profiled draws, 12 query tests, one initial draw and eight clears.
        # The GPU build adds 512 timed endpoints, 48 counter-test endpoints,
        # two reissues and three immediate clock reads.
        if (q["entries"] != 4117 + (565 if enabled else 0) or
                descriptors["hits"] + descriptors["misses"] != 4117 * 3):
            raise ValueError("unexpected draw count or timestamp packet count")
        queues.append(q)
        (gpu if enabled else cpu).append(report)
    return dict(minimum_hz=low, maximum_hz=high, frequency_hz=hz,
                cpu=summarize(cpu), gpu=summarize(gpu), queues=queues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs=7, metavar="LOG",
                        help="two raw clock probes, four timer logs, then a GPU clock confirmation")
    args = parser.parse_args()
    try:
        report = compare([p.read_text() for p in args.logs])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
