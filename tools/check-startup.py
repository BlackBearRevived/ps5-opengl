#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check three matched native startup pairs and report cache traffic per context."""

import statistics

from benchmark_log import fields, gate, run


def check(text, require_profile=False):
    rows = [fields(s, ("pair", "warm", "setup_ns", "link_ns", "draw_ns", "first_ns", "frames",
                       "steady_ns", "peak_ns", "files", "bytes", "pixels", "words"))
            for s in gate(text, "ps5-startup")]
    if len(rows) != 6:
        raise ValueError("expected three pairs")
    for i, row in enumerate(rows):
        if ((row["pair"], row["warm"]) != divmod(i, 2) or row["frames"] != 32 or
                row["words"] != 3 * 4096 or row["pixels"] != 3 or
                row["first_ns"] != sum(row[k] for k in ("setup_ns", "link_ns", "draw_ns")) or
                not row["first_ns"] or not 0 < row["peak_ns"] <= row["steady_ns"] or
                not 0 < row["files"] <= 1024 or not row["files"] <= row["bytes"] <= 65536 * row["files"] or
                (i % 2 and any(row[k] != rows[i-1][k] for k in ("files", "bytes")))):
            raise ValueError("invalid workload, timing or cache occupancy")

    totals = [s for s in text.splitlines() if s.startswith("[ps5-shader-summary]")]
    linked = [s for s in text.splitlines() if s.startswith("[ps5-linked-summary]")]
    slots = [s for s in text.splitlines() if s.startswith("[ps5-shader-slots]")]
    if slots and (not totals or len(slots) != len(rows)):
        raise ValueError("incomplete slot counters")
    if require_profile or totals or linked:
        if len(totals) != len(rows) or len(linked) != len(rows):
            raise ValueError("missing context report")
        previous = {}
        previous_slots = {}
        for index, (row, shader, link) in enumerate(zip(rows, totals, linked)):
            if (not shader.startswith("[ps5-shader-summary] scope=process ") or
                    not link.startswith("[ps5-linked-summary] scope=context ")):
                raise ValueError("incorrect report scope")
            record = fields(shader, ("hits", "compute_hits", "misses", "bypass", "read_bytes",
                                     "writes", "written_bytes", "compilations", "failures",
                                     "lookup_ns", "compile_ns", "longest_ns", "store_ns"), 2)
            diff = {k: v - previous.get(k, 0) for k, v in record.items()}
            if (min(diff.values()) < 0 or diff["failures"] or diff["compute_hits"] > diff["hits"]
                    or diff["compilations"] != diff["misses"] + diff["bypass"]
                    or diff["writes"] > diff["misses"] or (row["warm"] and not diff["compute_hits"])
                    or (not row["warm"] and not diff["writes"])):
                raise ValueError("inconsistent cache counters or absent warm compute hits")
            # A lifetime maximum cannot be converted into an interval maximum by subtraction.
            del diff["longest_ns"]
            row["shader"] = dict(diff, process_longest_ns=record["longest_ns"])
            row["linked"] = fields(link, ("geometry_reuse", "geometry_compiles", "geometry_compile_ns",
                                          "tessellation_reuse", "tessellation_compiles",
                                          "tessellation_compile_ns"), 2)
            if slots:
                line = slots[index]
                if not line.startswith("[ps5-shader-slots] scope=process "):
                    raise ValueError("incorrect slot counter scope")
                current = fields(line, ("second_probes", "second_hits"), 2)
                probes = current["second_probes"] - previous_slots.get("second_probes", 0)
                hits = current["second_hits"] - previous_slots.get("second_hits", 0)
                if not (0 <= hits <= diff["hits"] and hits <= probes <= hits + diff["misses"]):
                    raise ValueError("inconsistent second-slot activity")
                row["shader"].update(second_probes=probes, second_hits=hits)
                previous_slots = current
            previous = record

    summary = {label: {k: statistics.median(r[k] for r in rows[index::2])
                       for k in ("first_ns", "link_ns", "draw_ns", "steady_ns", "peak_ns")}
               for index, label in enumerate(("cold", "warm"))}
    return dict(medians=summary, measurements=rows)


if __name__ == "__main__":
    run(check, __doc__, optional_profile=True)
