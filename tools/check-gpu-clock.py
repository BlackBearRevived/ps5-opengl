#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bound the raw GPU clock in Hz from ten bracketed native samples."""

from benchmark_log import fields, gate, run, timer_source


def check(text):
    records = gate(text, "ps5-clock")
    if len(records) != 11 or records[0] != "[ps5-clock] begin":
        raise ValueError("expected one complete clock measurement")
    source = timer_source(text)
    if not source:
        raise ValueError("missing timer build configuration")
    low, high = 1, (1 << 32) - 1
    samples = []
    for index, line in enumerate(records[1:]):
        row = fields(line, ("sample", "ticks", "lower_ns", "upper_ns"))
        ticks, inner, outer = row["ticks"], row["lower_ns"], row["upper_ns"]
        minimum = (20 if index == 9 else 1) * 95_000_000
        if (row["sample"] != index or not 1 < ticks < (1 << 64) or
                not minimum <= inner <= outer < (1 << 64)):
            raise ValueError("invalid sample order, clock progress or CPU interval")
        # Both deltas are differences of quantized reads. Widen each by one
        # unit, then intersect the integer rates consistent with every pair.
        low = max(low, ((ticks - 1) * 1_000_000_000 + outer) // (outer + 1))
        high = min(high, (ticks + 1) * 1_000_000_000 // (inner - 1))
        samples.append(row)
    if low > high:
        raise ValueError("no single supported integer rate fits the raw samples")
    if source["gpu"] and not low <= source["frequency_hz"] <= high:
        raise ValueError(f"configured GPU frequency outside [{low}, {high}] Hz")
    return dict(timer_source=source, minimum_hz=low, maximum_hz=high, samples=samples)


if __name__ == "__main__":
    run(check, __doc__)
