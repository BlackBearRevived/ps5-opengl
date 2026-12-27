# Explicit shadow texture levels

The OpenGL 4.6 build exposes
[GL_EXT_texture_shadow_lod](https://registry.khronos.org/OpenGL/extensions/EXT/EXT_texture_shadow_lod.txt).
The PS5 driver enables Mesa's existing overloads when the GLSL 4.60
candidate is enabled. The texture and compiler paths are unchanged.

## Reproduce the check

Run `make test-regressions` for the software Mesa control. For PS5,
set `PS5_OPENGL_PREFIX` to a dynamic SDK installation and run
`bash tools/build-native-test-app.sh egl_public_gl46_shadow`. Follow the
[native procedure](testing.md#native-tests) and require
`[ps5-shadow] result=PASS` and successful gate completion.

The [test program](../tests/ps5/egl_public_gl46_shadow.c) requires the
extension in GLSL 4.50. It uploads three depth mip levels with values
0.1, 0.5 and 0.9. Alternate array layers use the opposite depths. With
nearest filtering and a less-than comparison, the four components test
a 2D array shadow lookup, a cube shadow lookup, a cube array shadow
lookup and a 2D array shadow lookup with an X offset. One changed texel
at level zero distinguishes using the offset from ignoring it.

| Level | Explicit levels, all six stages | Fragment bias, separate test |
| --- | --- | --- |
| 0 | 0, 0, 0, 1 | 0, 0, 0, 1 |
| 1 | 1, 0, 1, 0 | 1, 0, 1, 0 |
| 2 | 1, 1, 1, 1 | 1, 1, 1, 0 |

Graphics stages return normalized RGBA8 values through a pixel read.
The compute stage writes three vectors to a shader storage buffer,
followed by a memory barrier and host readback. The fragment bias test
uses a different array layer in its last channel. The compiler must also
reject three invalid overloads and a call with the extension disabled.

## PS5 results on 27 December 2026

On firmware 6.02 the six stages produced the expected 18 results. The
fragment bias test matched all three levels. Four invalid shaders failed
compilation as required. The [capture and digests](../validation/2026-12-27-texture-shadow-lod.json)
identify the app, SDK, test tree and each focused case list and log.

The focused OpenGL CTS 4.6.8.1 run used one binary and four configurations
from sessions 8–11. All four ran the 15 shadow LOD cases, 120 negative
lookup tests, two conditional cases and two framebuffer cases. Session 8
also ran 90 indirect draw and dispatch cases.

| Result | [October baseline](../validation/2026-10-01-gl46-conformance/README.md), same 646 rows | Candidate |
| --- | ---: | ---: |
| Pass | 462 | 534 |
| NotSupported | 180 | 108 |
| CompatibilityWarning | 4 | 4 |
| Fail | 0 | 0 |

All 60 shadow LOD results and 12 additional negative lookup results moved
from unsupported to pass. The remaining 108 require sparse texture support.
The four [framebuffer warnings](framebuffer-checks.md) are unchanged.
This selection does not establish a full CTS result.
