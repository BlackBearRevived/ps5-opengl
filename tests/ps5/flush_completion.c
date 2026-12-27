// SPDX-License-Identifier: GPL-3.0-or-later
// Host-only test. The native queue exposes a pending write only after retirement.
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PS5_DEFERRED_DRAW_BATCH 1
#define PS5_FENCE_PROFILE 1
#define PS5_INFLIGHT_BATCH_CAPACITY 8
#define OS_TIMEOUT_INFINITE UINT64_MAX
#define MIN2(x, y) ((x) < (y) ? (x) : (y))
#define p_atomic_inc(p) (++*(p))
#define p_atomic_dec_zero(p) (--*(p) == 0)
#define simple_mtx_lock(p) assert(++*(p) == 1)
#define simple_mtx_unlock(p) assert(--*(p) == 0)

struct pipe_fence_handle;
struct pipe_context;
struct pipe_screen {
   void (*fence_reference)(struct pipe_screen *, struct pipe_fence_handle **, struct pipe_fence_handle *);
   bool (*fence_finish)(struct pipe_screen *, struct pipe_context *, struct pipe_fence_handle *, uint64_t);
};
struct pipe_context {
   struct pipe_screen *screen;
   void (*flush)(struct pipe_context *, struct pipe_fence_handle **, unsigned);
};
struct ps5_deferred_batch {
   void *owner;
   uint64_t sequence;
   unsigned count, slots[1];
};
static struct ps5_deferred_batch ps5_deferred, ps5_inflight[PS5_INFLIGHT_BATCH_CAPACITY];
static unsigned ps5_inflight_head, ps5_inflight_count, ps5_deferred_mutex;
static uint64_t ps5_completed_sequence, ps5_submitted_sequence, ps5_texture_publication_epoch;
static uint64_t now;
static unsigned visible, blocking, ready;
static bool stalled, fail_alloc;

static uint64_t os_time_get_nano(void) { return now += 10000; }
static void os_time_sleep(uint64_t us) { assert(!ps5_deferred_mutex); now += us * 1000; }
static int submit(void) { assert(ps5_deferred_mutex); return 0; }
static int retire(bool wait)
{
   assert(ps5_deferred_mutex && ps5_inflight_count);
   if (wait) {
      ++blocking;
      if (stalled) {
         assert(!visible && ps5_inflight[ps5_inflight_head].slots[0] == 7);
         return -1;
      }
   } else if (!ready) {
      return 0;
   }
   if (ready)
      --ready;
   return 1;
}
static int (*ps5_agc_gate2_batch_retire)(bool) = retire;
static int (*ps5_agc_gate2_batch_submit)(void) = submit;
static int ps5_agc_gate2_batch_end(void) { abort(); }
static void ps5_deferred_batch_release(struct ps5_deferred_batch *batch)
{
   assert(!stalled && batch->owner && batch->count == 1);
   visible = batch->slots[0];
   memset(batch, 0, sizeof(*batch));
}
static void *fence_alloc(size_t n, size_t bytes)
{
   return fail_alloc ? NULL : calloc(n, bytes);
}

// The harness supplies one current GL context, one sync object and a fake display.
typedef unsigned GLenum, GLbitfield;
typedef uint64_t GLuint64;
typedef struct gl_sync_object {
   unsigned Name, RefCount, DeletePending, SyncCondition, Flags, StatusFlag, mutex;
   struct pipe_fence_handle *fence;
} *GLsync;
struct shared {
   bool HasExternallySharedImages;
   unsigned RefCount, Mutex;
};
struct gl_context { struct pipe_context *pipe; struct shared *Shared; };
struct st_context { struct gl_context *ctx; struct pipe_context *pipe; struct pipe_screen *screen; };
static struct st_context st;
static struct gl_sync_object sync_object;
static GLsync new_sync_object(struct gl_context *ctx)
{
   assert(!sync_object.fence);
   memset(&sync_object, 0, sizeof(sync_object));
   return &sync_object;
}
static GLsync _mesa_get_and_ref_sync(struct gl_context *ctx, GLsync obj, bool ref)
{
   assert(obj == &sync_object && obj->RefCount == 1 && ref);
   ++obj->RefCount;
   return obj;
}
static void _mesa_unref_sync_object(struct gl_context *ctx, GLsync obj, unsigned n)
{
   assert(obj == &sync_object && obj->RefCount == 2 && n == 1);
   --obj->RefCount;
}

enum {
   GL_FALSE, GL_TRUE, GL_SYNC_GPU_COMMANDS_COMPLETE, GL_ALREADY_SIGNALED,
   GL_TIMEOUT_EXPIRED, GL_CONDITION_SATISFIED, GL_WAIT_FAILED,
   PIPE_FLUSH_ASYNC = 1, PIPE_FLUSH_HINT_FINISH = 2, PIPE_FLUSH_END_OF_FRAME = 4,
   PIPE_FLUSH_FENCE_FD = 8, PIPE_FLUSH_DEFERRED = 16, GL_SYNC_FLUSH_COMMANDS_BIT = 1,
   ST_FLUSH_FRONT = 1, ST_FLUSH_END_OF_FRAME = 2, ST_FLUSH_FENCE_FD = 4, ST_FLUSH_WAIT = 8
};
#define GLAPIENTRY
#define GET_CURRENT_CONTEXT(c) struct gl_context *c = st.ctx
#define ASSERT_OUTSIDE_BEGIN_END_WITH_RETVAL(...) ((void)0)
#define ASSERT_OUTSIDE_BEGIN_END(...) ((void)0)
#define MESA_TRACE_FUNC() ((void)0)
#define FLUSH_VERTICES(...) ((void)0)
#define _mesa_error(...) abort()
#define _mesa_set_add(...) ((void)0)
#define _mesa_glthread_finish(ctx) ((void)0)
static struct st_context *st_context(struct gl_context *ctx) { assert(st.ctx == ctx); return &st; }
#define st_context_free_zombie_objects(s) ((void)0)
#define st_flush_bitmap_cache(s) ((void)0)
#define st_manager_flush_swapbuffers() ((void)0)
#define st_manager_flush_frontbuffer(s) ((void)0)

typedef int EGLBoolean, EGLDisplay;
typedef struct ps5_egl_surface {
   bool window;
   unsigned swap_interval, buffer_index;
   struct { unsigned stamp; } drawable;
} *EGLSurface;
enum { EGL_FALSE, EGL_TRUE, EGL_BAD_DISPLAY, EGL_BAD_SURFACE, EGL_BAD_CURRENT_SURFACE };
static struct { struct pipe_screen *screen; } ps5_display;
static struct { struct st_context *st; void *hud; } current = {&st, NULL}, *ps5_current_context = &current;
static struct ps5_egl_surface surface, *ps5_current_draw = &surface;
static unsigned callbacks, failure, error, flips;
#define EGLAPI
#define EGLAPIENTRY
#define PS5_EGL_LOCK() ((void)0)
#define ps5_surface(handle) (handle)
#define ps5_valid_display(display, init) ((display) == 1)
#define ps5_set_error(e) (error = (e))
#define hud_run(...) abort()
#define ST_INVALIDATE_FB_STATE (1 << 4)
static unsigned invalidations;
static inline void st_context_invalidate_state(struct st_context *context, unsigned flags)
{
   assert(context == &st && flags == ST_INVALIDATE_FB_STATE);
   assert(surface.window && !failure);
   ++invalidations;
   assert(surface.drawable.stamp == invalidations);
   assert(surface.buffer_index == (invalidations & 1));
}

static void ps5_before_swap_flush(void *data)
{
   assert(data == &surface);
   ++callbacks;
}
static int ps5_screen_prepare_present(struct pipe_screen *screen)
{
   assert(ps5_deferred_mutex && screen == ps5_display.screen);
   return failure == 1 ? -1 : 0;
}
static int present(unsigned index, unsigned interval)
{
   assert(ps5_deferred_mutex && index == surface.buffer_index && interval == surface.swap_interval);
   ++flips;
   return failure == 2 ? -2 : 0;
}
static int (*ps5_agc_gate2_present)(unsigned, unsigned) = present;

#define calloc fence_alloc
#include "flush-production.h"
#undef calloc

static void write_pending(unsigned word)
{
   assert(!ps5_deferred.owner);
   ps5_deferred.owner = &st;
   ps5_deferred.count = 1;
   ps5_deferred.slots[0] = word;
}

static void balanced(void)
{
   uint64_t allocated, freed;
   ps5_test_fence_counts(&allocated, &freed);
   assert(allocated == freed && !ps5_deferred_mutex && !sync_object.mutex);
}

static GLsync fence(void)
{
   GLsync sync = _mesa_FenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
   assert(sync && sync->RefCount == 1);
   return sync;
}

static void completion(void)
{
   write_pending(1);
   _mesa_Flush();
   assert(!visible && !blocking && ps5_inflight_count == 1 && !ps5_fences_created);
   GLsync older = fence();
   write_pending(2);
   _mesa_Flush();
   assert(ps5_inflight_count == 2 && !visible);
   assert(_mesa_ClientWaitSync(older, 0, 0) == GL_TIMEOUT_EXPIRED && !now);
   assert(_mesa_ClientWaitSync(older, 0, 250000) == GL_TIMEOUT_EXPIRED);
   assert(!blocking && !visible && ps5_inflight_count == 2);
   assert(now >= 250000 && now <= 280000);
   // Both markers can be ready. Polling the old fence must only consume its own prefix.
   ready = 2;
   assert(_mesa_ClientWaitSync(older, 0, 0) == GL_ALREADY_SIGNALED);
   assert(visible == 1 && ps5_inflight_count == 1 && !older->fence && ready == 1);
   ps5_current_context = NULL;
   assert(eglWaitClient() && visible == 1 && ps5_inflight_count == 1);
   ps5_current_context = &current;
   assert(eglWaitClient() && visible == 2 && !ps5_inflight_count && !ready);
   write_pending(3);
   _mesa_Finish();
   assert(visible == 3 && !ps5_inflight_count);
   write_pending(4);
   assert(_mesa_ClientWaitSync(fence(), GL_SYNC_FLUSH_COMMANDS_BIT, UINT64_MAX) == GL_CONDITION_SATISFIED);
   assert(visible == 4 && !ps5_inflight_count);
   balanced();

   // A null Gallium fence means completion to Mesa. Allocation failure must drain.
   fail_alloc = true;
   uint64_t before = ps5_fences_created;
   write_pending(5);
   _mesa_Flush();
   assert(visible == 4 && ps5_inflight_count == 1);
   _mesa_Finish();
   assert(visible == 5);
   write_pending(6);
   assert(eglWaitClient() && visible == 6);
   write_pending(7);
   GLsync sync = fence();
   assert(visible == 7 && !sync->fence);
   assert(_mesa_ClientWaitSync(sync, 0, 0) == GL_ALREADY_SIGNALED);
   write_pending(8);
   assert(eglWaitGL() && visible == 8);
   assert(before == ps5_fences_created && !ps5_inflight_count);
   fail_alloc = false;
   balanced();
}

static void swaps(void)
{
   uint64_t before = ps5_fences_created;
   unsigned successes = 0, attempts = 0;
   for (unsigned i = 0; i < 100000; ++i) {
      surface.swap_interval = i & 1;
      failure = (i == 18 || i == 19) ? 1 : (i == 42 || i == 43) ? 2 : 0;
      unsigned index = surface.buffer_index, waits = blocking;
      write_pending(i + 10);
      error = 0;
      assert(eglSwapBuffers(1, &surface) == !failure);
      assert(error == (failure ? EGL_BAD_SURFACE : 0));
      attempts += failure != 1;
      successes += !failure;
      assert(surface.buffer_index == (index ^ !failure));
      assert(invalidations == successes);
      assert(surface.drawable.stamp == successes && callbacks == i + 1 && flips == attempts);
      if (surface.swap_interval)
         assert(visible == i + 10 && !ps5_inflight_count && blocking > waits);
      else
         assert(visible != i + 10 && ps5_inflight_count == 1 && blocking == waits);
      balanced();
   }
   assert(ps5_fences_created == before + 50000 && successes == 99996);
   surface.window = false;
   surface.swap_interval = 0;
   write_pending(99);
   assert(eglSwapBuffers(1, &surface) && visible == 99 && callbacks == 100000);
   assert(invalidations == successes);
   assert(!ps5_inflight_count && !ps5_deferred.owner);
   balanced();
}

int main(int argc, char **argv)
{
   struct pipe_screen screen = {ps5_fence_reference, ps5_fence_finish};
   struct pipe_context pipe = {&screen, ps5_flush};
   struct shared shared = {.RefCount = 1};
   struct gl_context ctx = {&pipe, &shared};
   st = (struct st_context){&ctx, &pipe, &screen};
   ps5_display.screen = &screen;
   surface.window = true;
   surface.swap_interval = 1;
   if (argc == 1) {
      completion();
      swaps();
      return 0;
   }
   // Each injected native timeout must terminate the process before any release.
   write_pending(7);
   stalled = true;
   fail_alloc = !strcmp(argv[1], "allocation");
   if (!strcmp(argv[1], "finish") || fail_alloc)
      _mesa_Finish();
   else if (!strcmp(argv[1], "client"))
      eglWaitClient();
   else if (!strcmp(argv[1], "swap"))
      eglSwapBuffers(1, &surface);
   else if (!strcmp(argv[1], "sync"))
      _mesa_ClientWaitSync(fence(), 0, UINT64_MAX);
   abort();
}
