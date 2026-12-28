# Dear ImGui integration

Runs unmodified [Dear ImGui](https://github.com/ocornut/imgui/tree/v1.91.9b)
v1.91.9b (commit `f5befd2d29e66809cd1110a152e375a7f1981f06`, MIT) with its
upstream OpenGL3 backend. The code shows:

- EGL window and context setup.
- The backend's supported custom-loader option, with no backend patch. The SDK
  exports every public GL function, so no private GPU header is needed.
- Font upload, draw-list rendering and presentation.

ImGui's backend targets a 3.3 Core context and `#version 330 core` shaders; the
SDK's OpenGL 4.6 driver runs them unchanged.

| File | Purpose |
| --- | --- |
| `main.cpp` | Renderer check: six frames at 320x240 and 640x480 compared with a pixel oracle, then exit |
| `tv_demo.h` | Fullscreen interactive demo: text, shapes, widgets and D-pad/Cross/Circle navigation |
| `lifecycle.cpp` | Three complete EGL sessions in one process |
| `benchmark.h`, `benchmark_grid.h`, `benchmark_timing.h` | Window and offscreen timing modes |

```sh
make source-fetch
make sdk
make imgui-demo                     # interactive TV demo as PPSA99005
bash tools/test-imgui-host.sh       # renderer check on host software Mesa
```

Acceptance criteria, native run procedures and benchmarks are in
[example validation](../../docs/example-validation.md#dear-imgui).

## Draw-heavy ImGui benchmark

Use case 1 with a dynamic, profiled SDK that enables deferred drawing,
multidraw, GPU clears and batched presentation. This optional scene draws
a grid of 32×8 animated meters through the original Dear ImGui OpenGL
renderer. Individual clip rectangles keep the draws separate.

```sh
PS5_IMGUI_BENCHMARK_CASE=1 PS5_IMGUI_BENCHMARK_GRID=1 \
  bash tools/test-imgui-host.sh --benchmark
PS5_IMGUI_BENCHMARK_CASE=1 PS5_IMGUI_BENCHMARK_GRID=1 \
  PS5_OPENGL_PREFIX=/path/to/sdk \
  bash tools/build-native-test-app.sh egl_public_core33_imgui_benchmark
```

Run the verified folder under the [native test protocol](../../docs/testing.md).
Allow 30 seconds for the measured interval plus startup and cleanup. The
benchmark completes offscreen work at 1920×1080, paced at 60 frames/s.
The TV shows a single preview outside measurement. The renderer submits
258 ImGui commands per frame. The PS5 gate also counts one GPU color
clear and requires all 259 draws to retire each measured frame.

```sh
python3 tools/summarize-imgui-benchmark.py APP_LOG --case 1 --grid --queue-summary
```

After warmup and again after measurement, the program reads the 1664×160
grid in one call and checks all 266,240 pixels against the expected fill
widths, colors and clip margins. The three original image probes run as
well. The host test also moves a single clip edge by one pixel and requires
the first affected pixel to fail. Omit the grid option to keep the original
scene.
