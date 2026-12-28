#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate a native transfer capture and rank completed operations by median latency."""

from benchmark_log import fields, gate, run
from transfer_profile import parse_path

CASES = ("rgba8", "inset", "depth", "resolve", "mipmap")


def check(text):
    records = gate(text, "ps5-transfer")
    if len(records) != 6 or records[0] != "[ps5-transfer] begin":
        raise ValueError("missing or duplicate transfer cases")
    rows = []
    for name, line in zip(CASES, records[1:]):
        if not line.startswith(f"[ps5-transfer] case={name} "):
            raise ValueError("unexpected or reordered case")
        r = fields(line, ("samples", "warmup", "width", "height", "p50_ns", "p95_ns", "max_ns"), 2)
        size = (503, 245) if name == "inset" else (512, 256)
        if (r["samples"] != 32 or r["warmup"] != 3 or (r["width"], r["height"]) != size
                or not 0 < r["p50_ns"] <= r["p95_ns"] <= r["max_ns"]):
            raise ValueError("invalid workload or timing distribution")
        rows.append(dict(case=name, **r))

    paths = {}
    for line in text.splitlines():
        if not line.startswith("[ps5-transfer-summary]"):
            continue
        name, p = parse_path(line)
        if name in paths or p["presents"]:
            raise ValueError("repeated path or unexpected presentation")
        paths[name] = p

    # Verification reads are outside the timed regions but count toward traffic.
    iterations = 32 + 3
    for name, minimum in (("read-depth", 512 * 256), ("read-color", 512 * 256 + 503 * 245)):
        if name not in paths or paths[name]["bytes"] < minimum * 4 * iterations:
            raise ValueError("missing readback traffic")
    for prefix, count in (("resolve-", 1), ("mip-", 9)):
        if sum(p["calls"] for name, p in paths.items() if name.startswith(prefix)) != iterations * count:
            raise ValueError("incomplete resolve or mip chain")
    order = [r["case"] for r in sorted(rows, key=lambda r: r["p50_ns"], reverse=True)]
    return dict(descending_median=order, measurements=rows, paths=paths)


if __name__ == "__main__":
    run(check, __doc__)
