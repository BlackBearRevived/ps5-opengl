#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the finite 1080p60, compute-bloom showcase benchmark."""
import re

from benchmark_log import fields, queue_profile, run, summary

TAG = "[ps5-gl46-showcase] "
STAGES = ("compute", "scene", "bloom", "composite", "present")


def check(text):
    lines = text.splitlines()
    gates = [s for s in lines if s.startswith("[ps5-opengl-native] gate completed")]
    rows = [s[len(TAG):] for s in lines if s.startswith(TAG)]
    if (gates != ["[ps5-opengl-native] gate completed status=0"] or
            re.search(r"\[ps5-gallium\] draw(?:-rejected| dropped)", text) or
            len(rows) < 9 or
            not re.fullmatch(r"ready GL=4\.6.* GLSL=4\.60.* size=1920x1080 particles=262144 "
                             r"instances=8192 display_modes=1", rows[0]) or
            rows[3] != "display 1920x1080 at 60 Hz"):
        raise ValueError("missing or failed showcase, wrong scene or unconfirmed display")
    snapshot = re.fullmatch(r"snapshot instances=([0-9a-f]{8}) particles=([0-9a-f]{8}) opaque=([0-9a-f]{8})",
                            rows[1])
    if not snapshot:
        raise ValueError("missing instance, particle or opaque sample")
    reference = re.fullmatch(r"reference commands=2 gems=(\d+) cubes=(\d+) pixels=65536 "
                             r"different=(\d+) red=(\d+) green=(\d+) blue=(\d+) rgba=([0-9a-f]{8})",
                             rows[2])
    if not reference:
        raise ValueError("missing reference frame")
    gems, cubes, different, *rgb = map(int, reference.groups()[:-1])
    if (not 0 < gems <= 6144 or not 0 < cubes <= 2048 or not 0 < different < 65536 or
            any(not 0 < value <= 255 * 65536 for value in rgb)):
        raise ValueError("invalid GPU command counts or pixel totals")
    pacing = fields(rows[-2], ("samples", "refresh", "total_ns", "p50_ns", "p95_ns",
                                "p99_ns", "max_ns", "over_1_5"))
    end = re.fullmatch(r"frames=(\d+) result=PASS", rows[-1])
    if not rows[-2].startswith("pacing ") or not end:
        raise ValueError("missing pacing or successful teardown")
    frames = int(end[1])
    count = pacing["samples"]
    if (not 0 < count <= 8192 or pacing["refresh"] != 60 or
            not 0 < pacing["p50_ns"] <= pacing["p95_ns"] <= pacing["p99_ns"] <= pacing["max_ns"] or
            not pacing["max_ns"] <= pacing["total_ns"] <= count * pacing["max_ns"] or
            not 0 <= pacing["over_1_5"] <= count or
            bool(pacing["over_1_5"]) != (pacing["max_ns"] > 25_000_000)):
        raise ValueError("invalid pacing counters")
    windows = []
    settled = None
    pattern = (r"frames=(\d+) fps=(\d+\.\d\d) size=1920x1080 gl=0 cpu-ms" +
               "".join(r" " + k + r"=(\d+\.\d\d)" for k in STAGES))
    previous = 0
    for row in rows[4:-2]:
        warm = re.fullmatch(r"settled frames=(\d+)", row)
        if warm:
            if settled is not None or not previous <= int(warm[1]) < frames:
                raise ValueError("invalid warmup boundary")
            settled = int(warm[1])
            continue
        window = re.fullmatch(pattern, row)
        if (not window or not previous < int(window[1]) <= frames or
                (settled is not None and int(window[1]) <= settled) or float(window[2]) <= 0):
            raise ValueError("invalid stage window or frame errors")
        previous = int(window[1])
        windows.append(dict(frames=previous, fps=float(window[2]),
                            **dict(zip(STAGES, map(float, window.groups()[2:])))))
    if (not settled or frames - settled != count or len(windows) < 2 or
            not windows[0]["frames"] <= settled < windows[-1]["frames"] or
            abs(pacing["total_ns"] - 10_000_000_000) > pacing["max_ns"] + 1_000_000):
        raise ValueError("incomplete 20 second warmup or 10 second measurement")
    cpu = summary(text, "[ps5-indirect-summary]",
                  ("calls", "records", "maps", "map_cycles", "decode_cycles", "draw_cycles", "total_cycles"))
    costs = [cpu[k] for k in ("map_cycles", "decode_cycles", "draw_cycles")]
    if (cpu["calls"] != frames or cpu["maps"] != 2 * frames or cpu["records"] != 2 * frames or
            min(costs) <= 0 or sum(costs) != cpu["total_cycles"]):
        raise ValueError("invalid indirect submission profile")
    return dict(cpu=cpu, snapshot=dict(zip(("instances", "particles", "opaque"), snapshot.groups())),
                reference=dict(gems=gems, cubes=cubes, different=different, rgb=rgb,
                               rgba=reference[7]), frames=frames, settled=settled,
                pacing=pacing, windows=windows, profile=queue_profile(text))


if __name__ == "__main__":
    run(check, __doc__)
