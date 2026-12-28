// SPDX-License-Identifier: GPL-3.0-or-later
/* Optional native compiler cache. The application supplies a private writable
 * directory through PS5_SHADER_CACHE_DIR. Missing/unwritable caches are misses. */
#include "compiler/nir/nir_serialize.h"
#include "util/mesa-blake3.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <unistd.h>

#ifdef PS5_DRAW_PROFILE
/* Shared compiler work can run on several contexts/threads. Report lifetime
 * totals at the existing profile boundary, never print on a hit by default. */
static struct {
   uint64_t hits, compute_hits, misses, bypass, read_bytes, writes, written_bytes;
   uint64_t second_probes, second_hits;
   uint64_t compilations, failures, lookup_ns, compile_ns, longest_ns, store_ns;
} ps5_shader_stats;

#define SHADER_ADD(field, value) \
   ((void)__atomic_fetch_add(&ps5_shader_stats.field, (uint64_t)(value), __ATOMIC_RELAXED))
#define SHADER_READ(field) __atomic_load_n(&ps5_shader_stats.field, __ATOMIC_RELAXED)
#define SHADER_START(name) const uint64_t name = os_time_get_nano()
#define SHADER_VERBOSE() ps5_profile_log()

static void
ps5_shader_profile_report(void)
{
   printf("[ps5-shader-slots] scope=process second_probes=%" PRIu64 " second_hits=%" PRIu64 "\n",
          SHADER_READ(second_probes), SHADER_READ(second_hits));
   printf("[ps5-shader-summary] scope=process hits=%" PRIu64 " compute_hits=%" PRIu64
          " misses=%" PRIu64 " bypass=%" PRIu64 " read_bytes=%" PRIu64
          " writes=%" PRIu64 " written_bytes=%" PRIu64 " compilations=%" PRIu64
          " failures=%" PRIu64 " lookup_ns=%" PRIu64 " compile_ns=%" PRIu64
          " longest_ns=%" PRIu64 " store_ns=%" PRIu64 "\n",
          SHADER_READ(hits), SHADER_READ(compute_hits), SHADER_READ(misses), SHADER_READ(bypass),
          SHADER_READ(read_bytes), SHADER_READ(writes), SHADER_READ(written_bytes),
          SHADER_READ(compilations), SHADER_READ(failures), SHADER_READ(lookup_ns),
          SHADER_READ(compile_ns), SHADER_READ(longest_ns), SHADER_READ(store_ns));
}
#else
#define SHADER_ADD(field, value) ((void)0)
#define SHADER_START(name) ((void)0)
#define SHADER_VERBOSE() false
#endif

#ifdef PS5_SHADER_CACHE_BUILD_ID
#define PS5_SHADER_CACHE_SLOTS 65536u
#define PS5_SHADER_CACHE_LIMIT (64u * 1024u)

/* Bound the number of possible names for a stable budget in a private
 * directory. Do not scan, truncate or delete files when the setting changes. */
static unsigned
ps5_shader_cache_slots(const char *budget)
{
   if (!budget)
      return PS5_SHADER_CACHE_SLOTS;
   uint64_t bytes = 0;
   for (; *budget; ++budget) {
      if (*budget < '0' || *budget > '9')
         return 0;
      unsigned digit = *budget - '0';
      if (bytes > (UINT64_MAX - digit) / 10)
         return 0;
      bytes = bytes * 10 + digit;
   }
   uint64_t slots = bytes / PS5_SHADER_CACHE_LIMIT;
   return slots > PS5_SHADER_CACHE_SLOTS ? PS5_SHADER_CACHE_SLOTS : (unsigned)slots;
}

struct ps5_shader_cache_record {
   uint8_t key[BLAKE3_KEY_LEN];
   uint8_t digest[BLAKE3_KEY_LEN];
   uint32_t wrapper_size, code_size;
   PsbcShaderMetadata metadata;
};

static void
ps5_shader_cache_digest(const struct ps5_shader_cache_record *record,
                        const PsbcShaderOutput *output, uint8_t *digest)
{
   blake3_hasher hash;
   _mesa_blake3_init(&hash);
   _mesa_blake3_update(&hash, &record->wrapper_size,
                       sizeof(*record) - offsetof(struct ps5_shader_cache_record, wrapper_size));
   _mesa_blake3_update(&hash, output->data, output->size);
   _mesa_blake3_update(&hash, output->machine_code, output->machine_code_size);
   _mesa_blake3_final(&hash, digest);
}

/* Native stdio has reported ferror after a complete read followed by
 * EOF in a new context. Use the byte counts from the same open descriptor
 * for both the payload and the required end-of-record check. */
static ssize_t
ps5_shader_cache_read_some(int fd, void *data, size_t size)
{
   ssize_t n;
   do {
      n = read(fd, data, size);
   } while (n < 0 && errno == EINTR);
   return n;
}

static bool
ps5_shader_cache_read_exact(int fd, void *data, size_t size)
{
   uint8_t *dst = data;
   while (size) {
      ssize_t n = ps5_shader_cache_read_some(fd, dst, size);
      if (n <= 0)
         return false;
      dst += n;
      size -= n;
   }
   return true;
}

static bool
ps5_shader_cache_read(const char *path, const uint8_t *key, PsbcShaderOutput *out, bool *occupied)
{
   *occupied = false;
   struct ps5_shader_cache_record record;
   PsbcShaderOutput cached = {0};
   uint8_t digest[BLAKE3_KEY_LEN];
   int fd = open(path, O_RDONLY);
   if (fd < 0)
      return false;
   bool valid = ps5_shader_cache_read_exact(fd, &record, sizeof(record)) &&
      record.code_size &&
      record.wrapper_size <= PS5_SHADER_CACHE_LIMIT - sizeof(record) &&
      record.code_size <= PS5_SHADER_CACHE_LIMIT - sizeof(record) - record.wrapper_size;
   if (valid && memcmp(record.key, key, sizeof(record.key))) {
      *occupied = true;
      close(fd);
      return false;
   }
   if (valid) {
      cached.size = record.wrapper_size;
      cached.machine_code_size = record.code_size;
      cached.metadata = record.metadata;
      cached.data = malloc(cached.size ? cached.size : 1);
      cached.machine_code = malloc(cached.machine_code_size);
      uint8_t extra;
      valid = cached.data && cached.machine_code &&
         ps5_shader_cache_read_exact(fd, cached.data, cached.size) &&
         ps5_shader_cache_read_exact(fd, cached.machine_code, cached.machine_code_size) &&
         ps5_shader_cache_read_some(fd, &extra, 1) == 0;
      if (valid) {
         ps5_shader_cache_digest(&record, &cached, digest);
         valid = !memcmp(record.digest, digest, sizeof(digest));
      }
   }
   if (close(fd))
      valid = false;
   if (!valid) {
      psbc_free_output(&cached);
      return false;
   }
   *out = cached;
   return true;
}

/* Pair adjacent slots. One read suffices on a primary hit or an empty
 * slot. A different key can use the other slot without displacing the
 * first. If both are taken, keep the original replacement policy. */
static int
ps5_shader_cache_lookup(const char *directory, unsigned slots, const uint8_t *key,
                        PsbcShaderOutput *out, char *path, size_t capacity)
{
   if (!slots) return -1;
   const unsigned first = (key[0] | (unsigned)key[1] << 8) % slots;
   const unsigned second = first ^ 1u;
   int n = snprintf(path, capacity, "%s/%03x.bin", directory, first);
   if (n <= 0 || (size_t)n >= capacity)
      return -1;
   bool occupied;
   if (ps5_shader_cache_read(path, key, out, &occupied))
      return 1;
   if (!occupied || second >= slots)
      return 0;
   SHADER_ADD(second_probes, 1);
   /* Both names in a pair are the same length. */
   snprintf(path, capacity, "%s/%03x.bin", directory, second);
   if (ps5_shader_cache_read(path, key, out, &occupied)) {
      SHADER_ADD(second_hits, 1);
      return 1;
   }
   if (occupied)
      snprintf(path, capacity, "%s/%03x.bin", directory, first);
   return 0;
}

/* A native title does not load the module providing mkstemp. Reserve a
 * sibling exclusively so readers only see complete records after rename.
 * A concurrent writer or interrupted run can already own a candidate name. */
static int
ps5_shader_cache_create(const char *path, char *temporary, size_t capacity)
{
   static unsigned sequence;
   unsigned pid = (unsigned)getpid();
   for (unsigned attempt = 0; attempt < 16; ++attempt) {
      unsigned id = __atomic_fetch_add(&sequence, 1, __ATOMIC_RELAXED);
      int n = snprintf(temporary, capacity, "%s.%08x.%08x", path, pid, id);
      if (n <= 0 || (size_t)n >= capacity)
         return -1;
      int fd = open(temporary, O_WRONLY | O_CREAT | O_EXCL, 0600);
      if (fd >= 0 || errno != EEXIST)
         return fd;
   }
   return -1;
}

static size_t
ps5_shader_cache_write(const char *path, const uint8_t *key, const PsbcShaderOutput *out)
{
   struct ps5_shader_cache_record record = {0};
   if (!out->machine_code_size || out->size > PS5_SHADER_CACHE_LIMIT - sizeof(record) ||
       out->machine_code_size > PS5_SHADER_CACHE_LIMIT - sizeof(record) - out->size)
      return 0;
   memcpy(record.key, key, sizeof(record.key));
   record.wrapper_size = out->size;
   record.code_size = out->machine_code_size;
   record.metadata = out->metadata;
   ps5_shader_cache_digest(&record, out, record.digest);
   char temporary[4096];
   int fd = ps5_shader_cache_create(path, temporary, sizeof(temporary));
   if (fd < 0)
      return 0;
   FILE *file = fdopen(fd, "wb");
   if (!file) {
      close(fd);
      unlink(temporary);
      return 0;
   }
   bool written = fwrite(&record, sizeof(record), 1, file) == 1 &&
      fwrite(out->data, 1, out->size, file) == out->size &&
      fwrite(out->machine_code, 1, out->machine_code_size, file) == out->machine_code_size;
   if (fclose(file))
      written = false;
   if (written && !rename(temporary, path))
      return sizeof(record) + out->size + out->machine_code_size;
   unlink(temporary);
   return 0;
}
#endif

static PsbcResult
ps5_compile_nir_measured(const nir_shader *nir, const PsbcCompileOptions *options,
                         PsbcShaderOutput *out)
{
   SHADER_START(start);
   PsbcResult result = psbc_compile_nir(nir, options, out);
#ifdef PS5_DRAW_PROFILE
   const uint64_t elapsed = os_time_get_nano() - start;
   SHADER_ADD(compilations, 1);
   SHADER_ADD(compile_ns, elapsed);
   if (result != PSBC_RESULT_OK)
      SHADER_ADD(failures, 1);
   uint64_t peak = SHADER_READ(longest_ns);
   while (elapsed > peak &&
          !__atomic_compare_exchange_n(&ps5_shader_stats.longest_ns, &peak, elapsed, true,
                                       __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
#endif
   return result;
}

static PsbcResult
ps5_compile_cached_nir(const nir_shader *nir, const PsbcCompileOptions *options,
                       PsbcShaderOutput *out)
{
#ifdef PS5_SHADER_CACHE_BUILD_ID
   const char *directory = getenv("PS5_SHADER_CACHE_DIR");
   unsigned slots = directory && directory[0] ?
      ps5_shader_cache_slots(getenv("PS5_SHADER_CACHE_MAX_BYTES")) : 0;
   if (slots) {
      SHADER_START(start);
      struct blob blob;
      uint8_t key[BLAKE3_KEY_LEN];
      char path[4096];
      /* Callers zero-initialize the complete options, including inactive slots.
       * Encode string contents instead of the process-specific pointer. */
      PsbcCompileOptions canonical;
      memcpy(&canonical, options, sizeof(canonical));
      canonical.entrypoint = NULL;
      blob_init(&blob);
      blob_write_bytes(&blob, PS5_SHADER_CACHE_BUILD_ID, sizeof(PS5_SHADER_CACHE_BUILD_ID));
      blob_write_bytes(&blob, &canonical, sizeof(canonical));
      blob_write_string(&blob, options->entrypoint ? options->entrypoint : "main");
      nir_serialize(&blob, nir, true);
      bool valid = !blob.out_of_memory;
      if (valid)
         _mesa_blake3_compute(blob.data, blob.size, key);
      blob_finish(&blob);
      int hit = valid ? ps5_shader_cache_lookup(directory, slots, key, out, path, sizeof(path)) : -1;
      if (hit >= 0) {
         SHADER_ADD(lookup_ns, os_time_get_nano() - start);
         if (hit) {
            SHADER_ADD(hits, 1);
            if (options->stage == PSBC_STAGE_COMPUTE)
               SHADER_ADD(compute_hits, 1);
            SHADER_ADD(read_bytes, sizeof(struct ps5_shader_cache_record) +
                       out->size + out->machine_code_size);
            if (SHADER_VERBOSE())
               printf("[ps5-shader-cache] hit stage=%u bytes=%zu\n", options->stage,
                      out->machine_code_size);
            return PSBC_RESULT_OK;
         }
         SHADER_ADD(misses, 1);
         PsbcResult result = ps5_compile_nir_measured(nir, options, out);
         if (result == PSBC_RESULT_OK) {
            SHADER_START(store);
            size_t written = ps5_shader_cache_write(path, key, out);
            SHADER_ADD(store_ns, os_time_get_nano() - store);
            if (written) {
               SHADER_ADD(writes, 1);
               SHADER_ADD(written_bytes, written);
            }
         }
         if (SHADER_VERBOSE())
            printf("[ps5-shader-cache] miss stage=%u result=%d\n", options->stage, result);
         return result;
      }
   }
#endif
   SHADER_ADD(bypass, 1);
   return ps5_compile_nir_measured(nir, options, out);
}
