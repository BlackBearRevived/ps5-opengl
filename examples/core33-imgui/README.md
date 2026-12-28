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
multidraw, GPU clears and batched presentation. The optional grid draws
256 or 512 animated meters through the unmodified Dear ImGui OpenGL
renderer. Each meter has its own clip rectangle. Both grids cover the
same 1664×160 pixels and leave the original image probes visible.

```sh
export PS5_IMGUI_BENCHMARK_CASE=1
export PS5_IMGUI_BENCHMARK_GRID=512  # or 256
bash tools/test-imgui-host.sh --benchmark
PS5_OPENGL_PREFIX=/path/to/sdk \
  bash tools/build-native-test-app.sh egl_public_core33_imgui_benchmark
```

Run the verified folder under the [native test protocol](../../docs/testing.md).
Allow 30 seconds for the measured interval plus startup and cleanup.
The benchmark completes offscreen work at 1920×1080, paced at 60 frames/s.
The TV shows a single preview outside measurement.

| Meters | Layout | ImGui commands per frame | Required PS5 draws including GPU clear |
| ---: | ---: | ---: | ---: |
| 256 | 32×8 | 258 | 259 |
| 512 | 32×16 | 514 | 515 |

The smaller scene crosses one 256-draw batch boundary and finishes
before the next descriptor refill check. The larger one crosses two
boundaries, leaving enough work for the driver to reuse descriptors
from the first batch during the second.

```sh
python3 tools/summarize-imgui-benchmark.py APP_LOG --case 1 \
  --grid "$PS5_IMGUI_BENCHMARK_GRID" --queue-summary
```

After warmup and again after measurement, the program reads the grid in
one call and compares all 266,240 pixels with the expected fill widths,
colors and clip margins. The three original image probes also run.
The host test moves one clip edge by one pixel and requires the first
affected pixel to fail. Unset both variables to restore the original
benchmark matrix.
