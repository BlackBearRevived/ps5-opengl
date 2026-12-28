// SPDX-License-Identifier: GPL-3.0-or-later
/* Extra checks and samples only for the finite showcase benchmark. */
enum { MAX_SAMPLES = 8192, PROBE_SIDE = 256 };
static int64_t intervals[MAX_SAMPLES];
static unsigned samples;

static uint32_t opaque_checksum;
static int sampled_opaque, opaque_varies;

static uint32_t
hash_bytes(uint32_t value, const void *data, size_t bytes)
{
   const unsigned char *p = data;
   for (size_t i = 0; i < bytes; ++i)
      value = (value ^ p[i]) * 16777619u;
   return value;
}

/* Capture opaque geometry separately from the additive particles and bloom.
 * Complete all probes on the first frame, outside the measurement window. */
static void
sample_opaque(int width, int height)
{
   static unsigned char rgba[PROBE_SIDE * PROBE_SIDE * 4];
   glReadPixels((width - PROBE_SIDE) / 2, (height - PROBE_SIDE) / 2, PROBE_SIDE, PROBE_SIDE,
                GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   opaque_checksum = hash_bytes(2166136261u, rgba, sizeof(rgba));
   for (size_t i = 4; i < sizeof(rgba); i += 4)
      opaque_varies |= memcmp(rgba + i, rgba, 3) != 0;
   sampled_opaque = 1;
}

typedef float instance_record[12];

static int
compare_instance(const void *a, const void *b)
{
   return memcmp(a, b, sizeof(instance_record));
}

static struct draw_elements_indirect actual[2];
static uint32_t objects, state;

/* The same visible instances can arrive in a different order each run.
 * Draw the first frame from an ordered copy. The GPU command and count
 * buffers are used directly, as are all buffers in subsequent frames. */
static GLuint
prepare_reference(const struct scene *s)
{
   uint32_t draws = 0;
   glMemoryBarrier(GL_BUFFER_UPDATE_BARRIER_BIT);
   glGetNamedBufferSubData(s->command_buffer, 0, sizeof(actual), actual);
   glGetNamedBufferSubData(s->count_buffer, 0, sizeof(draws), &draws);
   if (glGetError() != GL_NO_ERROR || draws != 2)
      return 0;
   for (unsigned i = 0; i < 2; ++i) {
      struct draw_elements_indirect expected = s->commands[i];
      expected.instance_count = actual[i].instance_count;
      if (!expected.instance_count || expected.instance_count > (i ? CUBES : GEMS) ||
          memcmp(&expected, &actual[i], sizeof(expected)))
         return 0;
   }
   /* Each command occupies a separate range. Sort a copy because atomic
    * append order can vary. Leave the original GPU buffers untouched. */
   static instance_record ordered[INSTANCES];
   objects = 2166136261u;
   for (unsigned i = 0; i < 2; ++i) {
      instance_record *visible = ordered + actual[i].base_instance;
      size_t count = actual[i].instance_count;
      size_t bytes = count * sizeof(visible[0]);
      glGetNamedBufferSubData(s->visible_buffer, actual[i].base_instance * sizeof(visible[0]),
                              bytes, visible);
      for (size_t j = 0; j < count; ++j) {
         for (unsigned k = 0; k < 12; ++k)
            if (!__builtin_isfinite(visible[j][k]))
               return 0;
         if (!(visible[j][3] > 0.0f))
            return 0;
      }
      qsort(visible, count, sizeof(visible[0]), compare_instance);
      objects = hash_bytes(objects, visible, bytes);
   }
   /* Read the entire particle buffer with a bounded temporary allocation. */
   enum { CHUNK = 4096 };
   static float particles[CHUNK][8];
   state = 2166136261u;
   for (unsigned first = 0; first < PARTICLES; first += CHUNK) {
      unsigned count = PARTICLES - first < CHUNK ? PARTICLES - first : CHUNK;
      size_t bytes = count * sizeof(particles[0]);
      glGetNamedBufferSubData(s->particle_buffer, first * sizeof(particles[0]), bytes, particles);
      for (unsigned j = 0; j < count; ++j)
         for (unsigned k = 0; k < 8; ++k)
            if (!__builtin_isfinite(particles[j][k]))
               return 0;
      state = hash_bytes(state, particles, bytes);
   }
   GLuint buffer = 0;
   glCreateBuffers(1, &buffer);
   glNamedBufferStorage(buffer, sizeof(ordered), ordered, 0);
   if (glGetError() != GL_NO_ERROR) {
      glDeleteBuffers(1, &buffer);
      return 0;
   }
   return buffer;
}

static int
verify_scene(int width, int height)
{
   static unsigned char rgba[PROBE_SIDE * PROBE_SIDE * 4];
   glReadPixels((width - PROBE_SIDE) / 2, (height - PROBE_SIDE) / 2, PROBE_SIDE, PROBE_SIDE,
                GL_RGBA, GL_UNSIGNED_BYTE, rgba);
   if (glGetError() != GL_NO_ERROR || !sampled_opaque || !opaque_varies)
      return 0;
   say(TAG " snapshot instances=%08x particles=%08x opaque=%08x", objects, state, opaque_checksum);
   /* Retain the final sample separately. Small changes during additive
    * blending and bloom can change a checksum even within one build. */
   uint32_t checksum = 2166136261u;
   uint32_t totals[3] = {0};
   unsigned different = 0;
   for (size_t i = 0; i < sizeof(rgba); i += 4) {
      different += memcmp(rgba + i, rgba, 3) != 0;
      for (unsigned c = 0; c < 3; ++c)
         totals[c] += rgba[i + c];
   }
   checksum = hash_bytes(checksum, rgba, sizeof(rgba));
   say(TAG " reference commands=%u gems=%u cubes=%u pixels=%u different=%u "
       "red=%u green=%u blue=%u rgba=%08x",
       2u, actual[0].instance_count, actual[1].instance_count,
       (unsigned)(PROBE_SIDE * PROBE_SIDE), different, totals[0], totals[1], totals[2], checksum);
   return different != 0;
}

static int
compare_interval(const void *left, const void *right)
{
   int64_t a = *(const int64_t *)left, b = *(const int64_t *)right;
   return (a > b) - (a < b);
}

/* Start-to-start CPU intervals include the entire swap and any HUD work.
 * A long interval is a CPU pacing indicator, not a measured display miss. */
static int
report_intervals(unsigned refresh_hz)
{
   if (samples == 0 || (refresh_hz != 60 && refresh_hz != 120))
      return 0;
   int64_t sum = 0;
   unsigned long_frames = 0;
   for (unsigned i = 0; i < samples; ++i) {
      sum += intervals[i];
      long_frames += intervals[i] > 1500000000LL / refresh_hz;
   }
   qsort(intervals, samples, sizeof(intervals[0]), compare_interval);
   say(TAG " pacing samples=%u refresh=%u total_ns=%lld p50_ns=%lld p95_ns=%lld "
       "p99_ns=%lld max_ns=%lld over_1_5=%u", samples, refresh_hz, (long long)sum,
       (long long)intervals[(samples * 50 + 99) / 100 - 1],
       (long long)intervals[(samples * 95 + 99) / 100 - 1],
       (long long)intervals[(samples * 99 + 99) / 100 - 1],
       (long long)intervals[samples - 1], long_frames);
   return intervals[0] > 0;
}
