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
Keep those warnings visible in the CTS totals. The checks give no reason
to change Mesa's completeness rules or patch the suite.
