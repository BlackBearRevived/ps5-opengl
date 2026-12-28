# PS5 startup and frame time

These short comparisons were run on a PS5 with firmware 6.02 on 28 December
2026. The two-command workload, ImGui and showcase are controls for changes
to draw submission. Each comparison used the same application sources,
resolution and profile settings on both builds. All SDKs had dynamic
2160p120 capacity, draw profiling, deferred draws, multidraw batching and
GPU presentation batching enabled. The actual presentation mode is listed
for the window workload. The descriptor, startup and short-wait studies
used the earlier compiler pair on both sides. The [compiler comparison](compiler-upgrade.md)
measures the toolchain update separately.

Each four-run comparison used the control, candidate, candidate and control
in that order. The title was closed and the shared console lock released
between launches. Application and SDK manifests were verified locally.
The console recorded no new errors during these comparisons. These are
single-device observations with two launches per build. Small timing
differences and the tails of short samples need more data.

[Startup captures](../validation/2026-12-28-startup.json) and
[workload captures](../validation/2026-12-28-workloads.json) retain the
measurements, UTC start times, full log hashes, build identities and SDK
manifest hashes. Only the relevant log lines are included. Run
`python3 -m unittest discover -s tools -p test_workload_results.py` to
replay them through the same gate parsers.

## Shader reuse and display setup

Each launch ran three cold/warm pairs. Every context linked programs and
completed a 256×256 offscreen draw with compute-written data, then rendered
32 more frames. Checks covered the image and storage buffer before and after
these frames, and again after eight linked geometry draws. A new directory
started each cold pair. The corresponding warm context reused it within the
same process. These medians include six observations per build and condition.
They exclude title launch and the later geometry control.

| Change | Condition | First frame before → after | Program creation before → after | 32 frames before → after |
| --- | --- | ---: | ---: | ---: |
| Compute cache | Cold | 30.30 → 30.77 ms | 6.68 → 5.80 ms | 2.07 → 2.10 ms |
| Compute cache | Warm | 33.59 → 33.57 ms | 5.69 → 4.47 ms | 2.08 → 2.06 ms |
| Delay display setup | Cold | 29.95 → 19.90 ms | 5.83 → 5.79 ms | 2.11 → 2.11 ms |
| Delay display setup | Warm | 33.65 → 16.66 ms | 4.40 → 4.41 ms | 2.10 → 2.03 ms |

An earlier startup test stopped when the native process tried to create
a temporary cache file through an unavailable library function. The
[cache writer](native-shader-cache.md) now opens a new file exclusively.
The test checks the bounded set of slot names directly. Both sides of the
startup comparisons used the corrected writer.

Compute caching reused all 66 warm binaries, including six compute shaders.
The directory grew from 10 files (38,740 bytes) to 11 (42,384 bytes).
Linking took less time on warm starts while display initialization dominated
the first frame. In the second experiment, waiting to open VideoOut reduced
median cold first-frame time by 33.5% and warm time by 50.5%. The control
opened and closed VideoOut in all 12 contexts. The candidate never opened
it in this workload. Both reused all 66 warm binaries. A separate native
regression completed offscreen work, opened VideoOut once for the window
and passed 601 swaps, timer ordering, stride and context lifetime checks.

In a separate collision test, the first cold run supplied the 11 real shader
key prefixes. The test selected a 30-slot budget with two colliding primary
slots and enough paired capacity to retain every entry. In both subsequent
warm runs the other slot supplied both colliding binaries. The SDK was
identical to the 1,024-slot baseline. Rebuilding the compiler changes cache
keys, so a different collision rate across SDK builds alone says little
about the replacement policy.

With display setup deferred, the six cold contexts spent a median
4.354 ms compiling 11 individual shaders and 0.930 ms storing them.
The longest individual compilation per process took 0.740 and 0.739 ms.
The corresponding warm contexts spent a median 0.509 ms looking up
records and skipped all 11 compilations. These counters exclude the
separate linked geometry measurement.

The linked geometry control made one compiler call and reused its result
seven times in each context. The median warm cost of that one call was
1.91 ms on the offscreen candidate. It occurred after the timed frames.
Tessellation was outside this workload.

## Indirect submission and descriptor reuse

Each launch covered 892 lists, including the zero-count, short and clamped
controls. All 213,164 records and the rendered outputs passed. The driver
submitted 2,918 command lists and retired 1,826 batches, covering 160,076
eligible draws. The [workload description](indirect-draws.md) explains
the padding, indexed spans, barriers, draw IDs and storage buffer checks.

The table shows the median of eight per-group statistics for each build
and size. The groups cover two producers, indexed and array draws, and
two launches. Each timed sample spans command production through
`glFinish`. The 1,024 and 8,192 command groups have only eight and three
timed samples respectively, so p95 and p99 are both the sample maximum.

| Commands | p50 before → after (ms) | p95 before → after (ms) | p99 before → after (ms) |
| ---: | ---: | ---: | ---: |
| 2 | 0.058 → 0.058 | 0.066 → 0.067 | 1.370 → 1.370 |
| 64 | 0.810 → 0.810 | 2.082 → 1.526 | 2.106 → 2.112 |
| 1,024 | 13.942 → 12.591 | 14.792 → 13.136 | 14.792 → 13.136 |
| 8,192 | 103.579 → 101.840 | 104.446 → 103.152 | 104.446 → 103.152 |

Descriptor misses fell from 45,800 per launch to 2,984 and 3,176. The
largest consistent improvement was at 1,024 commands. At 8,192 the two
builds' launch results overlap. The 64-command p95 varied across repeats.
The two-command tail persisted.

Mapping and decoding together accounted for 1.09–1.29% of measured
indirect CPU cycles. Processing the draws accounted for the rest. The
mapping share gives little reason to replace the validated CPU decoder
with a native GPU argument path on this workload.

## Waiting for short GPU work

The same indirect test was repeated with descriptor reuse on both sides
and the same queue timing counters. Both builds started with a 200 µs
poll. The original path then slept for one millisecond. The new path
requests up to eight 50 µs sleeps, checking the completion marker between
requests before falling back to the original sleep.

| Metric | Original | Short waits |
| --- | ---: | ---: |
| Total blocking wait per launch (ms) | 58.902, 57.522 | 42.179, 38.891 |
| Peak single wait per launch (ms) | 1.325, 1.320 | 1.144, 1.150 |
| Requests for a full millisecond / retirements beyond polling | 67 / 67 | 0 / 68 |
| 2 commands, p50 (ms) | 0.057 | 0.057 |
| 2 commands, p99 (ms) | 1.372 | 0.522 |
| 64 commands, p95 (ms) | 2.060 | 1.273 |
| 1,024 commands, p50 (ms) | 12.619 | 12.595 |
| 8,192 commands, p50 (ms) | 103.301 | 100.198 |

The median two-command draw barely changed. The benefit is largest in
the slowest short draws. The four runs completed the same work and passed
the same output checks. Total blocking time fell 30.4%. The duration
requested from the scheduler does not guarantee the actual wake time.

## Dear ImGui control at 1080p60

The public EGL ImGui benchmark used the same builds as the descriptor
comparison. Each launch measured 1,800 frames after 30 warmup frames. All
four ran at 60.000 application frames/s to three decimal places. Each
recorded 5,400 measured driver draws, nine descriptor misses and 16,470
hits including setup, and zero render or frame misses under the gate's
0.25 ms tolerance. All image probes passed.

| Build | Median render time per launch | p99 render time per launch | p99 frame interval per launch |
| --- | ---: | ---: | ---: |
| Control | 0.1908 / 0.1906 ms | 0.3425 / 0.2928 ms | 16.680 / 16.682 ms |
| Candidate | 0.1895 / 0.1890 ms | 0.2824 / 0.2798 ms | 16.676 / 16.722 ms |

At three driver draws per frame, this scene barely exercises descriptor
replacement. It checks that a small UI still meets its frame budget. The
p99 intervals vary in both directions. These CPU-side timings do not
measure display scanout.

## Dear ImGui with independent clip rectangles

The [grid benchmark](../examples/core33-imgui/README.md) varies the number
of meters while holding the screen area, 1080p target and 60 Hz application
pacing constant. Each meter uses its own clip rectangle. Every run checked
all 266,240 pixels of the grid and the three original probes twice, once
after warmup and once after measurement. The TV showed a single preview
outside the timed interval.

Each cell lists the two launches for that build. Times cover completed
offscreen draws. Descriptor counters also include 30 warmup frames and
the preview. All eight launches passed the image checks. None of the
14,400 measured frames missed a render or frame budget with a 0.25 ms
tolerance.

| Meters | Build | p50 render (ms) | p95 render (ms) | p99 render (ms) | p99 frame (ms) | Descriptor misses |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 256 | Control | 5.1854 / 5.1713 | 5.5129 / 5.4779 | 6.4255 / 5.7852 | 16.6782 / 16.6937 | 17,247 / 17,247 |
| 256 | Candidate | 5.2080 / 5.2311 | 5.5281 / 5.5328 | 6.4632 / 6.4873 | 16.7560 / 16.6765 | 17,247 / 17,247 |
| 512 | Control | 11.4014 / 11.4040 | 12.0254 / 11.9852 | 12.4041 / 12.1438 | 16.7278 / 16.7220 | 1,406,976 / 1,406,976 |
| 512 | Candidate | 10.2414 / 10.1776 | 10.7591 / 10.7202 | 11.2537 / 11.2389 | 16.6762 / 16.6779 | 46,296 / 45,864 |

The smaller grid issued 466,200 measured driver draws in 1,800 frames.
Its 259 draws per frame leave only three draws after the first batch of
256, too few for the next descriptor refill check. Misses stayed constant.
The mean of the two launch medians was 0.8% higher with reuse enabled.

The larger grid issued 927,000 measured draws. At 515 draws per frame, the
second full batch can reuse resources from the first. Mean descriptor misses
fell by 96.7%. The mean of the render medians fell from 11.403 to
10.210 ms (10.5%). Both builds submitted 16,479 lists and retired
5,493 batches per launch. This comparison measures rendering headroom
at a fixed application rate. It cannot measure the display refresh rate.

Total recorded queue wait time over a whole launch rose from
70.08 / 31.87 ms to 84.63 / 94.59 ms. Blocking retirements also rose
from 3,556 / 3,479 to 3,641 / 3,643. The increase in waits warrants
tracking even though completed render times fell at p50, p95 and p99
and no frame missed its budget.

## Compute showcase at 1080p60

The [timed showcase](../examples/core46-showcase/README.md#timed-hardware-comparison)
ran with compute bloom, 262,144 particles and 8,192 input instances. Each
launch rendered 1,797 frames. After 20 seconds of warmup, each ten-second
measurement contained 599 CPU frame intervals including presentation.
They averaged 59.94 application frames/s. None of 2,396 intervals crossed
the 25 ms threshold.

| Build | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: |
| Control | 17.004 / 17.016 | 17.176 / 17.239 | 17.234 / 17.333 | 17.530 / 17.762 |
| Candidate | 17.002 / 17.002 | 17.175 / 17.186 | 17.232 / 17.264 | 17.571 / 20.722 |

An early version had different first-frame checksums even on consecutive
runs of one executable. Compute culling uses atomic appends. Ordering a
copy of the visible instances per command on the first frame made the
samples repeatable on both software GL and the PS5. The measured frames
use the original GPU order.

Every reference contained 2,729 gems and 890 cubes. All four checksums
matched across the four runs, covering the active instance records
(`9160915d`), particle buffer (`f423d8c9`) and central 256×256 pixels before
(`631eb0ea`) and after particles, bloom and compositing (`61b1d855`). These
samples do not cover the rest of the screen or later frames.

Each launch issued 28,752 submissions, retired 7,188 batches and recorded
23 descriptor misses. Mapping and decoding took 0.67–0.73% of CPU cycles
inside indirect submission. The two-command showcase held its pacing on
both builds with no measurable throughput gain.

## Readback, mipmaps and resolves

The [transfer gate](transfer-costs.md) used a 512×256 image, three warmups
and 32 samples per operation. Each value below is the mean of the two
launch medians. Times include the GL call through completion and exclude
the subsequent validation reads.

| Path | Before (ms) | After (ms) | Change |
| --- | ---: | ---: | ---: |
| Full RGBA8 read | 1.7664 | 0.3616 | −79.53% |
| Inset 503×245 read | 1.7040 | 0.3605 | −78.84% |
| Generate nine mip levels | 0.5108 | 0.3605 | −29.43% |
| Z32 float depth read | 1.5421 | 0.4495 | −70.85% |

Color readback and the row filter used a nested six-launch comparison.
The order was scalar read, tiled read, tiled read with the row filter,
then the reverse. The two tiled read launches are the control for the row
filter. The depth comparison used four fresh launches with the row filter
enabled on both builds. Only `ps5_screen.o` changed in each SDK pair.

The row filter reduced CPU time in the seven small levels from about
0.192 to 0.039 ms per chain. The two larger levels used the GPU on both
paths. A separate verification run checked every pixel at all nine levels
of all 35 chains. Reading every level between samples changed the workload.
Its 0.363 ms median and 1.686 ms p95 are excluded from the paired results.

In the final transfer comparison, a depth read cost 0.450 ms, a color
read 0.366 ms, an inset read 0.362 ms, mip generation 0.360 ms and a
four-sample resolve 0.039 ms. This ranks operations at the tested size.
A title's total cost depends on the number and size of its operations.
The profile includes additional verification reads and overlapping waits,
so summing all path times would overstate the measured cost.

## One-pixel reads in the window regression

The regression makes 24 separate RGBA8 reads, a total of 96 bytes. The
dynamic SDK reports a 320 MiB shared render pool. A tiled read used to
request cache maintenance across the whole backing allocation, even for
a single texel. The optimized path validates and flushes just the byte
range for that texel. The CPU still acts on complete cache lines.

| Build | Total color-read CPU time in each launch | Mean per read | Requested cache ranges across the process |
| --- | ---: | ---: | ---: |
| Original | 114.260 / 114.277 ms | 4.76 ms | 6,787,975,324 bytes |
| One pixel | 36.325 / 34.242 µs | 1.47 µs | 5,785,852 bytes |

Mean total time in the color-read path fell from 114.27 ms to 35.28 µs
per launch. The measured interval includes cache maintenance and the
copy. It excludes the preceding texture synchronization and the rest
of the GL call. In all four runs the driver recorded 49 synchronization
requests and retired 10 batches during them. Texture synchronization
became the largest of the two reported paths.

The cache totals describe requested ranges across 3,118 operations,
including unrelated work. They are neither bus traffic nor bytes read
by the application. We used the last cumulative report from each
launch. All four completed 600 interval-zero swaps and one interval-one
swap, along with the pixel, timer, indirect and context lifetime checks.

## Repeating the comparisons

Use an isolated source tree and a fresh SDK prefix for each build.
[Build the profiled deferred configuration](performance.md), select the
same public EGL test object on each side and keep its source fixed.
[Verify and run the native folders](testing.md#native-tests) one at a
time. Reject missing cleanup, gate failures, inconsistent profile counts
and wrong outputs before looking at times.

| Comparison | What to keep fixed | Change under test |
| --- | --- | --- |
| [Startup](native-shader-cache.md) | Safe native file writer and the same directory probe | Enable compute caching, then separately defer display setup |
| [Indirect](indirect-draws.md), [ImGui](../examples/core33-imgui/README.md) and [showcase](../examples/core46-showcase/README.md) | Same indirect cycle instrumentation and example sources | Reuse descriptors and defer unnecessary queue polls |
| Short waits | Same descriptors and queue instrumentation | Replace the initial millisecond sleep with the bounded series |
| [Transfers](transfer-costs.md) | Same five operations and verification reads | Tiled color read, row filtering, then paired Z32 reads |
| Single texel | Same window regression and the same read commands | Limit cache maintenance to the sampled texel |

The source IDs are pre-merge snapshots of the working trees, including
instrumented controls. Some IDs only exist in the measurement checkout.
The build and test hashes identify the exact inputs, even if a later
squash merge gives the public commit a different ID. The log digests
identify the private captures. The replay checks the retained observations
and cannot reconstruct missing log content.
