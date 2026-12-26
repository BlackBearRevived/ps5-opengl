#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a profiled, deferred egl_public_gl46_indirect run and export its timing rows."""
import argparse
import hashlib
import json
from pathlib import Path
import re

COLUMNS = ("n", "indexed", "gpu", "span", "samples", "producer_ns", "submit_ns", "finish_ns",
           "p50_ns", "p95_ns", "p99_ns", "max_ns")
PREFIX = "[ps5-indirect] "


def check(text):
    lines = text.splitlines()
    group = [line[len(PREFIX):] for line in lines if line.startswith(PREFIX)]
    returns = [line for line in lines if line.startswith("[ps5-opengl-native] gate completed")]
    if len(group) != 18 or group[0] != "begin" or group[-1] != "result=PASS" or returns != [
            "[ps5-opengl-native] gate completed status=0"]:
        raise ValueError("missing, failed or duplicate native gate")
    if re.search(r"\[ps5-gallium\] draw(?:-rejected| dropped)", text):
        raise ValueError("the driver rejected commands despite the pixel results")
    expected = [(n, indexed, gpu) for n in (2, 64, 1024, 8192)
                for indexed in range(2) for gpu in range(2)]
    results = []
    for (n, indexed, gpu), line in zip(expected, group[1:-1]):
        fields = line.split()
        row = {key: int(value) for key, value in (item.split("=", 1) for item in fields)}
        if len(fields) != len(COLUMNS) or tuple(row) != COLUMNS or (
                row["n"], row["indexed"], row["gpu"]) != (n, indexed, gpu):
            raise ValueError("invalid or reordered measurements")
        if row["span"] != (n - 1) * 32 + (20 if indexed else 16):
            raise ValueError("wrong command span")
        samples = {2: 100, 64: 100, 1024: 8, 8192: 3}
        if (row["samples"] != samples[n] or min(row[k] for k in COLUMNS[5:8]) < 0 or
                not 0 < row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["max_ns"]):
            raise ValueError("missing or inconsistent timing data")
        results.append(row)
    # Limit controls are 0, n/2 and n+1 (clamped to n), followed by full groups.
    # Every eighth command at indices 3 and 5 draws zero vertices or instances.
    def visible(count):
        return sum(index % 8 not in (3, 5) for index in range(count))

    eligible = sum(visible(row["n"] // 2) + (row["samples"] + 1) * visible(row["n"])
                   for row in results)
    expected_summary = (f"[ps5-batch-summary] config gpu-present=1 multidraw=1 deferred=1 "
                        f"eligible={eligible} reject-input=0 reject-shader=0 reject-query=0 "
                        "reject-framebuffer=0 reject-depth=0 reject-vertex=0 reject-texture=0 profile=1")
    if [line for line in lines if "[ps5-batch-summary]" in line] != [expected_summary]:
        raise ValueError("missing or inconsistent profiled batch counters")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        data = args.log.read_bytes()
        rows = check(data.decode())
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(log_sha256=hashlib.sha256(data).hexdigest(), measurements=rows), indent=2))


if __name__ == "__main__":
    main()
