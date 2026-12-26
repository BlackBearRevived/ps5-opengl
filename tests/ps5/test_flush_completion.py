#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive pinned Mesa, EGL and Gallium flush code with a simulated native queue."""

from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MESA = ROOT / "third_party/mesa-26.2.0/src/mesa"
DRIVER = (ROOT / "src/gallium/ps5/ps5_screen.c").read_text()
EGL = (ROOT / "src/egl/ps5_egl.c").read_text()


def functions(text, names):
    """Take whole definitions, including the return type on the preceding line."""
    for name in names.split():
        token = "\n" + name + "("
        if text.count(token) != 1:
            raise ValueError(f"expected one definition of {name}")
        pos = text.index(token)
        start = text.rindex("\n", 0, pos) + 1
        yield text[start:text.index("\n}", pos) + 2]


def production():
    start = DRIVER.index("struct ps5_fence {")
    yield DRIVER[start:DRIVER.index("\n};", start) + 3]
    yield from functions(DRIVER, """
        ps5_draw_batch_retire_one_locked ps5_draw_batch_retire_locked ps5_draw_batch_flush_locked
        ps5_screen_submit_lock ps5_screen_present_lock ps5_screen_submit_unlock
        ps5_draw_batch_drain ps5_draw_batch_submit
        ps5_draw_batch_fence_submit ps5_draw_batch_fence_finish
    """)
    start = DRIVER.index("#ifdef PS5_FENCE_PROFILE")
    yield DRIVER[start:DRIVER.index("static uint64_t\nps5_get_timestamp(", start)]
    yield from functions(DRIVER, "ps5_flush")
    for path, names in (
        ("state_tracker/st_cb_flush.c", "st_flush st_finish st_glFlush st_glFinish"),
        ("state_tracker/st_manager.c", "st_context_flush"),
        ("main/context.c", "_mesa_flush _mesa_Finish _mesa_Flush"),
        ("main/syncobj.c", "__client_wait_sync _mesa_fence_sync _mesa_FenceSync "
                           "client_wait_sync _mesa_ClientWaitSync"),
    ):
        yield from functions((MESA / path).read_text(), names)
    yield from functions(EGL, "eglSwapBuffers eglWaitClient eglWaitGL")


with tempfile.TemporaryDirectory() as temp:
    out = Path(temp)
    (out / "flush-production.h").write_text("\n\n".join(production()) + "\n")
    exe = out / "check"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-I", str(out), str(HERE / "flush_completion.c"),
                    "-o", str(exe)], check=True)
    normal = subprocess.run([exe], timeout=20, capture_output=True, text=True)
    if normal.returncode != 0:
        raise ValueError(f"unexpected flush failure: {normal.stderr}")
    for op in ("finish", "swap", "client", "sync", "allocation"):
        result = subprocess.run([exe, op], capture_output=True, text=True, timeout=5)
        if result.returncode != 1 or "deferred batch retirement failed" not in result.stderr:
            raise ValueError(f"{op} did not fail before releasing the stalled write: {result}")
print("PASS: Mesa GL/EGL flush visibility, allocation failure, 100000 swaps and five stall paths")
