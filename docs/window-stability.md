# Native window stability

Use the [managed test procedure](testing.md#native-tests) with a closed
PPSA99005 folder on the registered storage device. Each run needs its own
verified SDK, executable, metadata, log, lock and console health receipt.
Keep the control build and the production release archive separate from the
instrumented SDK.

## Instrumented build

Start from a successful dynamic build, including the PS5 Mesa and PSBC
archives and the native template described in [building.md](building.md).
The diagnostic adds two atomic counters at native fence allocation and final
release. The app also wraps heap and direct GPU memory operations. The public
SDK has no test counter dependency.

```sh
export PS5_SCANOUT_HEIGHT=2160 PS5_SCANOUT_FPS=120 PS5_DYNAMIC_SCANOUT=1
export PS5_DEFERRED_DRAW_BATCH=1 PS5_GPU_PRESENT_BATCH=1 PS5_MULTIDRAW_BATCH=1
export PS5_OPENGL_PREFIX="$PWD/build/stability-sdk"
PS5_FENCE_PROFILE=1 PS5_NATIVE_RUNTIME_DIR="$PWD/build/stability-runtime" \
  bash toolchain/install-ps5-opengl-gl46.sh "$PS5_OPENGL_PREFIX"
bash tools/build-native-test-app.sh egl_public_gl46_endurance
```

Freeze the native folder before building another variant. Leave the optional
disk shader cache unset. The normal test uses one launch with six complete
EGL lifetimes. It requests 1080p, 1440p and 2160p at 60 and 120 Hz, records
the selected mode and allows the documented 60 Hz fallback. A successful
high-refresh close must be followed by a [guarded acquisition](lifecycle-reopen.md)
before the next mode. Both clamped interval requests and an explicit GL sync
are exercised before the two timed samples.

Each interval has 30 warm-up frames, a pixel check and 90 measured frames.
The test draws one oversized triangle into a moving 128×128 viewport
without enabling an application scissor. Expect a dim blue square bouncing
on a black background. A visible triangle indicates a clipping failure.
The diagnostic checks the entire square and the visible one-pixel border
on BACK before the swap and FRONT after it. Reads stay outside timed frames.
The older center-only check could pass even when a triangle was visible.

First-frame time includes startup, compilation, one
pixel check and any reopen delay. CPU intervals include submission and
presentation backpressure. The histogram reports upper bucket edges in
100 µs increments and saturates at 100 ms. The maximum remains uncapped.
A late frame here took over 1.5 selected display periods on the host clock.
Physical HDMI timings and scanout misses require an external capture.

## Extended interval-zero run

Obtain a separate, uninterrupted hardware window for a multi-hour test.
The ordinary two-minute session limit still applies to the short matrix.
Use the same instrumented SDK and a separately frozen app.

```sh
PS5_SOAK_SECONDS=7200 bash tools/build-native-test-app.sh egl_public_gl46_endurance
```

Run only in the approved window. The long variant requests 1080p120 and
keeps interval zero throughout the timed segment. It checks pixels and
progress every minute outside the frame timings. Save the app log while
the sandbox is mounted. Check for progress at least once every two minutes.
Stop on missing progress, a fault, title change, an unexpected service error
or an exceeded run budget. Close only the title owned by this cycle. Preserve
incomplete evidence and investigate before another attempt. Do not change
console settings, bypass a settling delay or restart after a fault.

```sh
python3 tools/check-window-stability.py matrix.log > matrix.json
python3 tools/check-window-stability.py soak.log --seconds 7200 > soak.json
```

The checker expects one complete app log per run. It rejects drift in
live blocks, bytes and direct mapping counts within a timed interval. It also
requires zero GPU allocations after each close and the same remaining heap
counts across restarts. The measurements cover the
app allocator and wrapped direct allocations and mappings. They exclude
other processes, system memory and unwrapped library allocations. Compare
the warm, minute, end and closed snapshots within the same configuration.
Account separately for process-lifetime pools and release at title exit.
Keep hardware receipts separate from CTS results.

## PS5 matrix on 26 December 2026

The [machine-readable measurements](../validation/2026-12-26-window-matrix.json)
cover one 43-second managed observation after launch. The controller verified
the frozen folder, saved the app log before close, confirmed the closed title,
found unchanged error records and checked the declared services. Both 120 Hz
requests followed by another mode incurred the five-second guard. All six
selected modes matched the requests. All pixel, EGL, GL and sync checks passed.

| Requested and selected | Interval | p50 (ms) | p95 (ms) | p99 (ms) | Maximum (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1920x1080 at 60 Hz | 0 | 16.7 | 16.8 | 16.8 | 16.788 |
| 1920x1080 at 60 Hz | 1 | 16.8 | 18.0 | 18.1 | 18.060 |
| 1920x1080 at 120 Hz | 0 | 7.9 | 9.0 | 9.0 | 8.989 |
| 1920x1080 at 120 Hz | 1 | 8.0 | 9.1 | 9.2 | 9.172 |
| 2560x1440 at 60 Hz | 0 | 16.7 | 16.8 | 16.8 | 16.784 |
| 2560x1440 at 60 Hz | 1 | 16.8 | 17.0 | 18.1 | 18.050 |
| 2560x1440 at 120 Hz | 0 | 7.9 | 9.0 | 9.0 | 8.981 |
| 2560x1440 at 120 Hz | 1 | 8.0 | 9.1 | 9.1 | 9.033 |
| 3840x2160 at 60 Hz | 0 | 16.7 | 16.8 | 16.8 | 16.796 |
| 3840x2160 at 60 Hz | 1 | 16.8 | 18.0 | 18.1 | 18.088 |
| 3840x2160 at 120 Hz | 0 | 7.9 | 9.0 | 9.0 | 8.984 |
| 3840x2160 at 120 Hz | 1 | 8.0 | 9.2 | 9.2 | 9.183 |

Across 1,080 timed frames the CPU late-frame count was zero. The measured
rate is a short-window submission rate. Queuing and clock granularity can
put that value above the selected refresh. All 780 allocated fences were
freed. The app heap held 20,636 blocks and 10,057,901 live bytes from
warm-up to the end of each interval. Nine live GPU mappings covered
348,979,200 bytes at 1080p, 356,581,376 bytes at 1440p and 378,273,792
bytes at 2160p. Each close returned all direct allocation and mapping
counts and bytes to zero. After every EGL shutdown the same 31 heap blocks
remained live (15,913 bytes). This is a repeatable per-process remainder.
These snapshots cannot identify its owners or measure process RSS.

Reproduction identifiers include source tree
`8553ffb13b967c974f327c3668ce67ce947e2992` at candidate `0dac564`,
template `7d3b975`, clang 18, payload SDK v0.42, SDK manifest SHA-256
`ca456160e8c120525a761ce18b983d1a782d766703babb72bad70260b678ef84`
and executable SHA-256
`4a3663159df0967e2ebe89c45f20e006a4b23298a8a558b9116c4f005c49223c`.
The machine-readable report excludes private paths and device logs.
