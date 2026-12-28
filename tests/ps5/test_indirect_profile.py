#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the profile scopes and refill policy with a delayed completion."""
from pathlib import Path
import subprocess
import tempfile

driver = (Path(__file__).parents[2] / "src/gallium/ps5/ps5_screen.c").read_text()
a = driver.index("struct ps5_indirect_profile {")
scopes = driver[a:driver.index("\n#endif", a)]
a = driver.index("static void\nps5_refill_descriptors_locked(")
refill = driver[a:driver.index("\n}", a) + 2]
a = driver.index("\nps5_try_deferred_draw(")
draw = driver[a:driver.index("\n}", a)]
assert draw.index("simple_mtx_lock") < draw.index("ps5_refill_descriptors_locked(context);")
assert draw.index("ps5_refill_descriptors_locked(context);") < draw.index("ps5_batch_copy_descriptors")
assert "ps5_draw_batch_flush_locked" not in refill
assert "ps5_indirect_enter(&context->indirect_profile, true)" in driver
assert "ps5_indirect_enter(context ? &((struct ps5_context *)context)->indirect_profile" in driver

code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
static uint64_t now;
static uint64_t ps5_prepare_clock(void) { return now; }
""" + scopes + r"""
struct ps5_context { unsigned descriptor_cache_count[3]; };
static struct batch { struct ps5_context *owner; unsigned count; } ps5_deferred, ps5_inflight[4];
static unsigned ps5_inflight_count, ps5_inflight_head, probes;
static unsigned available;
static bool ps5_draw_batch_retire_one_locked(bool wait)
{
   assert(!wait && ps5_inflight_count);
   ++probes;
   if (ps5_deferred.count < available) return false;
   --ps5_inflight_count;
   ps5_inflight[ps5_inflight_head].owner->descriptor_cache_count[0] += 256;
   return true;
}
""" + refill + r"""
static void nested(struct ps5_indirect_profile *p, bool draw)
{
   struct ps5_indirect_scope s __attribute__((cleanup(ps5_indirect_leave))) =
      ps5_indirect_enter(p, draw);
   if (draw) {
      ++now;
      nested(p, false); /* Any map during draw preparation belongs to the draw. */
      return;
   }
   now += 3;
}

int main(void)
{
   struct ps5_indirect_profile p = {0};
   nested(&p, true);
   nested(NULL, false);
   assert(!p.maps && !p.records);
   p.active = true;
   nested(&p, false);
   nested(&p, false);
   nested(&p, true);
   nested(&p, true);
   assert(!p.nested && p.maps == 2 && p.map_cycles == 6 && p.records == 2 && p.draw_cycles == 8);

   struct ps5_context ctx = {0}, other = {0};
   ps5_deferred.owner = &ctx;
   ps5_inflight_head = 3;
   ps5_inflight[3].owner = &other;
   ps5_deferred.count = 8;
   ps5_refill_descriptors_locked(&ctx);
   ps5_inflight_count = 1;
   ps5_refill_descriptors_locked(&ctx);
   assert(!probes && ps5_inflight_count == 1);
   ps5_inflight[3].owner = &ctx;
   ctx.descriptor_cache_count[0] = 1;
   ps5_refill_descriptors_locked(&ctx);
   assert(!probes);
   ctx.descriptor_cache_count[0] = 0;
   for (available = 0; available <= 256; ++available) {
      unsigned allocations = 0;
      ctx.descriptor_cache_count[0] = 0;
      probes = 0;
      ps5_inflight_count = 1;
      for (ps5_deferred.count = 0; ps5_deferred.count < 256; ++ps5_deferred.count) {
         ps5_refill_descriptors_locked(&ctx);
         if (ctx.descriptor_cache_count[0]) --ctx.descriptor_cache_count[0];
         else ++allocations;
      }
      assert(probes <= 31 && allocations <= available + 8);
      if (available > 248) assert(allocations == 256 && ps5_inflight_count == 1);
      else assert(!ps5_inflight_count && probes == allocations / 8 && allocations >= available);
   }
}
"""
with tempfile.TemporaryDirectory() as directory:
    exe = Path(directory) / "profile"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c", "-o", exe, "-"],
                   text=True, input=code, check=True)
    subprocess.run([exe], check=True, timeout=10)
print("PASS: indirect scope accounting, 257 completion points, probe bound and context isolation")
