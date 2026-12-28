# Empty commands in indirect draws

The PS5 rendered the right pixels in all 16 groups on both builds. Before
the fix the driver also reported 26,544 rejected draws, exactly the number
of commands with zero instances. It reported zero rejections after the fix.
The [measurements](../validation/2026-12-26-indirect.json) include the batch
counters, timings and build identities for both launches on 26 December 2026.

## What changed

After decoding, a single draw with zero vertices or instances can return
success immediately. The driver keeps its position in the original command
stream. Later shaders still see the original `gl_DrawID`. The fast path
does not inspect placeholder counts on unresolved indirect draws or skip
a group of draws because its first record is empty.

## Coverage

The [native and software GL test](../tests/ps5/egl_public_gl46_indirect.c)
uses both a CPU upload and a compute shader to produce indexed and array
commands. Each buffer starts at offset 8 with stride 32 and ends immediately
after the last command. Two indexed commands occupy 52 bytes, ending at
byte 60 exclusive. Padding and guard words must stay intact.

- The draw count comes from offset 4 of a parameter buffer. Each group
  exercises zero, half the list and one beyond the maximum before timing
  full lists. Every eight commands include one zero-vertex draw and one
  zero-instance draw. The two-command control contains neither.
- A compute producer issues a command and buffer update barrier. The test
  compares all commands and parameters with a CPU reference and checks all
  8,192 pixels. Draw ID, base instance, vertex ID and indexed base vertex
  determine the expected output.
- A second consumer uses indirect compute dispatch at offset 8 in the
  parameter buffer. The test checks each invocation and both guard words.

## Measured effect

For each list length, the table shows the median of the four groups' p50
times. CPU wall time starts before command production and ends after
`glFinish`. Clearing and verification are outside the timer.

| Commands | Samples per group | Before | After | Change |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 100 | 55.93 µs | 56.69 µs | +1.4% |
| 64 | 100 | 2.167 ms | 0.811 ms | −62.6% |
| 1,024 | 8 | 35.31 ms | 13.87 ms | −60.7% |
| 8,192 | 3 | 300.75 ms | 104.26 ms | −65.3% |

The larger lists benefited mainly during submission. Rejection logging
also disappeared. The 64-command median of group p99 times fell from
3.524 ms to 0.926 ms. At two commands it rose from 0.215 ms to 1.328 ms.
Individual groups on both builds had outliers near 1.4 ms. With only 100
samples per group a few frames can move that percentile substantially.
The two largest sizes are stress checks with too few samples for a tail
latency conclusion.

The fixed build spent longer inside the final `glFinish` and retained
768 descriptors at shutdown, up from 19. Descriptor misses rose from 19
to 45,800. These measurements include driver work and logging on one
console. They cannot isolate GPU execution time or predict application
frame rates.

## Reproduction

Run `make test-regressions` for the software rendering check. For a PS5
measurement, select a dynamic SDK with GPU presentation, draw profiling,
multi-draw and deferred batching enabled. Build the native folder with

```sh
PS5_OPENGL_PREFIX="$DYNAMIC_PREFIX" \
  bash tools/build-native-test-app.sh egl_public_gl46_indirect
```

Use the [managed hardware procedure](testing.md) to run the frozen build
once and collect its complete application log. Run
`python3 tools/check-indirect.py LOG` to check the group order, spans,
sample counts, timings, exit status and batch totals. The checker requires
160,076 eligible draws with zero rejections for this workload. It rejects
the historical baseline even though the pixel comparisons passed.

## Separating map, decode and submission cost

In a profiled native build, `[ps5-indirect-summary]` records the CPU cycles
inside Gallium's indirect helper. The map total includes any synchronization
needed to read the count or parameter buffer. Draw time covers the recursive
draw callbacks, including empty records and any maps inside the draw.
The remaining cycles cover decoding, loop and callback overhead, unmaps and
count validation. These three parts sum to the total. Raw CPU cycles cannot
be compared directly to the nanosecond frame samples.

When the descriptor cache runs dry, the deferred draw path polls the
oldest batch at most once per eight draws, only for the owning context.
A nonblocking poll checks the newest submitted marker first. A pending
marker ends the probe immediately. Every submitted marker must match
before any resource can be recycled. Blocking waits and per-draw GPU
diagnostics keep their original order.

The shutdown `[ps5-queue-summary]` includes all deferred batches, including
offscreen and warmup work. Entries count draws, dispatches and other ordered
packets before combining. Submissions count actual GPU command lists after
combining. Blocking counts retirements requested with a wait and `wait_ns`
measures the CPU time polling their markers, including already-ready checks.
It overlaps the CPU measurements above.

The optional `[ps5-queue-pauses]` line records how many blocking retirements
outlasted the initial spin (`past_spin`), the total number of full millisecond
sleep requests (`full_sleeps`) and the longest blocking retirement
(`peak_wait_ns`). One retirement can issue multiple sleep requests. A
blocking check polls for up to 200 µs, requests up to eight 50 µs sleeps
with a marker recheck after each, then uses one-millisecond sleeps.
The short sleeps leave the full timeout budget intact. Nonblocking checks
never enter either sleep path. Actual wake times depend on scheduling.

Use `python3 tools/check-indirect.py --require-profile LOG` for the new
capture format. The 892 lists include 16 zero-count controls. The checker
requires 1,768 maps, 213,164 records, 160,076 eligible draws and matching
submitted and retired batch counts. Historical captures without those
additional counters can still be checked without the flag.

The draw-heavy control uses the ImGui benchmark built with
`PS5_IMGUI_BENCHMARK_CASE=1` for a 1920×1080 offscreen workload paced at
60 FPS. Audit each 30-second capture with
`python3 tools/summarize-imgui-benchmark.py APP_LOG --case 1 --queue-summary`.
This mode requires the release profile's queue, eligibility and descriptor
totals. The default mode still checks individual diagnostic batch records.
Both check the preview lifecycle, warmup and final pixels, completed driver
draws, frame and render timings, and cleanup. Preview frames are excluded
from offscreen throughput.
