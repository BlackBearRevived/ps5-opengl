# OpenGL 4.6 profiles on PS5

## Measured baseline

One PS5 ran the [public EGL contracts app](../tests/ps5/egl_public_gl46_contracts.c)
on 26 December 2026. The [full inventory](../validation/2026-12-26-gl-profiles.json)
contains the version strings, sorted extension names, all 46 limit values per
profile, the two extension differences and the build hashes. The app at
`b8ff1da` used the installed dynamic SDK from `6f16cc5`. Its runtime sources
match [#13](https://github.com/BlackBearRevived/ps5-opengl/pull/13). The later
fixture receipt change only affected the compiler test.

| Observation | Core | Compatibility |
| --- | ---: | ---: |
| OpenGL / GLSL | 4.6 / 4.60 | 4.6 / 4.60 |
| Profile mask | 1 | 2 |
| Distinct extension strings | 197 | 276 |
| Shared names | 196 | 196 |
| Profile-specific names | 1 | 80 |
| Max texture / 3D texture size | 16,384 / 2,048 | 16,384 / 2,048 |
| Max samples / color attachments | 4 / 8 | 4 / 8 |
| Max SSBO / UBO size | 128 MiB / 64 KiB | 128 MiB / 64 KiB |
| Max compute group size | 1,024 × 1,024 × 64 | 1,024 × 1,024 × 64 |
| Max invocations per group | 1,024 | 1,024 |

All 46 values matched. The per-axis limits apply together with the total
invocation limit. Only Core listed `GL_AMD_gpu_shader_int64`. Compatibility
added 80 names, including `GL_ARB_compatibility` and legacy texture
environment extensions. The report describes the strings returned by
`glGetStringi`. An extension name alone gives no evidence about the behavior
of every operation or shader stage. The [Core link check](../tests/ps5/verify_gl46_link_surface.py)
covers the 657 entry points separately.

## Behavior checked

- The config selector returned the two pbuffer configs in ID order 2, 1.
  The largest-pbuffer request clamped to 1,920 × 8. Invalid filters and
  profile masks produced the expected EGL errors.
- A 3.1 request ignored the combined profile bits. A 4.6 Compatibility
  context drew through client arrays and a display list with immediate-mode
  geometry. Pixel reads distinguished the two paths.
- Core sharing rejected both directions of the no-error and reset-strategy
  mismatches. After deleting the creating context, its peer used the shared
  texture and program to draw the expected pixel.
- With separate read and draw surfaces, a second thread saw the current
  context as busy. It destroyed the public handles and reinitialized the
  display. The owning thread retained its draw and read bindings, read the
  correct pixels and could release, recreate and bind again.
- Both lifetime passes completed. The second selected `PS5_GLTHREAD=1`
  **before** display initialization. The runtime confirmed activation on
  both contexts. The exporter rejects a request without activation.

These are pbuffer tests. See [native window stability](window-stability.md)
for display selection and presentation, and [framebuffer checks](framebuffer-checks.md)
for attachment and front/back behavior.

## Reproduce

Build the [SDK](building.md) and save the build revision and manifest.
With a clean checkout, build the native app from that SDK.

```sh
export PS5_OPENGL_PREFIX="$PWD/build/sdk/ps5-opengl-gl46"
bash tools/build-native-test-app.sh egl_public_gl46_contracts
```

Follow the [managed hardware procedure](testing.md#native-tests) and save
one complete app log, including the gate return. Use the executable from
the frozen folder. The exporter prints only the profile data and receipts.

```sh
python3 tools/export-gl-profiles.py "$APP_LOG" \
    --eboot "$FROZEN_APP/eboot.bin" --sdk "$PS5_OPENGL_PREFIX" \
    --sdk-revision "$SDK_COMMIT" --app-revision "$(git rev-parse HEAD)" \
    > profiles.json
```
