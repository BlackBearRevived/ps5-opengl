#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate one complete native window receipt and print sanitized interval data."""
import argparse
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(line):
    values = {}
    for token in line.split()[1:]:
        key, sep, value = token.partition("=")
        if not sep:
            continue
        require(key not in values, f"duplicate field {key}")
        values[key] = int(value) if value.isdecimal() else value
    return values


def check(text, seconds=0):
    require(0 <= seconds <= 10800, "invalid duration")
    lines = text.splitlines()
    events = [line for line in lines if line.startswith("[ps5-stability] ")]
    require(events and events[0] == f"[ps5-stability] begin seconds={seconds} cache_dir=0",
            "wrong duration, shader cache setting or incomplete log")
    require(sum(" begin " in event for event in events) == 1, "multiple launches")
    require(events[-1] == "[ps5-stability] result=PASS" and
            not any("FAIL" in event for event in events), "window test failed")
    require([line for line in lines if "[ps5-opengl-native] gate completed" in line] ==
            ["[ps5-opengl-native] gate completed status=0"], "missing clean return")
    modes = [(1920, 1080, 120)] if seconds else [
        (w, h, hz) for w, h in ((1920, 1080), (2560, 1440), (3840, 2160))
        for hz in (60, 120)]
    labels = [("start", 0)]
    expected = []
    for i, (w, h, rate) in enumerate(modes):
        for interval in ([0] if seconds else [0, 1]):
            sample = 2 * i + interval
            labels.append(("warm", sample))
            labels.extend(("soak", n) for n in range(1, seconds // 60 + 1))
            labels.append(("end", sample))
            expected.append((i, f"{w}x{h}", rate, interval))
        labels.append(("closed", i))

    def get(prefix):
        return [fields(line) for line in lines if line.startswith(prefix)]

    def samples(prefix):
        rows = get(prefix + " phase=")
        require([(r["phase"], r["sample"]) for r in rows] == labels,
                f"{prefix} samples missing, repeated or out of order")
        return rows

    fences = samples("[ps5-stability]")
    heap = samples("[ps5-opengl-heap]")
    gpu = samples("[ps5-opengl-gpu-memory]")
    previous = 0
    initial = fences[0]["created"]
    warm = closed = None
    require(initial == 0, "fence counters did not start at zero")
    for f, h, g in zip(fences, heap, gpu):
        require(f["created"] == f["freed"] >= previous, "unbalanced or regressing fence counters")
        previous = f["created"]
        require(h["failures"] == h["ambiguous_zero_reallocs"] == 0, "heap accounting failure")
        require(g["failures"] == g["invalid"] == 0, "direct memory accounting failure")
        if f["phase"] not in {"start", "closed"}:
            require(h["state"] == 2 and h["blocks"] > 0 and h["live_bytes"] > 0, "inactive heap")
            require(g["allocations"] > 0 and g["mappings"] > 0 and
                    g["direct_bytes"] > 0 and g["mapped_bytes"] > 0, "inactive GPU counters")
        cpu = (h["blocks"], h["live_bytes"])
        direct = (g["allocations"], g["direct_bytes"], g["mappings"], g["mapped_bytes"])
        if f["phase"] in {"start", "closed"}:
            require(not any(direct), "live GPU allocations or mappings outside a session")
            if f["phase"] == "closed":
                require(closed in (None, cpu), "post-teardown heap changed across sessions")
                closed = cpu
        elif f["phase"] == "warm":
            warm = (cpu, direct)
            at_warm = previous
        else:
            require(warm == (cpu, direct), "live allocations changed after warm-up")
            if f["phase"] == "end":
                require(previous > at_warm, "missing fence activity")
    require(previous > 0, "no fence activity measured")
    opens = get("[ps5-stability] open ")
    ready = get("[ps5-stability] ready ")
    closes = get("[ps5-stability] close ")
    require(len(opens) == len(ready) == len(closes) == len(modes), "incomplete lifecycle")
    for i, (w, h, rate) in enumerate(modes):
        mode = f"{w}x{h}"
        require(opens[i] == dict(index=i, mode=mode, requested=rate), "wrong request")
        require(ready[i]["index"] == i and ready[i]["actual"] == mode and
                ready[i]["hz"] in {60, rate} and ready[i]["first_us"] > 0, "invalid acquisition")
        require(closes[i] == dict(index=i, ok=1), "failed close")
    # Guarded reopen happens at first acquisition after a successful HFR close.
    # A denied high-refresh request does not arm the guard.
    order = [line for line in lines if line.startswith(("[ps5-stability] open ",
             "[ps5-stability] ready ", "[ps5-output-reopen]", "[ps5-stability] close "))]
    reopen = []
    for i in range(len(modes)):
        require(order and order.pop(0).startswith(f"[ps5-stability] open index={i} "),
                "open out of sequence")
        if i and ready[i - 1]["hz"] == 120:
            require(order and order.pop(0) == "[ps5-output-reopen] settle_ms=5000 result=00000000",
                    "missing HFR reopen or failed wait")
            require(ready[i]["first_us"] >= 5000000, "HFR reopen returned early")
            reopen.append(i)
        require(order and order.pop(0).startswith(f"[ps5-stability] ready index={i} "),
                "unexpected HFR reopen or missing acquisition")
        require(order and order.pop(0).startswith(f"[ps5-stability] close index={i} "),
                "close out of sequence")
    require(not order, "unexpected lifecycle event")
    rows = get("[ps5-stability] index=")
    require(len(rows) == len(expected), "incomplete interval matrix")
    for row, key in zip(rows, expected):
        require(tuple(row[k] for k in ("index", "mode", "requested", "interval")) == key,
                "unexpected or repeated interval")
        require(row["hz"] == ready[key[0]]["hz"], "refresh changed")
        require(0 < row["timed_us"] <= row["wall_us"] and
                0 <= row["late"] <= row["frames"], "invalid timing")
        require(0 <= row["p50_us"] <= row["p95_us"] <= row["p99_us"] <= 100000
                and row["max_us"] > 0 and row["p99_us"] < row["max_us"] + 100,
                "invalid percentiles")
        require(row["frames"] > 0 if seconds else row["frames"] == 90, "invalid frame count")
        require(row["wall_us"] >= seconds * 1000000, "run ended early")
        row["fps"] = round(row["frames"] * 1000000 / row["timed_us"], 2)
    minutes = get("[ps5-stability] minute=")
    require([r["minute"] for r in minutes] == list(range(1, seconds // 60 + 1)),
            "incomplete minute series")
    for i, r in enumerate(minutes):
        require(r["wall_us"] >= (i+1) * 60000000 and
                (minutes[i-1]["frames"] if i else 0) < r["frames"] <= rows[0]["frames"],
                "invalid progress")
    return dict(seconds=seconds, ready=ready, guarded_reopens=reopen, intervals=rows, fences=previous,
                snapshots=[dict(phase=h["phase"], sample=h["sample"], live_bytes=h["live_bytes"],
                                blocks=h["blocks"], direct_bytes=g["direct_bytes"],
                                allocations=g["allocations"], mapped_bytes=g["mapped_bytes"],
                                mappings=g["mappings"]) for h, g in zip(heap, gpu)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--seconds", type=int, default=0)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.log.read_text(), args.seconds), indent=2))
    except (OSError, KeyError, ValueError, TypeError) as error:
        parser.error(str(error))
