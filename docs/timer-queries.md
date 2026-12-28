# Timer queries

Native GPU timestamps require a verified clock frequency. Until one is
qualified, the default build uses the host clock. Set
`PS5_GPU_TIMER_FREQUENCY_HZ` to a measured integer frequency when building a
deferred native SDK to enable this path. The build rejects zero and values
above the unsigned 32-bit range. A wrong frequency invalidates all clock
measurements. The synthetic rate used by the host tests is not a PS5 value.

In a deferred native title with this option, `glQueryCounter(..., GL_TIMESTAMP)` and each
endpoint of a `GL_TIME_ELAPSED` query put a clock sample in submission order.
The GPU writes the sample and then a separate completion marker. A sample
stays on its command page until the batch retires. The driver then copies
the value to the query before recycling the page. Deleting or reissuing a
query discards pending destinations without changing the command stream.

Use several query objects and collect older results as they become ready.
`GL_QUERY_RESULT_AVAILABLE` polls the queue. A blocking result waits through
the requested sequence, leaving younger work in flight. A query-buffer
`GL_QUERY_RESULT_NO_WAIT` leaves its destination unchanged if the result is
pending. A full submission queue can still apply backpressure. Reading the
current clock directly with `glGetInteger64v(GL_TIMESTAMP, ...)` is synchronous.

Elapsed time includes idle gaps between the ordered samples. Keep in mind
that CPU submission and GPU execution can overlap. The synchronous control
and host builds use a monotonic CPU clock. They cannot measure GPU time.
Gallium flags backwards movement as disjoint and accepts a counter wrap
when the unsigned interval is shorter than half the counter range. There
is no separate hardware reset notification.

## Establish the clock rate

Run this diagnostic against a **deferred SDK with `PS5_DRAW_PROFILE=1`**.
Leave `PS5_GPU_TIMER_FREQUENCY_HZ` unset for the first measurement. Build
the [native test](testing.md#native-tests) from the same revision.

```sh
PS5_OPENGL_PREFIX="$DYNAMIC_PREFIX" \
  bash tools/build-native-test-app.sh egl_public_gl46_clock
```

The clock test samples the raw end-of-pipe packet under the submission
lock, independently of the GL timer setting. It checks a green pbuffer
pixel after nine 100 ms pauses and a two-second pause. CPU reads surround
both endpoints. The inner interval excludes both submissions. The outer
interval includes them. The clock test leaves normal GL time units intact.

Run `python3 tools/check-gpu-clock.py APP_LOG`. The checker widens each
delta by one tick or one nanosecond for quantization, then intersects
integer frequency bounds across all ten samples. An empty intersection,
a configured GPU rate outside it or a failed native exit invalidates the
capture. A broad interval cannot establish an exact rate. Repeat under
comparable conditions and confirm the nominal frequency before enabling
GPU timers. The result applies only to the tested hardware and firmware.

The profile's `[ps5-timer-source]` line identifies the clock used by
**GL queries**. With `gpu=0` the GL path still uses host nanoseconds, even
while the separate diagnostic reads raw GPU ticks. After changing the
build setting, rerun the clock test and the normal timer comparison below.

## Reproduce the comparison

Build `egl_public_gl46_timers` following the [native test instructions](testing.md#native-tests).
Use the same runtime flags for the reference and candidate. The gate uses
a 512 × 512 pbuffer, so it needs no display timing or visual assessment.

1. Check clock units against a 100 ms quiet interval bracketed by CPU
   samples, then verify ordered timestamps, an elapsed draw, query-buffer
   guard words, query reuse and deletion.
2. Run four pairs of timed and untimed workloads, alternating the order.
   Each workload submits 64 groups of eight full-screen triangles with a
   flush per group. The timed workload probes availability once per group.
3. Collect the app log and run `python3 tools/check-timers.py APP_LOG`.
   The report requires every pair, the clock check, a passing pixel check
   and a successful gate exit. Add `--require-profile` for the GPU build.
   This rejects missing records and the CPU fallback.

Issue percentiles cover submission up to and including the flush. The
total also includes availability probes and final completion. Reading the
results and checking the center pixel happen after that interval.
`gpu_sum_ns` is the sum of the elapsed-query values, which in the host-clock
control includes synchronization. The pending count records the results that
were unavailable at the time of each poll.
