# OpenGL 4.6 showcase

[Showcase 1.0.5](https://github.com/BlackBearRevived/ps5-opengl/releases/tag/v1.0.5)
uses the PS5 OpenGL 1.0.5 SDK from the same build. It requests OpenGL 4.6
Core and compiles GLSL 4.60 shaders. The PS5 title is **PS5 OpenGL Showcase**
(`PPSA99005`, content version `01.000.005`).

Choose the PKG for a homebrew package installer or extract
`ps5-opengl-showcase-1.0.5-PPSA99005.zip` and upload the `PPSA99005` folder
to `/data/homebrew/`. Verify your download with the matching `.sha256` file.

A GPU-driven scene that exercises the modern OpenGL 4.6 feature set at
**3840x2160 and 120 FPS** on a display that takes 4K at 120 Hz (119.9 FPS
measured on PS5 with SDK 1.0.0), using only public OpenGL/EGL interfaces:

- **Compute particles:** 262,144 particles in a shader storage buffer, advected by
  a flow field in a compute shader and respawned along a glowing torus knot, drawn
  as vertex-pulled camera-facing quads with additive HDR blending.
- **GPU-driven instancing:** a compute pass animates 8,192 gems and chrome cubes,
  culls them against the view frustum and appends survivors to two indirect
  commands with atomics; one `glMultiDrawElementsIndirectCount` draws both, and
  the vertex shader picks each material with `gl_DrawID` and `gl_BaseInstance`.
- **Lighting:** GGX physically based shading with three orbiting coloured lights,
  an iridescent knot with light pulses, faceted gems from screen-space derivatives
  and a procedural aurora sky with stars.
- **Texturing:** a mipmapped floor grid sampled with 16x anisotropic filtering
  (`GL_TEXTURE_MAX_ANISOTROPY`, core in 4.6).
- **Post-processing:** an RGBA16F HDR target, a bloom chain of fullscreen passes
  (prefilter, 6 downsample and tent upsample levels), ACES tone mapping, vignette
  and film grain.
- **HUD:** resolution, live frame rate and feature list drawn in the composite
  shader from a 5x7 bitmap-font texture.
- **Display modes:** asks for 4K at 120 Hz with `eglSetDisplayModePS5` and
  `eglSetDisplayRefreshPS5` when the SDK provides them (0.5.0 and later), and
  shows the accepted refresh rate in the HUD. A display without 120 Hz runs at 60.

Everything is created with direct state access (`glCreate*`, `glNamed*`).

## Reaching 4K120

- **Declare high frame rate.** The title's `param.json` carries the `attribute3`
  bits `0x80040`; without them the console refuses 120 Hz output and the driver
  stays at 60 Hz. The example packaging sets them for runtime display-mode SDKs.
- **Compute is cheap to issue.** A dispatch is queued behind earlier draws in the
  driver's batch without a CPU wait, so it costs about 25-35 us of CPU. SDKs up to
  0.5.0 ran each dispatch synchronously (about 1.1 ms), which is why bloom uses
  fullscreen passes. Build with `SHOWCASE_CFLAGS=-DSHOWCASE_COMPUTE_BLOOM=1` for
  the 11-dispatch compute bloom: 0.37 ms of CPU per frame at 120 FPS, against
  12.6 ms and 48 FPS with the synchronous path.

The log prints the CPU time per stage every two seconds, for example
`cpu-ms compute=0.03 scene=5.11 bloom=0.35 composite=2.36 present=0.48`.

## Build

From the repository root, `make demo` builds the SDK if needed and packages
the showcase as a folder ZIP and an installable PKG. Both packages and
their `.sha256` files are in `build/demo/`. The build fetches the
[PS5 Native App Boilerplate](https://github.com/BlackBearRevived/ps5-native-app-boilerplate)
at the revision pinned in [`dependencies.json`](../../dependencies.json).

To use the extracted 1.0.5 SDK, run the following from the matching source
checkout. The build verifies the installed manifest, then compiles and
links against that SDK without rebuilding Mesa or the shader compiler.
`DEMO_VERSION` sets the package filenames and checks the title version.

```sh
make demo PS5_OPENGL_PREFIX=/path/to/ps5-opengl-sdk-1.0.5/sdk DEMO_VERSION=1.0.5
```

Deploy `build/native-app/PPSA99005/dist/PPSA99005` and launch it as a registered
title. It runs until closed and logs `[ps5-gl46-showcase] ... fps=...` about every two
seconds. Compile-time options: `SHOWCASE_WIDTH`/`SHOWCASE_HEIGHT` (display mode),
`SHOWCASE_PARTICLES`, `SHOWCASE_SECONDS` (0 runs until closed),
`SHOWCASE_COMPUTE_BLOOM` and `SHOWCASE_CAPTURE_FRAME` (writes that frame to
`SHOWCASE_CAPTURE_PATH`, `/app0/showcase.ppm` by default, to check the picture
without looking at the display), passed through `SHOWCASE_CFLAGS`.

On a connection that carries 120 Hz only at 1080p the console scales the 4K
picture down and the frame rate drops to about 95 FPS.

## Host preview

The same source renders off-screen with desktop Mesa, which is how the scene was
tuned:

```sh
cc -std=c11 -O2 -DSHOWCASE_HOST_PREVIEW=120 -DSHOWCASE_WIDTH=1920 -DSHOWCASE_HEIGHT=1080 \
   examples/core46-showcase/main.c -o showcase -lEGL -lGL -lm
EGL_PLATFORM=surfaceless MESA_GL_VERSION_OVERRIDE=4.6 ./showcase   # writes showcase.ppm
```

## Timed hardware comparison

The finite benchmark uses the same renderer with two indirect commands,
262,144 particles, 8,192 input instances and compute bloom. It requests a
1920×1080 window at 60 Hz and checks the accepted dimensions and refresh.
Build against a dynamic SDK with draw profiling and deferred batching enabled.

```sh
PS5_OPENGL_PREFIX=/path/to/sdk bash tools/build-native-test-app.sh egl_public_gl46_showcase_benchmark
```

Use the native test title protocol to launch the verified folder. Allow
time for setup, 30 seconds of animation and cleanup. The benchmark uses the
standard test title metadata. It leaves the normal showcase package unchanged.
Run `python3 tools/check-showcase.py APP_LOG` on the resulting application log.

The first frame uses a fixed clock and step. Read back both indexed
indirect commands and their count. Check every command field and bound the
number of active instances. Compare checksums of all active instance data
(sorted separately per command to ignore atomic append order), the full
particle buffer, and the central 256×256 RGBA pixels before additive blending.
Reject nonfinite records, invalid scales and uniform image samples. The
first frame draws from a separate buffer containing the ordered records.
It uses the GPU-generated commands and count without edits. Starting with
the second frame, all draws use the original GPU buffers. None of the
reads or sorting enter the timed interval.

The same region is sampled again after particle blending, bloom and the
composite pass. Compare this checksum and RGB totals separately. With
the original atomic order, this sample varied on repeated launches of the
same PS5 binary. Ordering the first frame gives a reproducible reference. These
checksums only describe their sampled data. Equal channel sums alone do
not establish pixel equality.

After 20 seconds of warmup, the program samples ten seconds of CPU time
between frame starts. This includes swap, HUD and diagnostic work. The
nearest-rank percentiles and count of intervals over 1.5 refresh periods
(25 ms at 60 Hz) describe application pacing. Display scanout times require
separate instrumentation. Stage windows cover the entire animation and
are averages of CPU time within each window.

## Releasing

`sce_sys/param.json` holds the demo app's name and its content version. The
content version is what a console reports for an installed app and what the
[homebrew catalog](https://homebrew.page) reads to tell that a release is
newer, so each release raises it: release `X.Y.Z` carries `0X.00Y.00Z`.
`make demo` refuses a release version whose content version does not match.
