# Window buffers and attachment completeness

Build `egl_public_gl46_framebuffers` with the [native test procedure](testing.md#native-tests).
Run the [SDL2 example](../integration/SDL2/README.md) against the same SDK.
The EGL test logs both buffer queries, GL selections, RGBA reads and attachment
status. The SDL consumer compares the requested attribute with SDL and GL and
checks the first and last frame of its 180-frame run.

## Window contract

On 26 December 2026 the PS5 probe at `208be55` ran against the SDK built from
the source tree of `080bdf0` (app SHA-256
`9625980b6e978e7897aa6609136d838339f384fd22113b6c548642e79d8b525a`).
The default window and the 16×16 pbuffer both reported EGL back buffers,
`GL_DOUBLEBUFFER = 0` and `GL_FRONT` for both read and draw. Red and green
reads succeeded without errors. The window failed the double-buffer check.

The window must expose two attachments. The back target is the next image to
present. A successful swap makes it the front target and invalidates Mesa's
cached attachments. The test reads the front again after writing a different
color to the new back. It covers intervals one and zero and never relies on
the contents of a discarded back buffer. A pbuffer has one color target.
Mesa can route a window-capable context's default `GL_BACK` draw selection
to that target. Its EGL query still reports `EGL_BACK_BUFFER`.

These checks concern pixel storage and GL state. They cannot verify physical
scanout timing or the appearance of motion.

## Consecutive frames

The compute-cubes demo exposed a gap in the original two-color probe.
Reading pixels and changing the read buffer between draws can cause Mesa
to validate attachments. Most applications keep the same draw and read
selections for many frames.

The window changes its drawable stamp when a swap succeeds. Mesa checks
that stamp while updating framebuffer state. With the state already
clean, it could keep drawing into the previous back attachment while
VideoOut alternated between two images. EGL now marks framebuffer state
dirty after it rotates the targets. A failed present leaves both the
selection and the stamp intact. Pbuffers have no rotation.

The regression clears four frames in a row with no intervening read,
bind or draw-buffer change. Only then does it sample the front image.
The window probe uses low-intensity values. The pbuffer control retains
full-range red and green.

The [27 December PS5 comparison](../validation/2026-12-27-window-swaps.json)
uses the same test source for both runs on firmware 6.02.

| Swap interval | Expected front RGBA | SDK `0cdaa74` | SDK `292f86f` |
| --- | --- | --- | --- |
| 1 | 0, 15, 0, 255 | 0, 0, 0, 0 | 0, 15, 0, 255 |
| 0 | 0, 11, 0, 255 | Stopped after first failure | 0, 11, 0, 255 |

The blank image produced no GL or EGL error. The repaired run also
passed the independent front and back reads and the attachment tests.

## The four archived warnings

The [4.6.8.1 case](https://github.com/KhronosGroup/VK-GL-CTS/blob/067e8832315e79817ede1c4863804e440f5d1c80/external/openglcts/modules/gl/gl4cDirectStateAccessFramebuffersAndRenderbuffersTests.cpp#L3175-L3226)
combines three optional checks into a single compatibility warning. The
[archived run](gl46-conformance-run.md) has one such result in each of
sessions 8–11 and omits the individual checks. The PS5 probe above and a
software Mesa control agreed on every named and bound status below.

| Attachments | Measured properties | Both status calls |
| --- | --- | --- |
| R8 renderbuffers requested at 1 and 2 samples | Both allocated 4 | Complete |
| R8 textures requested at 2 and 4 plus an R8 renderbuffer | All allocated 4, texture fixed locations false and true | Incomplete multisample |
| One slice of a 3D R8 texture and a 2D R8 texture | Neither attachment layered | Complete |
| Ordinary RGBA8 texture and D32F renderbuffer | Single-sample color, 4-sample depth | Incomplete multisample |
| Same pair after depth storage replacement | Single, then 4 samples again | Complete, then incomplete multisample |
| Whole 2D array and 2D image | Only the array layered | Incomplete layer targets |
| One layer of that array and 2D image | Neither attachment layered | Complete |

[OpenGL 4.6 Core §§9.2 and 9.4.2](https://registry.khronos.org/OpenGL/specs/gl/glspec46.core.pdf)
allow nonzero renderbuffer sample requests to round up. The allocated counts
govern completeness. Attaching one 3D slice also differs from attaching the
whole layered image. The first and third rows explain how the optional
checks can warn even though the measured attachments are complete.
The [December 29 logs](../validation/2026-12-29-gl46-conformance/hardware.json)
show the same two messages in sessions 8–11. The named status query
returned `GL_FRAMEBUFFER_COMPLETE` once where the test expected incomplete
multisampling and once where it expected incomplete layer targets.
The CTS uses the same message for both multisample checks. The separate
probe above distinguishes their attachment setups. All four warnings remain
in the totals.

## Pbuffers under allocation pressure

[EGL 1.4 §§3.5.3 and 3.5.6](https://registry.khronos.org/EGL/specs/eglspec.1.4.pdf#page=37)
let callers request the largest available pbuffer and query its actual size.
This port accepts non-texture pbuffers. It clamps each dimension to the
advertised limit only when `EGL_LARGEST_PBUFFER` is true. An exact request
that cannot fit still returns `EGL_NO_SURFACE` and `EGL_BAD_ALLOC`.

On a failed allocation the old retry reduced both dimensions by one eighth.
For single-sample RGBA8 and Z32, the driver allocates 128×128 tiles and rounds
each plane to 2 MiB. The separate S8 plane uses 256×256 tiles. Many smaller
sizes need exactly the same allocations. The new retry considers the largest
rectangle in each tile cell, excluding allocation sizes already known to fail.
It can retain the original width while reducing the height, or vice versa.
The search assumes a stable allocation budget during the call. Concurrent
changes in available memory can still affect the result.

Host simulation using a total limit one 64 KiB block below the request gave
these results. The limits apply to the three allocations together.

| Requested | Limit in blocks | Previous size | New size |
| --- | ---: | --- | --- |
| 512×512 | 67 | 229×229 | 512×256 |
| 1024×128 | 67 | 686×85 | 768×128 |
| 1920×1080 | 359 | 1680×945 | 1920×1024 |
| 2560×1440 | 571 | 2240×1260 | 2560×1408 |
| 3840×2160 | 1158 | 3360×1890 | 3840×2048 |

Run `python3 tests/ps5/test_egl_surface_attributes.py` to check the selected
area against an independent enumeration across total and per-plane limits.
For the native check, set `PS5_OPENGL_PREFIX` to a dynamic SDK installation
and run `bash tools/build-native-test-app.sh egl_public_gl46_pbuffers`.
Only this diagnostic app injects allocation denials. It exercises 11 cases,
checks sizes and EGL errors, destroys successful surfaces, and compares
live direct memory and mappings with the pre-call counts and bytes. A negative
denial count indicates inconsistent accounting or a real allocator error.
Expect `[ps5-pbuffer] result=PASS passed=11`.
