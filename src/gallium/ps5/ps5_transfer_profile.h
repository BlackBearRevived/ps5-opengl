// SPDX-License-Identifier: GPL-3.0-or-later
/* Process-wide like the native FIFO and CPU publication counters. Record
 * intervals around operations, never inside the pixel loops. */
#ifndef PS5_TRANSFER_PROFILE_H
#define PS5_TRANSFER_PROFILE_H

#include <inttypes.h>
#include <stdio.h>
#include <stdbool.h>

enum ps5_transfer_path {
   PS5_XFER_READ_COLOR, PS5_XFER_READ_DEPTH, PS5_XFER_WRITE_COLOR, PS5_XFER_WRITE_DEPTH,
   PS5_XFER_STAGE_COLOR, PS5_XFER_STAGE_DEPTH,
   PS5_XFER_MIP_GPU, PS5_XFER_MIP_CPU_DEPTH, PS5_XFER_MIP_CPU_SMALL, PS5_XFER_MIP_CPU_OTHER,
   PS5_XFER_RESOLVE_GPU, PS5_XFER_RESOLVE_CPU_COLOR, PS5_XFER_RESOLVE_CPU_DEPTH,
   PS5_XFER_BLIT_CPU, PS5_XFER_TEXTURE_SYNC,
   PS5_XFER_PATH_COUNT
};

struct ps5_transfer_totals {
   uint64_t calls, bytes, ns, peak_ns, retired_batches;
   uint64_t previous_calls, previous_bytes, previous_ns, previous_batches;
   uint64_t peak_frame_calls, peak_frame_bytes, peak_frame_ns, peak_frame_batches;
};

static struct ps5_transfer_totals ps5_transfers[PS5_XFER_PATH_COUNT];
static uint64_t ps5_transfer_frames;

static inline void
ps5_transfer_cost(enum ps5_transfer_path path, uint64_t bytes, int64_t start)
{
   struct ps5_transfer_totals *stat = &ps5_transfers[path];
   const int64_t elapsed = os_time_get_nano() - start;
   const uint64_t ns = elapsed > 0 ? (uint64_t)elapsed : 0;
   __atomic_fetch_add(&stat->calls, 1, __ATOMIC_RELAXED);
   __atomic_fetch_add(&stat->bytes, bytes, __ATOMIC_RELAXED);
   __atomic_fetch_add(&stat->ns, ns, __ATOMIC_RELAXED);
   uint64_t peak = __atomic_load_n(&stat->peak_ns, __ATOMIC_RELAXED);
   while (ns > peak && !__atomic_compare_exchange_n(&stat->peak_ns, &peak, ns, true,
                                                     __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
}

static inline void
ps5_transfer_sync_cost(int64_t start, uint64_t retired)
{
   if (retired)
      __atomic_fetch_add(&ps5_transfers[PS5_XFER_TEXTURE_SYNC].retired_batches,
                         retired, __ATOMIC_RELAXED);
   ps5_transfer_cost(PS5_XFER_TEXTURE_SYNC, 0, start);
}

#ifdef PS5_GPU_PRESENT_BATCH
static inline void
ps5_transfer_peak(const uint64_t *total, uint64_t *previous, uint64_t *peak)
{
   uint64_t now = __atomic_load_n(total, __ATOMIC_RELAXED);
   uint64_t delta = now - *previous;
   *previous = now;
   if (delta > __atomic_load_n(peak, __ATOMIC_RELAXED))
      __atomic_store_n(peak, delta, __ATOMIC_RELAXED);
}

/* Serialized by the deferred queue mutex. Only window presents delimit
 * frames. Offscreen and synchronous work still contributes to totals. */
static void
ps5_transfer_frame(void)
{
   __atomic_fetch_add(&ps5_transfer_frames, 1, __ATOMIC_RELAXED);
   for (unsigned i = 0; i < PS5_XFER_PATH_COUNT; ++i) {
      struct ps5_transfer_totals *p = &ps5_transfers[i];
      ps5_transfer_peak(&p->ns, &p->previous_ns, &p->peak_frame_ns);
      ps5_transfer_peak(&p->calls, &p->previous_calls, &p->peak_frame_calls);
      ps5_transfer_peak(&p->bytes, &p->previous_bytes, &p->peak_frame_bytes);
      if (i == PS5_XFER_TEXTURE_SYNC)
         ps5_transfer_peak(&p->retired_batches, &p->previous_batches, &p->peak_frame_batches);
   }
}
#endif

struct ps5_blit_cost {
   int64_t start;
   enum ps5_transfer_path path;
};

static void
ps5_blit_cost_end(struct ps5_blit_cost *cost)
{
   if (cost->path != PS5_XFER_PATH_COUNT)
      ps5_transfer_cost(cost->path, 0, cost->start);
}

static void
ps5_transfer_report(void)
{
   static const char *const names[] = {
      "read-color", "read-depth", "write-color", "write-depth", "stage-color", "stage-depth",
      "mip-gpu", "mip-depth", "mip-small", "mip-other", "resolve-gpu", "resolve-color",
      "resolve-depth", "blit-cpu", "texture-sync",
   };
   _Static_assert(sizeof(names) / sizeof(names[0]) == PS5_XFER_PATH_COUNT, "transfer tags");
   uint64_t frames = __atomic_load_n(&ps5_transfer_frames, __ATOMIC_RELAXED);
   for (unsigned i = 0; i < PS5_XFER_PATH_COUNT; ++i) {
      const struct ps5_transfer_totals *p = &ps5_transfers[i];
      uint64_t calls = __atomic_load_n(&p->calls, __ATOMIC_RELAXED);
      if (!calls)
         continue;
      printf("[ps5-transfer-summary] path=%s presents=%" PRIu64 " calls=%" PRIu64
             " bytes=%" PRIu64 " ns=%" PRIu64 " peak_ns=%" PRIu64
             " peak_frame_ns=%" PRIu64 " peak_frame_calls=%" PRIu64
             " peak_frame_bytes=%" PRIu64 " retired_batches=%" PRIu64
             " peak_frame_batches=%" PRIu64 "\n",
             names[i], frames, calls, __atomic_load_n(&p->bytes, __ATOMIC_RELAXED),
             __atomic_load_n(&p->ns, __ATOMIC_RELAXED),
             __atomic_load_n(&p->peak_ns, __ATOMIC_RELAXED),
             __atomic_load_n(&p->peak_frame_ns, __ATOMIC_RELAXED),
             __atomic_load_n(&p->peak_frame_calls, __ATOMIC_RELAXED),
             __atomic_load_n(&p->peak_frame_bytes, __ATOMIC_RELAXED),
             __atomic_load_n(&p->retired_batches, __ATOMIC_RELAXED),
             __atomic_load_n(&p->peak_frame_batches, __ATOMIC_RELAXED));
   }
}
#endif
