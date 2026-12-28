#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rank transfer work by cumulative CPU cost in a profiled PS5 test application."""

import re

from benchmark_log import fields, run

TAG = "[ps5-transfer-summary]"
PATHS = {"read-color", "read-depth", "write-color", "write-depth", "stage-color", "stage-depth",
         "mip-gpu", "mip-depth", "mip-small", "mip-other", "resolve-gpu", "resolve-color",
         "resolve-depth", "blit-cpu", "texture-sync"}
KEYS = ("presents", "calls", "bytes", "ns", "peak_ns", "peak_frame_ns", "peak_frame_calls",
        "peak_frame_bytes", "retired_batches", "peak_frame_batches")


def parse_path(line):
    match = re.match(r"^\[ps5-transfer-summary\] path=(\S+) ", line)
    if not match or match[1] not in PATHS:
        raise ValueError("unknown transfer path")
    name = match[1]
    p = fields(line, KEYS, 2)
    peaks = (("peak_frame_calls", "calls"), ("peak_frame_bytes", "bytes"),
             ("peak_frame_ns", "ns"), ("peak_frame_batches", "retired_batches"))
    if (not p["calls"] or max(p.values()) >= 2**64 or
            (name != "texture-sync" and p["retired_batches"]) or
            not p["peak_ns"] <= p["ns"] <= p["peak_ns"] * p["calls"] or
            any(p[k] > p[total] or (p[k] and not p["presents"]) for k, total in peaks)):
        raise ValueError("invalid transfer counters")
    return name, p


def check(text):
    exits = [line for line in text.splitlines() if line.startswith("[ps5-opengl-native] gate completed")]
    if (exits != ["[ps5-opengl-native] gate completed status=0"] or
            re.search(r"\[ps5-gallium\] draw(?:-rejected| dropped)", text)):
        raise ValueError("incomplete or failed native test")

    # Context teardown may report the same process-wide totals more than
    # once. A CPU flush summary terminates each block of transfer totals.
    reports = 0
    last, current, flushes = {}, {}, {}
    for line in text.splitlines():
        if line.startswith(TAG):
            name, row = parse_path(line)
            if name in current:
                raise ValueError("duplicate transfer path")
            current[name] = row
        elif line.startswith("[ps5-cpu-flush-summary]"):
            newer = fields(line, ("calls", "bytes"))
            if (max(newer.values()) >= 2**64 or
                    any(newer[k] < value for k, value in flushes.items())):
                raise ValueError("invalid CPU flush totals")
            flushes = newer
            if not current and not last:
                continue
            if len({row["presents"] for row in current.values()}) != 1:
                raise ValueError("inconsistent presentation counts")
            for name, old in last.items():
                if name not in current or any(current[name][k] < old[k] for k in KEYS):
                    raise ValueError("incomplete or decreasing transfer totals")
            last, current = current, {}
            reports += 1
        elif current:
            raise ValueError("missing end of transfer snapshot")
    if current or not last:
        raise ValueError("incomplete or missing transfer counters")
    presents = next(iter(last.values()))["presents"]
    ranking = sorted(last, key=lambda name: (-last[name]["ns"], name))
    return dict(snapshots=reports, presents=presents, by_cpu_ns=ranking, paths=last,
                cpu_flushes=flushes)


if __name__ == "__main__":
    run(check, __doc__)
