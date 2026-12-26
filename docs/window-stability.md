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
The moving square is read from BACK before the swap and FRONT after the swap
in the separate checks. First-frame time includes startup, compilation, one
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

The checker expects one complete app log per run. The measurements cover the
app allocator and wrapped direct allocations and mappings. They exclude
other processes, system memory and unwrapped library allocations. Compare
the warm, minute, end and closed snapshots within the same configuration.
Account separately for process-lifetime pools and release at title exit.
Keep hardware receipts separate from CTS results.
