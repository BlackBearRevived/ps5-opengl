# Native shader cache

Set `PS5_SHADER_CACHE_DIR` before creating an OpenGL context to an existing,
application-owned writable directory. The native SDK caches compiled individual
NIR shader variants there. This supplements application shader/pipeline caches;
linked geometry and tessellation compilation retain their existing paths.

Keys cover serialized NIR, complete compiler options and entry-point contents,
plus a build fingerprint of the driver, configuration and compiler archives
(including thin archive object contents). GPU allocations and live pointers are
never persisted. Loaded code and metadata pass through the normal package builder.

There are up to 65,536 slots, each limited to 64 KiB. Adjacent slots form
pairs. A primary hit or an empty slot requires just one lookup. When a
well-formed header has a different key, the driver also checks the paired
slot. A hit there uses the same full record checks. A free paired slot can
hold the new entry without displacing the first. If both are occupied by
other keys the new entry replaces its primary slot. An odd budget leaves
the final slot unpaired.

Oversized shaders, stale builds, damaged records or unavailable storage fall
back to compilation. Atomic replacement keeps partial writes out of view.
The upper bound for record data is 4 GiB. Space is used as slots are populated.
A writer creates a temporary file exclusively in the same directory. It tries
up to 16 names if earlier files exist, then skips the store. Only a completed
file replaces the slot. An interrupted write may leave temporary files. The
application may delete its cache directory when no context is using it.

Run `python3 tests/ps5/test_shader_cache.py` for real compiler/restart checks,
input and build invalidation, corrupted-record rejection and storage fallback.
Host tests do not establish console startup or frame-time improvement.

## Disk budget

Set `PS5_SHADER_CACHE_MAX_BYTES` to a decimal byte count before creating
a context. For example, `67108864` allows 1,024 slots in a fresh private
directory. An unset value keeps the existing 65,536 slots. The driver rounds
down to whole 64 KiB slots and caps the slot count at 65,536. Values below
65,536, invalid strings and unsigned overflow disable disk caching. Use a
fresh directory when reducing a budget. Changing this setting never removes
old entries. The bound applies to the resulting record files for one stable
budget. It excludes filesystem metadata and temporary files during a write.

Compute variants use the same key, code and metadata validation as vertex
and fragment variants. The compiler still handles a miss or storage error.
The linked geometry and tessellation paths retain their in-memory reuse
checks and existing package layouts.

## Profiling and reproduction

With `PS5_DRAW_PROFILE=1`, the teardown log includes a process-wide
`[ps5-shader-summary]` with hits, compute hits, misses, bypasses, actual
record traffic, compiler calls and failures, total lookup, compilation and
write times and the longest compilation. Times are in nanoseconds.
The accompanying `[ps5-shader-slots]` line reports second lookups and hits
on those lookups. Second hits are already included in overall hits.
Counts are cumulative across contexts, so take differences between two
reports from the same process. Byte traffic counts repeated access.
`[ps5-linked-summary]` counts geometry and tessellation reuse, compiler
calls and their durations per context. Set `PS5_DRAW_PROFILE_LOG=1` before
the first draw for individual compiler and cache diagnostics.

Build the public startup test against an installed SDK with

```sh
PS5_OPENGL_PREFIX="$DYNAMIC_PREFIX" \
  bash tools/build-native-test-app.sh egl_public_gl46_startup
```

The [managed test](testing.md) creates three exclusive temporary directories
in title storage. It sets a 64 MiB budget for 1,024 possible record names.
Each pair starts a fresh EGL context with an empty cache,
then a fresh context with the populated cache. It measures EGL setup,
program creation and the first completed 256×256 offscreen frame, then 32
steady frames. All timings are from inside the application. The test checks
a compute-written SSBO and rendered color before and after steady work and
after eight linked geometry draws. Outside the timed regions it checks the
known slot names, counts their logical bytes and deletes the test records.
This works without directory enumeration. Removing each empty directory
also checks that no unexpected files remain.
A warm context may benefit from process and filesystem warmup. The compiler
test separately verifies persisted output across process restarts.

To compare native logs, run `python3 tools/check-startup.py APP_LOG` on the
reference. Add `--require-profile` for the candidate. The checker validates
the three matched cold and warm pairs, stable occupancy, compute hits and
a successful native exit. It reports first-frame medians and differences
of cumulative counters per context. The longest compilation remains a
process-wide maximum. Each steady sample covers 32 frames.
