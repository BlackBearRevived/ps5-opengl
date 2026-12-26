# Conditional rendering on PS5

On 26 December 2026, median CPU setup time for a pending `GL_QUERY_NO_WAIT`
condition fell from 21.01 to 8.42 µs on one console. Both comparisons
gave the same rounded values with the launch order reversed. The total time through
`glFinish` changed much less.

## Behavior

The driver resolves a predicate once when a conditional scope begins.
A waiting mode retires work through the last contributing query sequence.
A non-waiting mode checks availability and permits unconditional rendering
when the result is unavailable. This applies to the inverted modes too.
A clear uses the same decision as a draw. See
[ARB_conditional_render_inverted](https://registry.khronos.org/OpenGL/extensions/ARB/ARB_conditional_render_inverted.txt).

The [public EGL test](../tests/ps5/egl_public_gl46_condition.c) checks all eight
modes, a pre-read or newly ended query, visible and hidden geometry, and a
draw or a clear. All 64 combinations passed in each of four launches. A newly
ended query can already be available. In the eight cases in which unconditional
rendering was permissible and could change the pixel, both baseline launches
suppressed all eight operations and both candidates rendered all eight.
The test separately checks the query result. The host harness forces both
readiness states and checks the sequence being retired.

## Measurements

Each build ran twice. The order was baseline, candidate, candidate, baseline.
Each launch uses three rounds and reverses the middle round. Each timed group
uses ten warmups followed by 100 frames in a 64×64 pbuffer. An occlusion query
covers eight color-masked draws. The final visible draw must produce green.
The control omits the condition. Each timed group checks its final pixel
and query value.

The table shows baseline → candidate in microseconds, taking the median
of six per-round statistics. Setup covers the call to
`glBeginConditionalRender` or a pair of clock reads for the control.
The frame spans clear through completion, including query draws, setup,
the final draw and `glFinish`. These are CPU wall times.

| Mode | Setup p50 | Setup p95 | Frame p50 | Frame p95 | Frame p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Control | 0.88 → 0.88 | 0.96 → 0.88 | 271.03 → 272.87 | 289.95 → 291.59 | 312.84 → 311.52 |
| Wait | 21.05 → 21.01 | 23.33 → 23.53 | 306.15 → 311.28 | 330.24 → 329.52 | 362.48 → 426.63 |
| No wait | 21.01 → 8.42 | 23.53 → 10.50 | 307.23 → 306.59 | 331.01 → 327.44 | 379.52 → 358.19 |
| Inverted wait | 21.09 → 21.01 | 23.89 → 23.17 | 312.48 → 307.87 | 335.62 → 329.48 | 465.24 → 362.52 |
| Inverted no wait | 20.97 → 8.42 | 23.13 → 9.78 | 309.32 → 307.19 | 331.29 → 324.59 | 374.15 → 362.68 |

The waiting-mode upper tails varied in both directions. In particular,
ordinary wait p99 increased by 64.15 µs. The small per-round sample makes
p99 sensitive to individual outliers. These data support a non-waiting
setup improvement only.

## Reproduction

The [timing records](../validation/2026-12-26-conditional.json) include
the per-round measurements, local source revisions, and SHA-256 digests
for the common test source, SDK manifests, executables and logs.
Both pairs used deferred draws, multi-draw and GPU presentation batching
with draw profiling and the dynamic 2160p120 SDK. The second pair includes
the optional fence-counter source with the counters disabled. Each comparison
keeps the same test source and settings within the pair.

Run `make test-regressions` for the software checks. Build
`egl_public_gl46_condition` with the [native test builder](../tools/build-native-test-app.sh)
against each installed SDK. Collect the complete application logs on the
same console. The comparison rejects missing rounds, repeated captures,
inconsistent statistics and failed returns.

```sh
python3 tools/compare-conditional-rendering.py \
    --baseline before-1.log before-2.log \
    --candidate after-1.log after-2.log
```
