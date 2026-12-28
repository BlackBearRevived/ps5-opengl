#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check command-page ownership and end-of-pipe packet ordering with an instrumented API."""

from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).parents[2] / "src/platform/ps5_agc_runtime_backend.c").read_text()
start = source.index("static int\nps5_agc_command_page(")
end = source.index("/* One batch entry per dispatch:", start)
code = r"""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define DIRECT_MEMORY_TYPE 7
#define MAP_PROTECTION 3
#define PS5_DEFERRED_DRAW_BATCH
#define PS5_ASYNC_NATIVE_PREP
#define runtime_require_retirement(x) assert(x)

typedef struct {
   uint32_t *bottom, *top, *up, *down;
   uintptr_t callback;
   void *context;
   int a, b;
} agc_command_buffer_t;
typedef struct {
   int (*init)(int);
   int (*release_mem)(agc_command_buffer_t *, int, int, int, int, void *, int, int, int, int, int, int);
} agc_api_t;
typedef int video_api_t;
struct runtime_batch_entry {
   struct { void *words; unsigned word_count, flags; int pad[3]; } submit;
   uint8_t *memory;
   int64_t direct;
   size_t bytes;
   volatile uint64_t *marker;
   uint32_t expected;
   unsigned completion_offset;
   const volatile uint64_t *ticks;
};

enum failure { OK, DRAIN, SYMBOLS, INIT, LIMIT, ALLOCATE, MAP, CLOCK, FENCE, FULL, APPEND };
static enum failure fault;
static int runtime_agc_initialized, out_of_space;
static unsigned acquired, returned, released, flushed, prepared, clocks, fences, queued, active;
static _Alignas(16384) uint8_t page[0x8000];

static int runtime_async_drain(void) { ++prepared; return fault == DRAIN; }
static int init(int n) { assert(n == 8); return fault == INIT; }
static int clock_packet(agc_command_buffer_t *cb, int event, int cache, int dst, int policy,
                        void *address, int sel, int a, int b, int c, int d, int e)
{
   assert(prepared && active && acquired && !clocks && !fences && !queued);
   assert(event == 40 && !cache && !dst && !policy && address == page + 0x3f80);
   assert(sel == 3 && !a && !b && !c && d == 3 && !e && !out_of_space);
   assert(!*(uint64_t *)address && !*(uint64_t *)(page + 0x3fc0));
   ++clocks;
   *cb->up++ = 1;
   return fault != CLOCK;
}
static int runtime_release_completion(agc_api_t *api, agc_command_buffer_t *cb,
                                      volatile uint64_t *marker, uint32_t value)
{
   assert(clocks && !fences && (uint8_t *)marker == page + 0x3fc0 && value);
   ++fences;
   *cb->up++ = 2;
   if (fault == FULL) out_of_space = 1;
   return fault != FENCE;
}
static int load_apis(void *a, void *b, void *c, agc_api_t *api, video_api_t *video)
{
   assert(prepared);
   *api = (agc_api_t){init, clock_packet};
   return fault == SYMBOLS;
}
static void command_out_of_space(void) { abort(); }
static int64_t sceKernelGetDirectMemorySize(void) { return fault == LIMIT ? 0 : sizeof(page); }
static int runtime_work_take(size_t bytes, void **memory, int64_t *direct) { return 0; }
static int sceKernelAllocateDirectMemory(int zero, int64_t size, size_t bytes, int alignment,
                                         int type, int64_t *direct)
{
   assert(size == sizeof(page) && bytes == sizeof(page) && alignment == 0x4000);
   *direct = 123;
   return fault == ALLOCATE;
}
static int sceKernelMapDirectMemory(void **memory, size_t bytes, int p, int f,
                                    int64_t direct, int alignment)
{
   assert(direct == 123 && bytes == sizeof(page));
   if (fault == MAP) return -1;
   *memory = page;
   ++acquired;
   return 0;
}
static int sceKernelReleaseDirectMemory(int64_t direct, size_t bytes)
{
   assert(!acquired && direct == 123 && bytes == sizeof(page));
   ++released;
   return 0;
}
static int runtime_work_put(void *memory, int64_t direct, size_t bytes)
{
   assert(acquired && memory == page && direct == 123 && !queued);
   ++returned;
   return 0;
}
static void flush_gpu_data(void *data, size_t bytes)
{
   assert(fences && !queued);
   if (data == page) { assert(bytes == 8); flushed |= 1; }
   else if (data == page + 0x3f80) { assert(bytes == 0x80); flushed |= 2; }
   else { assert(data == page + 0x4000 && bytes == 0x4000); flushed |= 4; }
}
static int runtime_batch_append(agc_api_t *api, const struct runtime_batch_entry *entry)
{
   assert((flushed & 3) == 3 && !entry->completion_offset);
#ifdef PS5_DRAW_GPU_TIMESTAMPS
   assert(flushed == 7 && !*(uint64_t *)(page + 0x4000));
#endif
   assert(entry->memory == page && entry->submit.word_count == 2);
   assert((const volatile uint8_t *)entry->ticks == page + 0x3f80);
   if (fault == APPEND) return -1;
   queued = 1;
   return 0;
}
static int ps5_agc_gate2_batch_begin(void) { assert(!active); active = 1; return 0; }
static int ps5_agc_gate2_batch_end(void) { assert(active && !queued); active = 0; return 0; }
static int ps5_agc_gate2_batch_submit(void) { assert(active && queued); active = 0; return 0; }
static int ps5_agc_gate2_batch_retire_timestamp(int wait, uint64_t *ticks)
{
   assert(wait && queued && !active);
   *ticks = UINT64_C(0x123456789);
   return 1;
}
""" + source[start:end] + r"""
int main(void)
{
   for (fault = OK; fault <= APPEND; ++fault) {
      runtime_agc_initialized = acquired = returned = released = flushed = 0;
      prepared = clocks = fences = queued = active = 0;
      out_of_space = 1;
      memset(page, 0xa5, sizeof(page));
      assert(ps5_agc_gate2_timestamp_now() == (fault == OK ? UINT64_C(0x123456789) : 0));
      assert(!active && prepared == 1 && acquired == returned + queued);
      assert(queued == (fault == OK) && released == (fault == MAP));
   }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    for flags in ([], ["-DPS5_DRAW_GPU_TIMESTAMPS"]):
        exe = Path(tmp) / "packets"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                        *flags, "-x", "c", "-o", exe, "-"], input=code, text=True, check=True)
        subprocess.run([exe], check=True, timeout=10)
print("PASS: ordered clock/marker packets, diagnostic-page separation and all pre-submit failures")
