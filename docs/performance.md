# Performance

Performance results are tied to particular SDK binaries and workloads.
A supported OpenGL operation is not necessarily GPU-native, and an application's
completed-frame rate is not automatically the HDMI refresh rate.

The [conditional rendering measurements](conditional-rendering.md) cover
predicate setup, frame time through completion and readiness checks.
The [indirect draw comparison](indirect-draws.md) measures command production,
submission and completion for CPU and compute producers.
The [timer query comparison](timer-queries.md#measured-on-one-ps5) covers
GPU clock calibration, deferred query availability and submission costs.

## SDK 0.2.0 benchmarks

Measured on one firmware-6.02 console with a direct Hisense 55U78N HDMI4
connection. Each workload ran for 30 measured seconds using the
[qualified 4K SDK](release-g62.md#frozen-identities).

| Workload at 3840×2160 | Completed FPS | Scope |
| --- | ---: | --- |
| ImGui window | 119.883 | Native 2160p119.88 HDMI; normal output restored on exit |
| ImGui offscreen, case 11 | 119.897 | Completed offscreen work; frame p95 9.137 ms |
| 128 cubes, ordinary draws | 58.09 | Low-poly, depth-tested draw-overhead workload |
| 128 cubes, instanced draws | 117.41 | Same scene using instancing |

The cube scene contains 1,536 triangles and two procedural 2×2 textures. It is
not a large-texture bandwidth test, a full game or a hardware ceiling.
Instancing and ordinary-draw batching are different mechanisms; batching does
not automatically convert application draws into instanced geometry.

The separate two-minute normal session measured 113.6 FPS in its first
30-second window and 119.83–119.87 FPS afterward. Tracked memory acceptance
passed, but startup-inclusive cadence is a **partial pass**. Short benchmark
averages must not be presented as perfect frame pacing or multi-hour stability.

The 1440p SDK in this release is host-checked only. Earlier profiles have their
own release-specific measurements; those are not substituted for new binaries.

## Current-source lifecycle regression

The [runtime reopen safeguard](lifecycle-reopen.md) was checked separately:
3,597 measured 4K window frames in 30.004338 seconds, **119.882665 FPS**.
Native HDMI negotiation matched 2160p119.88 and returned to 59.94 Hz on exit.
No reopen delay occurred in this first-open, steady-rendering workload.

This does not rerun or transfer the 0.2.0 offscreen, cube or CTS qualification
to the new source. The five-second guard applies only when reacquiring a
previously closed high-refresh presenter in the same process.

## Accelerated paths and fallbacks

The runtime batches eligible ordinary/multi-draw work and presentation while
retaining resource references and explicit completion boundaries. Eligible
color/depth transfers, resolves, clears, native color formats and mip/layer
operations use GPU paths. Eligibility depends on format, sample count, layout,
state and resource ownership; other paths retain CPU staging or conversion.

The 0.2.0 focused suite checks 22 blit/resolve cases, 46 clears, six format
cases and eight mip/layer cases, including state and neighboring-image
preservation. These counts describe qualification, not acceleration of every
possible combination. Shader compilation, API validation, some conversions and
synchronous completion waits still contribute CPU time.

Keep a live EGL window/context during normal gameplay when possible. Unnecessary
readbacks, explicit completion calls and full context recreation can dominate
otherwise small rendering workloads. Profile before changing synchronization;
removing a wait without preserving ownership is not a valid optimization.

## Synchronous control

After installing the [prerequisites](building.md#prerequisites), build
both profiles with the same display settings and pinned native template.

```sh
make source-fetch
export PS5_NATIVE_APP_TEMPLATE="$(bash tools/fetch-native-boilerplate.sh)"
export PS5_PAYLOAD_SDK="$PS5_NATIVE_APP_TEMPLATE/.deps/native/ps5-payload-sdk"
export PS5_DYNAMIC_SCANOUT=1 PS5_SCANOUT_HEIGHT=2160 PS5_SCANOUT_FPS=120
make sdk-gl46
make test-runtime-profiles
```

The second target checks the normal runtime against the installed SDK.
It builds a separate control with `PS5_DEFERRED_DRAW_BATCH=0`,
`PS5_MULTIDRAW_BATCH=0` and `PS5_GPU_PRESENT_BATCH=0`. It verifies the
flags, manifests and five common links per profile, and compares app hashes.
The profiled deferred build also links a
[raw GPU clock diagnostic](timer-queries.md#establish-the-clock-rate) and
a [timed compute showcase](../examples/core46-showcase/README.md#timed-hardware-comparison).
The control SDK, runtime flag records and hashes are under
`build/regression-profiles/`. CI packages the normal showcase before
building these test apps.

To repeat the [native checks](testing.md#native-tests), set
`PS5_OPENGL_PREFIX` to either `build/sdk/ps5-opengl-gl46` or
`build/regression-profiles/synchronous-sdk` and build
`egl_public_gl46_regressions` and `egl_public_gl46_framebuffers` in turn.
Freeze each verified folder before building the next one. The first gate
checks timestamp ordering, a nonzero elapsed result and the pixels from the
draw between queries. The [timer gate](timer-queries.md) compares the optional
native GPU clock and deferred results with the host-clock control. The
default build still measures host time including synchronization.

## Display resolution and refresh

Render dimensions, completed-frame throughput and negotiated HDMI mode are
separate measurements. A 4K framebuffer or an FPS overlay does not prove 4K HDMI.

The reference setup qualified native 1440p120 and 4K120 when the console output
selection and display input supported the requested profile. The same 4K app
negotiated 1080p120 on one connection and 4K120 after moving to the TV's capable
HDMI input, without an application rebuild. Check the entire signal path,
including capture cards, receivers and cables.

Use `tools/summarize-display.py` to inspect captured console HDMI negotiation,
and independently check the display's input-signal information when needed.
Console logs are not per-frame panel measurements. No generic 90-Hz or arbitrary
resolution/refresh guarantee follows from the qualified 120-Hz profiles.

## Reproducing a comparison

Use the [ImGui benchmark](example-validation.md#matched-windowed-benchmark) or
[cubes profile](example-validation.md#opt-in-matched-profile).
Record the source, SDK manifest/runtime hashes, scene, dimensions, warm-up,
duration, logging settings and completion mode.

Compare one changed variable at a time. Keep numerical rendering checks outside
the timed interval and require completion, clean teardown and service health.
Report frame-time percentiles and misses alongside average FPS. API wall time
can include driver waits; it is not isolated GPU execution time.

A 30-second profile is suitable for a focused comparison; the standard sustained
check is bounded at two minutes. Neither is a claim about every application.
See [testing](testing.md) and [limitations](limitations.md).

## Submission and CPU preparation improvements

See [native submission and preparation](native-submission-performance.md) for
the implementation, validation coverage and remaining qualification limits.

See [Transfer and staging costs](transfer-costs.md) for per-path timing, byte counts and the offscreen comparison.

See [PS5 startup and frame time](native-workload-results.md) for the
paired measurements, including the ImGui grid and the compute showcase.
[Compiler update validation](compiler-upgrade.md) compares shader output
and the affected conformance tests. [Timer queries](timer-queries.md)
covers clock calibration and the cost of enabling elapsed queries.
