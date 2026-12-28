// SPDX-License-Identifier: GPL-3.0-or-later
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PS5_GPU_TIMER_QUERIES 1
#define PS5_GPU_TIMER_FREQUENCY_HZ UINT32_C(27000000) /* Synthetic fractional ticks. */
#define PS5_DEFERRED_DRAW_BATCH 1
#define PS5_INFLIGHT_BATCH_CAPACITY 5
#define PS5_MULTIDRAW_BATCH_CAPACITY 2
#define PS5_ENABLE_TRANSFORM_FEEDBACK_CANDIDATE 1
#define PS5_ENABLE_GLSL_460_CANDIDATE 1
#define PS5_ENABLE_OCCLUSION_QUERY_CANDIDATE 1
#define PIPE_MAX_VERTEX_STREAMS 1
#define MIN2(a, b) ((a) < (b) ? (a) : (b))

enum {
   PIPE_QUERY_TIMESTAMP, PIPE_QUERY_TIME_ELAPSED, PIPE_QUERY_TIMESTAMP_DISJOINT,
   PIPE_QUERY_GPU_FINISHED, PIPE_QUERY_OCCLUSION_COUNTER, PIPE_QUERY_OCCLUSION_PREDICATE,
   PIPE_QUERY_OCCLUSION_PREDICATE_CONSERVATIVE, PIPE_QUERY_PRIMITIVES_GENERATED,
   PIPE_QUERY_PRIMITIVES_EMITTED, PIPE_QUERY_SO_OVERFLOW_PREDICATE,
   PIPE_QUERY_SO_OVERFLOW_ANY_PREDICATE
};
enum pipe_query_flags { PIPE_QUERY_WAIT = 1 };
enum pipe_query_value_type { PIPE_QUERY_TYPE_I32, PIPE_QUERY_TYPE_U32, PIPE_QUERY_TYPE_U64 };
union pipe_query_result {
   uint64_t u64;
   bool b;
   struct { uint64_t frequency; bool disjoint; } timestamp_disjoint;
};
struct pipe_resource { uint64_t words[3]; };
struct pipe_screen;
struct pipe_context { struct pipe_screen *screen; };
struct pipe_query;
struct ps5_context {
   struct pipe_context base;
   struct ps5_query *active_occlusion_query, *render_condition_query;
   struct ps5_query *active_primitives_generated_query[1], *active_primitives_emitted_query[1];
   struct ps5_query *active_streamout_overflow_query[2];
};
struct ps5_deferred_slot { struct ps5_query *occlusion_query; };
struct ps5_batch_flush_cache { int unused; };
#define ps5_active_primitive_query(...) NULL
#define ps5_active_streamout_overflow_query(...) NULL
#define pipe_resource_reference(...) ((void)0)
static void pipe_buffer_write(struct pipe_context *ctx, struct pipe_resource *r,
                              unsigned offset, unsigned size, const void *p)
{
   assert(offset == 8 && (size == 4 || size == 8));
   memcpy((char *)r->words + offset, p, size);
}

static unsigned ps5_deferred_mutex, submitted, retired, waits, ready;
static bool active, fail_append;
static uint64_t clock_value, samples[4096];
static void simple_mtx_lock(unsigned *m) { assert(!*m); *m = 1; }
static void simple_mtx_unlock(unsigned *m) { assert(*m); *m = 0; }
static int64_t os_time_get_nano(void) { return 10; }
static void os_time_sleep(unsigned us) { abort(); }
static int ps5_agc_gate2_batch_begin(void)
{
   assert(ps5_deferred_mutex && !active);
   active = true;
   return 0;
}
static int ps5_agc_gate2_batch_timestamp(void)
{
   assert(active && ps5_deferred_mutex);
   return fail_append ? -1 : 0;
}
static uint64_t ps5_agc_gate2_timestamp_now(void)
{
   assert(!active && submitted == retired && ps5_deferred_mutex);
   return clock_value;
}
static int submit(void)
{
   assert(active && ps5_deferred_mutex);
   active = false;
   if (!fail_append)
      samples[submitted++] = clock_value;
   return 0;
}
static int (*ps5_agc_gate2_batch_submit)(void) = submit;
static int ps5_agc_gate2_batch_end(void) { abort(); }
static int (*ps5_agc_gate2_batch_retire)(int) = (int (*)(int))0;
static int ps5_agc_gate2_batch_retire_timestamp(int wait, uint64_t *ticks)
{
   assert(ps5_deferred_mutex && retired < submitted);
   if (wait)
      ++waits;
   else if (retired >= ready)
      return 0;
   if (ticks)
      *ticks = samples[retired];
   ++retired;
   return 1;
}
static int unused_retire(int wait) { abort(); }
struct ps5_deferred_batch;
static void ps5_deferred_batch_release(struct ps5_deferred_batch *);
#include "timers.h"
static void ps5_deferred_batch_release(struct ps5_deferred_batch *b)
{
   assert(b->owner);
   memset(b, 0, sizeof(*b));
}

static struct ps5_context ctx;
#define BEGIN(q) ps5_begin_query(&ctx.base, (struct pipe_query *)(q))
#define END(q) ps5_end_query(&ctx.base, (struct pipe_query *)(q))
#define READ(q, wait) ps5_get_query_result(&ctx.base, (struct pipe_query *)(q), wait, &result)
#define BUFFER(q, flags, i) ps5_get_query_result_resource(&ctx.base, (struct pipe_query *)(q), \
   flags, PIPE_QUERY_TYPE_U64, i, &buffer, 8)

static void check_units(void)
{
   const uint32_t hz[] = {1, 19200000, 27000000, 100000000, 1000000000,
                          2230000000u, UINT32_MAX, PS5_GPU_TIMER_FREQUENCY_HZ};
   for (unsigned i = 0; i < sizeof(hz) / sizeof(hz[0]); ++i) {
      assert(ps5_scale_ticks(hz[i], hz[i]) == UINT64_C(1000000000));
      uint64_t sample = UINT64_MAX;
      for (unsigned k = 0; k < 10000; ++k) {
         const __uint128_t exact = (__uint128_t)sample * 1000000000 / hz[i];
         assert(ps5_scale_ticks(sample, hz[i]) == (uint64_t)exact);
         sample = sample * UINT64_C(6364136223846793005) + 1;
      }
   }
   assert(ps5_ticks_to_ns(0) == 0);
   assert(ps5_ticks_to_ns(PS5_GPU_TIMER_FREQUENCY_HZ) == UINT64_C(1000000000));
}

int main(void)
{
   check_units();
   struct ps5_query a = {.type = PIPE_QUERY_TIMESTAMP};
   struct ps5_query b = {.type = PIPE_QUERY_TIME_ELAPSED};
   struct ps5_query done = {.type = PIPE_QUERY_GPU_FINISHED};
   struct ps5_query disjoint = {.type = PIPE_QUERY_TIMESTAMP_DISJOINT};
   struct pipe_resource buffer = {{1, 2, 3}};
   union pipe_query_result result = {0};
   ps5_agc_gate2_batch_retire = unused_retire;
   assert(!BEGIN(&a) && !END(&b));
   fail_append = true;
   assert(!BEGIN(&b) && !b.active && !active && !ps5_deferred.owner && !submitted);
   fail_append = false;

   clock_value = UINT64_C(0x23456789abc);
   assert(END(&a) && END(&done) && submitted == 1 && !waits);
   clock_value = UINT64_MAX - 16;
   assert(BEGIN(&b) && !BEGIN(&b) && !READ(&b, true));
   clock_value = 5;
   assert(END(&b) && !READ(&a, false) && !READ(&done, false) && !READ(&b, false));
   BUFFER(&a, 0, 0);
   assert(buffer.words[1] == 2);
   BUFFER(&a, PIPE_QUERY_WAIT, -1);
   assert(buffer.words[1] == 0 && !waits && !retired && submitted == 3);
   BUFFER(&a, PIPE_QUERY_WAIT, 0);
   assert(buffer.words[1] == ps5_ticks_to_ns(samples[0]) && waits == 1 && retired == 1);
   assert(buffer.words[0] == 1 && buffer.words[2] == 3);
   assert(READ(&done, false) && result.b && ps5_inflight_count == 2);
   assert(READ(&a, true) && !READ(&b, false) && waits == 1);
   ready = submitted;
   assert(READ(&b, false) && result.u64 == ps5_ticks_to_ns(22) && waits == 1);

   // Keep the old samples in flight and reuse both endpoints. Neither
   // retirement of discarded records nor immediate deletion may store to freed memory.
   for (unsigned i = 0; i < 1000; ++i) {
      struct ps5_query *discard = calloc(1, sizeof(*discard));
      assert(discard);
      discard->type = PIPE_QUERY_TIME_ELAPSED;
      clock_value = 7 + i;
      assert(BEGIN(discard) && END(discard));
      unsigned before = waits;
      ps5_destroy_query(&ctx.base, (struct pipe_query *)discard);
      assert(before == waits);
      assert(END(&a));
      assert(ps5_inflight_count <= PS5_INFLIGHT_BATCH_CAPACITY);
   }
   assert(READ(&a, true) && result.u64 == ps5_ticks_to_ns(clock_value));
   assert(retired == submitted && !active);
   for (int i = 0; i < 3; ++i) {
      clock_value = i == 2 ? UINT64_MAX - 2 : 100;
      assert(BEGIN(&disjoint));
      clock_value = i == 0 ? 122 : 23;
      assert(END(&disjoint) && READ(&disjoint, true));
      assert(result.timestamp_disjoint.frequency == PS5_GPU_TIMER_FREQUENCY_HZ);
      assert(result.timestamp_disjoint.disjoint == (i == 1));
   }
   assert(END(&a));
   // The diagnostic samples the same queue without applying the GL scale.
   assert(ps5_test_gpu_clock() == clock_value);
   assert(!ps5_deferred_mutex && retired == submitted);
   assert(END(&a));
   assert(ps5_get_timestamp(NULL) == ps5_ticks_to_ns(clock_value));
   assert(!ps5_deferred_mutex && retired == submitted);
   fail_append = true;
   assert(!END(&a) && !READ(&a, false) && !active);
   assert(!BEGIN(&b) && !b.active && !READ(&b, false));
   fail_append = false;

   // A failed end must release the active slot and unhook the pending
   // start. The discarded result must never be returned on reuse.
   unsigned before = waits;
   assert(BEGIN(&b));
   fail_append = true;
   assert(!END(&b) && !b.active && !b.sequence && !READ(&b, false));
   assert(waits == before && submitted == retired + 1 && !active);
   assert(!ps5_inflight[ps5_inflight_head].timestamp);
   fail_append = false;
   clock_value = 200;
   assert(BEGIN(&b));
   clock_value = 355;
   assert(END(&b) && READ(&b, true) && result.u64 == ps5_ticks_to_ns(155));

   // A failed append must not discard a batch of preceding draws. A
   // timestamp owned by another context submits that batch first.
   struct ps5_context other = {0};
   active = true;
   ps5_deferred.owner = &ctx;
   ps5_deferred.count = 1;
   fail_append = true;
   assert(!END(&a) && active && ps5_deferred.owner == &ctx && ps5_deferred.count == 1);
   fail_append = false;
   before = submitted;
   assert(ps5_end_query(&other.base, (struct pipe_query *)&a));
   assert(submitted == before + 2 && !ps5_deferred.owner && !active);
   assert(READ(&a, true) && result.u64 == ps5_ticks_to_ns(clock_value));
   assert(retired == submitted && !ps5_deferred_mutex);
   return 0;
}
