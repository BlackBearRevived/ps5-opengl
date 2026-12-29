# OpenGL 4.6 profiles on PS5

## Results on 29 December 2026

The [Core and Compatibility inventory](../validation/2026-12-29-gl-profiles.json)
records **198 Core extensions and 277 Compatibility extensions**. Both profiles
gained [GL_EXT_texture_shadow_lod](texture-shadow-lod.md) since the
[26 December inventory](../validation/2026-12-26-gl-profiles.json). Neither
lost any extension names. All 46 queried limits matched across profiles and
remained unchanged from the earlier run.

One PS5 on firmware 6.02 ran the [public EGL contracts app](../tests/ps5/egl_public_gl46_contracts.c)
with the [dynamic SDK from CI](https://github.com/BlackBearRevived/ps5-opengl/actions/runs/52474214144).
Both came from [`e9abce2`](https://github.com/BlackBearRevived/ps5-opengl/commit/e9abce2fc41bf9f7d8008be7560a872d47204f65).
The inventory includes the executable and SDK manifest hashes, version
strings, sorted `glGetStringi` results, all limit values and the checks
from the same launch.

| Observation | Core | Compatibility |
| --- | ---: | ---: |
| OpenGL / GLSL | 4.6 / 4.60 | 4.6 / 4.60 |
| Renderer / Mesa | PS5 AGC / 26.2.8 | PS5 AGC / 26.2.8 |
| Profile mask | 1 | 2 |
| Distinct extension strings | 198 | 277 |
| Shared names | 197 | 197 |
| Profile-specific names | 1 | 80 |
| Max texture / 3D texture size | 16,384 / 2,048 | 16,384 / 2,048 |
| Max samples / color attachments | 4 / 8 | 4 / 8 |
| Max SSBO / UBO size | 128 MiB / 64 KiB | 128 MiB / 64 KiB |
| Max compute group size | 1,024 × 1,024 × 64 | 1,024 × 1,024 × 64 |
| Max invocations per group | 1,024 | 1,024 |

The per-axis workgroup limits apply together with the total invocation limit.
Only Core listed `GL_AMD_gpu_shader_int64`. The 80 Compatibility-only names
include `GL_ARB_compatibility` and legacy texture environment extensions.

The SDK manifest matches the [29 December CTS build](../validation/2026-12-29-gl46-conformance/hardware.json).
All 198 Core names matched the extension lists from sessions 8–11 of that
[Core run](../validation/2026-12-29-gl46-conformance/README.md). Compatibility
coverage here comes from the checks below. An extension string alone cannot
establish support for every operation or shader stage. The [Core link check](../tests/ps5/verify_gl46_link_surface.py)
covers the 657 entry points separately.

## Behavior checked

- The config selector returned the two pbuffer configs in ID order 2, 1.
  The largest-pbuffer request clamped to 1,920 × 8. Invalid filters and
  profile masks produced the expected EGL errors.
- A 3.1 request ignored the combined profile bits. A 4.6 Compatibility
  context drew through client arrays and a display list with immediate-mode
  geometry. Client arrays produced a red pixel and the display list produced
  a blue one.
- Core sharing rejected both directions of the no-error and reset-strategy
  mismatches. After deleting the creating context, its peer used the shared
  texture and program to draw the expected RGBA pixel (12, 145, 209, 255).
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

To verify the published comparison offline, run
`python3 tools/test_published_gl46.py PublishedGL46Test.test_native_profiles`.

For a new measurement, set `PS5_OPENGL_PREFIX` to the extracted dynamic
[SDK](building.md) prefix or use the local build path below. Record the
SDK's full source revision as `SDK_COMMIT`. Build the native app from a
clean checkout.

```sh
export PS5_OPENGL_PREFIX="${PS5_OPENGL_PREFIX:-$PWD/build/sdk/ps5-opengl-gl46}"
APP_COMMIT=$(git rev-parse HEAD)
(cd "$PS5_OPENGL_PREFIX" && sha256sum --check --strict manifest.sha256) &&
    bash tools/build-native-test-app.sh egl_public_gl46_contracts
```

Follow the [managed hardware procedure](testing.md#native-tests) and save
one complete app log, including the gate return. Use the executable from
the frozen folder and the revision that built it. The exporter prints only
the profile data and receipts.

```sh
python3 tools/export-gl-profiles.py "$APP_LOG" \
    --eboot "$FROZEN_APP/eboot.bin" --sdk "$PS5_OPENGL_PREFIX" \
    --sdk-revision "$SDK_COMMIT" --app-revision "$APP_COMMIT" \
    > profiles.json
```
