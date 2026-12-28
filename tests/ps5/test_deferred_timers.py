#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the actual Gallium timer, query-buffer and FIFO paths with a delayed GPU."""

from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = (HERE.parents[1] / "src/gallium/ps5/ps5_screen.c").read_text()


def production():
    yield next(s for s in SOURCE.splitlines() if s.startswith("#define PS5_GPU_TIMER_FREQUENCY_HZ "))
    for name in ("ps5_query", "ps5_deferred_batch"):
        start = SOURCE.index(f"struct {name} {{")
        yield SOURCE[start:SOURCE.index("\n};", start) + 3]
    start = SOURCE.index("static struct ps5_deferred_batch ps5_deferred;")
    yield SOURCE[start:SOURCE.index("static void\nps5_deferred_slot_release(", start)]
    for name in """
        ps5_draw_batch_retire_one_locked ps5_draw_batch_retire_locked
        ps5_draw_batch_flush_locked ps5_draw_batch_fence_submit ps5_draw_batch_fence_finish
        ps5_screen_submit_lock ps5_screen_submit_unlock ps5_scale_ticks ps5_ticks_to_ns ps5_get_timestamp
        ps5_queue_timestamp ps5_draw_batch_query_ready ps5_detach_timer ps5_draw_batch_drain_query
        ps5_begin_query ps5_end_query ps5_destroy_query ps5_get_query_result
        ps5_get_query_result_resource
    """.split():
        token = "\n" + name + "("
        assert SOURCE.count(token) == 1
        pos = SOURCE.index(token)
        yield SOURCE[SOURCE.rindex("\n", 0, pos) + 1:SOURCE.index("\n}", pos) + 2]


with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    (out / "timers.h").write_text("\n".join(production()))
    exe = out / "timers"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-no-pie",
                    "-I", tmp, str(HERE / "deferred_timers.c"), "-o", str(exe)], check=True)
    subprocess.run([exe], check=True, timeout=20)
print("PASS: delayed GPU timestamps, unit conversion, wrap, disjoint, query-buffer guards, reuse and bounded waits")
