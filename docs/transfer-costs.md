# Transfer and staging costs

Build an SDK with `PS5_DRAW_PROFILE=1` to collect the native
`[ps5-transfer-summary]` lines. These process-wide totals are printed
with the existing context report. Periodic reports during drawing remain
opt-in through `PS5_DRAW_PROFILE_LOG=1`.

| Path | Unit of work |
| --- | --- |
| `read-color`, `read-depth` | Convert a tiled texture read into linear staging storage |
| `write-color`, `write-depth` | Publish a staged CPU write, including sample replication |
| `stage-color`, `stage-depth` | Copy a draw attachment into or out of its temporary rendering layout |
| `mip-depth`, `mip-small`, `mip-other` | CPU filter one output layer, classified by depth first, then size below the GPU blit threshold, then other ineligible or rejected GPU work |
| `mip-gpu` | Queue a GPU mip level and synchronize before any CPU filtering of its result |
| `resolve-gpu`, `resolve-color`, `resolve-depth` | Attempt a GPU color resolve, CPU color resolve or CPU depth/stencil resolve |
| `blit-cpu` | Enter a non-resolve blit fallback |
| `texture-sync` | Request synchronization before CPU access to a texture, including calls that find it ready |

`calls` counts operations. `bytes` counts logical copied CPU payload,
including four bytes for depth plus one for packed stencil, or output bytes
for CPU mip filtering. GPU paths, synchronization and top-level blit/resolve
timers leave their byte count zero. Any staging inside a blit has separate
counters. Direct linear maps do not copy through the tiled conversion loops.

`ns` is elapsed CPU time including cache maintenance inside each operation.
`peak_ns` is the longest call. Some intervals overlap, for example a mip
generation that waits for a texture. Compare individual paths and use a
whole-workload timer to measure the total. Treat GPU timings here as CPU
submission or synchronization costs.

For `texture-sync`, `retired_batches` counts FIFO batches collected during
texture synchronization, including older batches before a dependency.
A ready texture can add a call with zero retirements. One call can
retire multiple batches. A retirement can find the GPU already finished.
The count excludes buffer-only accesses and scanout flip waits.

With queued window presentation, `presents` counts queue requests.
`peak_frame_calls`, `peak_frame_bytes`, `peak_frame_ns` and
`peak_frame_batches` give the largest interval totals for each path.
These peaks may come from different intervals between requests.
The first interval includes initialization. Divide cumulative counts or bytes
by presents only for a window workload with a matching measurement interval.
Offscreen tests report zero presents and zero frame peaks. Their operation
counts and times remain available.

## Compare costs in a native application

Run `python3 tools/transfer_profile.py APP_LOG` on a completed native
test with draw profiling enabled. The report ranks paths by cumulative
CPU nanoseconds. Check `calls`, logical `bytes`, `peak_ns` and
`peak_frame_ns` alongside the ranking. The process-wide counters can
appear more than once as GL contexts are destroyed. The tool checks that
each snapshot ends with the CPU cache report, rejects missing or decreasing
totals, and uses only the last snapshot. It keeps the requested CPU cache
range sizes separate from the logical transfer payload.

A tiled color read of one pixel now invalidates the cache lines covering
that texel. Bounds are checked against the remaining allocation after the
layer offset. Synchronization before the read and publication after a
write are unchanged. Larger regions retain the full-allocation invalidation.

## Tiled depth reads

For single-sample Z32 float reads of at least 32×8 pixels, the driver
precomputes 64 column offsets per layer. A row address includes the
layer XOR. Each aligned pair of floats then shares one eight-byte copy.
An odd origin or a final pixel uses a four-byte copy. Small reads and
packed depth/stencil continue to use the scalar address calculation.
The staging size and cache maintenance rules are unchanged.

Run `python3 tests/ps5/test_depth_subresources.py --fault-checks` to
check the driver against AMD layout tables. The test covers misaligned
subrectangles, multiple layers, short allocations and deliberate errors
in the column index.

## Small color mip levels

The CPU filter processes complete 2×2 footprints in groups of up to 32
output pixels. It uses Mesa to unpack the two source rows and pack each
result row. The sums follow the scalar order, including the alpha channel.
This path covers normalized R8, RG8, RGBA8, BGRA8 and sRGB RGBA8. Odd and
one-dimensional footprints, depth and filtering across slices keep the
scalar path. The GPU dispatch threshold is unchanged.

After the host compiler build, run `python3 tests/ps5/test_color_mip_rows.py`
to compare exact bytes and destination guards with the scalar Mesa filter
for widths 1 through 257 and eight input patterns per format.

## Reproduction

Run `make test`, `make test-staging` and `make test-regressions`.
The sanitizer test exercises real address equations and checks the bulk
32-bit read against scalar offsets on all 16 layer patterns and all four
start and end alignments. The test also checks allocation bounds, untouched
padding and the remaining format paths.

For an optional host comparison run
`python3 tests/ps5/test_native_srgb_transfer.py --benchmark`. After the
sanitizer checks it compiles a separate optimized binary. It alternates
the scalar loop and the current copy, checks their output after every
pair, and prints median and nearest-rank p95 nanoseconds for 21 pairs
after two warmups. The first two cases stay on the scalar path. Inset
reads start at (3, 7) with width reduced by 9 and height by 11. The
times cover only the CPU copy, excluding allocation, cache maintenance,
GPU work and synchronization. Clock overhead dominates tiny reads.

For a [managed PS5 check](testing.md), freeze the folder produced by

```sh
PS5_OPENGL_PREFIX="$DYNAMIC_PREFIX" \
  bash tools/build-native-test-app.sh egl_public_gl46_transfers
```

The gate uses a 512×256 asymmetric quadrant pattern. It checks all pixels
for a full color read, a 503×245 inset, a floating-point depth read, a
four-sample color resolve and every generated mip level through 1×1.
The last two levels check mixed channels with one unit of tie rounding.
It measures 32 completed GL
operations per case after three warmups, with verification outside timing.
Resolve and mip verification also read data, so profile totals cover more
than the timed intervals. Use the case medians to compare the same scene.
The maximum of 32 samples is a diagnostic, with too few samples for p99.

Run `python3 tools/check-transfers.py APP_LOG` on each native capture. It
checks the dimensions, timing order, minimum readback traffic and all
35 resolves and 315 mip levels. It ranks the five cases by median time
through completion. Keep the path counters separate because verification
reads also contribute to them.
