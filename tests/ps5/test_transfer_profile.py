#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the compiled transfer ledger for cumulative, peak and per-frame values."""

from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
source = r"""
#include <stdint.h>
static int64_t now;
static int64_t os_time_get_nano(void) { return now; }
#include "ps5_transfer_profile.h"

static void resolve(enum ps5_transfer_path path)
{
   struct ps5_blit_cost cost __attribute__((cleanup(ps5_blit_cost_end))) = {now, path};
   now += 11;
}

int main(void)
{
   ps5_transfer_report();
   now = 100;
   ps5_transfer_cost(PS5_XFER_READ_COLOR, 4096, 25);
   ps5_transfer_cost(PS5_XFER_READ_COLOR, 128, 51);
   resolve(PS5_XFER_PATH_COUNT);
   ps5_transfer_sync_cost(now+1, 0);
   ps5_transfer_sync_cost(now+1, 3);
#ifdef PS5_GPU_PRESENT_BATCH
   ps5_transfer_frame();
   ps5_transfer_frame();
#endif
   ps5_transfer_cost(PS5_XFER_READ_COLOR, 256, 11);
   ps5_transfer_cost(PS5_XFER_STAGE_DEPTH, UINT64_C(1)<<33, 54);
   resolve(PS5_XFER_RESOLVE_GPU);
   ps5_transfer_sync_cost(now+1, 1);
#ifdef PS5_GPU_PRESENT_BATCH
   ps5_transfer_frame();
#endif
   ps5_transfer_report();
}
"""
with tempfile.TemporaryDirectory() as directory:
    for present in (True, False):
        exe = Path(directory) / "profile"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        *(["-DPS5_GPU_PRESENT_BATCH"] if present else []),
                        "-I", str(root / "src/gallium/ps5"), "-x", "c", "-", "-o", str(exe)],
                       input=source, text=True, check=True)
        actual = subprocess.check_output([exe], text=True, timeout=10).splitlines()
        expected = [
            ("read-color", 3, 4480, 224, 100, 124, 2, 4224, 0, 0),
            ("stage-depth", 1, 1 << 33, 57, 57, 57, 1, 1 << 33, 0, 0),
            ("resolve-gpu", 1, 0, 11, 11, 11, 1, 0, 0, 0),
            ("texture-sync", 3, 0, 0, 0, 0, 2, 0, 4, 3),
        ]
        lines = [f"[ps5-transfer-summary] path={path} presents={3 if present else 0} calls={calls}"
                 f" bytes={size} ns={ns} peak_ns={peak} peak_frame_ns={frame if present else 0}"
                 f" peak_frame_calls={pc if present else 0} peak_frame_bytes={pb if present else 0}"
                 f" retired_batches={retired} peak_frame_batches={pr if present else 0}"
                 for path, calls, size, ns, peak, frame, pc, pb, retired, pr in expected]
        assert actual == lines, actual
print("PASS: transfer totals, 64-bit byte counts, operation peaks, present boundaries and pbuffer totals")
