#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a single native timer capture, including all matched submission controls."""

import statistics

from benchmark_log import fields, gate, run, timer_source


def check(text, require_profile=False):
    source = timer_source(text)
    if require_profile and (not source or not source["gpu"]):
        raise ValueError("expected a profiled GPU timer build")
    records = gate(text, "ps5-timer")
    if len(records) != 10 or records[0] != "[ps5-timer] begin":
        raise ValueError("incomplete or duplicate timer capture")

    clock = fields(records[1], ("clock_delta", "lower_ns", "wall_ns"))
    if not (0 < clock["lower_ns"] <= clock["wall_ns"] and
            clock["lower_ns"] * 95 // 100 <= clock["clock_delta"] <= clock["wall_ns"] * 105 // 100):
        raise ValueError("clock does not track the bracketed interval in nanoseconds")
    names = ("round", "timers", "groups", "draws", "pending", "total_ns",
             "issue_p50_ns", "issue_p95_ns", "issue_p99_ns", "gpu_sum_ns")
    rows = []
    for i, line in enumerate(records[2:]):
        row = fields(line, names)
        timed = (i // 2 + i % 2) % 2
        if (row["round"] != i // 2 or row["timers"] != timed or row["groups"] != 64 or
                row["draws"] != 8 or row["pending"] > 64 * timed or
                (row["gpu_sum_ns"] > 0) != bool(timed) or
                not 0 < row["issue_p50_ns"] <= row["issue_p95_ns"] <=
                row["issue_p99_ns"] <= row["total_ns"]):
            raise ValueError("unmatched controls or invalid timing statistics")
        rows.append(row)
    summary = {}
    for key, flag in (("off", 0), ("on", 1)):
        subset = [row for row in rows if row["timers"] == flag]
        summary[key] = dict(median_total_ns=statistics.median(r["total_ns"] for r in subset),
                            median_issue_p50_ns=statistics.median(r["issue_p50_ns"] for r in subset),
                            pending=sum(r["pending"] for r in subset))
    return dict(timer_source=source, clock=clock, summary=summary, measurements=rows)


if __name__ == "__main__":
    run(check, __doc__, optional_profile=True)
