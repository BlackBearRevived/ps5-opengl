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


def profile(text, rows):
    """Audit lifetime totals including the zero, half and clamped controls."""
    def summary(tag, keys):
        lines = [line for line in text.splitlines() if line.startswith(tag + " ")]
        if len(lines) != 1:
            raise ValueError(f"missing or duplicate {tag}")
        fields = lines[0].split()[1:]
        if len(fields) != len(keys) or not all(
                re.fullmatch(key + r"=[0-9]+", item) for key, item in zip(keys, fields)):
            raise ValueError(f"bad {tag} fields")
        return {key: int(field.split("=")[1]) for key, field in zip(keys, fields)}

    cpu = summary("[ps5-indirect-summary]", ("calls", "records", "maps", "map_cycles",
                                            "decode_cycles", "draw_cycles", "total_cycles"))
    queue = summary("[ps5-queue-summary]", ("batches", "entries", "submissions", "retired",
                                           "blocking", "wait_ns"))
    reuse = summary("[ps5-descriptor-reuse]", ("hits", "misses", "retained"))
    calls = sum(row["samples"] + 3 for row in rows)
    records = sum(row["n"] // 2 + row["n"] * (row["samples"] + 1) for row in rows)
    # The count-only control maps no commands.
    if (cpu["calls"] != calls or cpu["records"] != records or
            cpu["maps"] != 2 * calls - len(rows) or
            min(cpu[k] for k in ("map_cycles", "decode_cycles", "draw_cycles")) <= 0 or
            cpu["total_cycles"] != sum(cpu[k] for k in ("map_cycles", "decode_cycles", "draw_cycles"))):
        raise ValueError("invalid indirect command accounting")
    if not (0 < queue["batches"] == queue["retired"] <= queue["submissions"] <= queue["entries"]
            and queue["blocking"] <= queue["retired"] and (queue["blocking"] or not queue["wait_ns"])):
        raise ValueError("inconsistent queue retirement")
    if reuse["retained"] > 768 or not reuse["hits"] or not reuse["misses"]:
        raise ValueError("invalid descriptor high-water count")
    return dict(cpu=cpu, queue=queue, descriptors=reuse)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--require-profile", action="store_true",
                        help="require complete map, decode, queue and descriptor counters")
    args = parser.parse_args()
    try:
        data = args.log.read_bytes()
        text = data.decode()
        rows = check(text)
        result = dict(log_sha256=hashlib.sha256(data).hexdigest(), measurements=rows)
        if args.require_profile or "[ps5-indirect-summary]" in text:
            result["profile"] = profile(text, rows)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
