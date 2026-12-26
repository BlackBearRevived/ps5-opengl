#!/usr/bin/env python3
"""Run the EGL swap flush and Gallium fence ownership paths with delayed work."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
egl = (root / "src/egl/ps5_egl.c").read_text()
driver = (root / "src/gallium/ps5/ps5_screen.c").read_text()
start = egl.index("   const bool wait =", egl.index("\neglSwapBuffers("))
swap = egl[start:egl.index("   if (!surface->window)", start)]
start = driver.index("static void\nps5_flush(")
flush = driver[start:driver.index("static void\nps5_memory_barrier(", start)]
start = driver.index("#ifdef PS5_FENCE_PROFILE")
ref = driver[start:driver.index("static bool\nps5_fence_finish(", start)]
code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#define PS5_DEFERRED_DRAW_BATCH 1
#define PS5_FENCE_PROFILE 1
#define p_atomic_inc(a) (++*(a))
#define p_atomic_dec_zero(a) (--*(a) == 0)
struct pipe_fence_handle;
struct ps5_fence { unsigned references; uint64_t sequence; };
struct pipe_screen {
   void (*fence_reference)(struct pipe_screen *, struct pipe_fence_handle **,
                           struct pipe_fence_handle *);
};
struct pipe_context { struct pipe_screen *screen; };
static unsigned allocated, freed, submitted, drained, callbacks;
static bool fail;
static void *allocate(size_t n, size_t size) {
   if (fail) return NULL;
   ++allocated;
   return calloc(n, size);
}
static void release(void *p) { ++freed; free(p); }
#define calloc allocate
#define free release
static void ps5_draw_batch_submit(void) { ++submitted; }
static void ps5_draw_batch_drain(void) { ++drained; }
static uint64_t ps5_draw_batch_fence_submit(void) { return ++submitted; }
""" + ref + flush + r"""
enum { ST_FLUSH_WAIT=1, ST_FLUSH_FRONT=2, ST_FLUSH_END_OF_FRAME=4 };
static struct pipe_screen screen = {ps5_fence_reference};
static struct pipe_context pipe_ctx = {&screen};
struct context { struct pipe_context *st; };
struct surface { bool window; unsigned swap_interval; };
static void ps5_before_swap_flush(void *data) { assert(data); ++callbacks; }
static void st_context_flush(struct pipe_context *ctx, unsigned flags,
                             struct pipe_fence_handle **out,
                             void (*before)(void *), void *data) {
   if (before) before(data);
   ps5_flush(ctx, out, flags);
   if ((flags & ST_FLUSH_WAIT) && out && *out)
      ps5_fence_reference(&screen, out, NULL);
}
static void swap_flush(struct surface *surface) {
   struct context current = {&pipe_ctx}, *ps5_current_context = &current;
   struct pipe_fence_handle *fence = NULL;
""" + swap + r"""
   assert(!fence);
}
int main(void) {
   for (unsigned i = 0; i < 100000; ++i) {
      struct surface s = {true, i & 1};
      swap_flush(&s);
      assert(allocated == freed && submitted == i+1 && callbacks == i+1);
   }
   uint64_t created, destroyed;
   ps5_test_fence_counts(&created, &destroyed);
   assert(created == 50000 && destroyed == created && !drained);
   assert(allocated == 50000 && !drained);
   struct surface offscreen = {false, 0};
   swap_flush(&offscreen);
   assert(allocated == 50001 && freed == allocated && callbacks == 100000);
   struct pipe_fence_handle *out = NULL;
   ps5_flush(&pipe_ctx, &out, 0);
   assert(out);
   ps5_test_fence_counts(&created, &destroyed);
   assert(created == destroyed + 1 && created == allocated);
   fail = true;
   ps5_flush(&pipe_ctx, &out, 0);
   assert(!out && drained == 1 && allocated == freed);
   ps5_flush(&pipe_ctx, &out, 0);
   assert(!out && drained == 2);
   ps5_flush(&pipe_ctx, NULL, 0);
   assert(drained == 2 && submitted == 100003);
   ps5_test_fence_counts(&created, &destroyed);
   assert(created == allocated && destroyed == freed && created == destroyed);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "flush"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-x", "c", "-", "-o", str(exe)], input=code, text=True, check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: async swaps, waiting swaps, pbuffer flush and fence allocation failure")
