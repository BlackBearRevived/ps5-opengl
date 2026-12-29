# PS5 OpenGL 4.6 CTS run, December 29, 2026

One PS5 on firmware 6.02 ran all 11 sessions of `cts-runner --type=gl46`
in one launch. **98,662 passed, 24,133 reported `NotSupported`, four
returned compatibility warnings and zero failed.** The 122,799 results
cover 63,657 distinct case names. The project has not submitted this
run to Khronos for certification.

## Comparison with SDK 1.0.0

The [case comparison](comparison.json) uses the same sessions, names and
command lines as the [October archive](../2026-10-01-gl46-conformance/README.md).
Exactly 72 results moved from `NotSupported` to `Pass`. They include 60
[shadow texture LOD](../../docs/texture-shadow-lod.md) results and 12
related negative lookup tests. Every other status matched. No test was
added, skipped, duplicated, waived, resumed or lost to a timeout or crash.

The four warnings are from
`KHR-GL46.direct_state_access.framebuffers_check_status`, once in each of
sessions 8–11. The [hardware record](hardware.json) preserves both status
observations for each warning. See the [attachment checks](../../docs/framebuffer-checks.md#the-four-archived-warnings)
for the sample-count and layer details.

## Frozen build and run conditions

- The [SDK artifact](https://github.com/BlackBearRevived/ps5-opengl/actions/runs/52402155035)
  and CTS application used [`77fd34a`](https://github.com/BlackBearRevived/ps5-opengl/commit/77fd34a659510724280c382125f5c34a9167e6a1).
  The runtime used Clang 21.1.8, Mesa 26.2.8 and deferred draw batching.
  The runner used Clang 18.1.8 and the verified `opengl-cts-4.6.8.1`
  release at `067e8832315e79817ede1c4863804e440f5d1c80`.
- The managed launch began at 05:37:52 UTC and the controller observed
  completion after 84 minutes and 42 seconds. The runner recorded zero
  device losses. The console error history did not change. The configuration
  probe passed 15 checks outside the 11-session total.
- The SDK defaults to 1920×1080 at 60 Hz. The official runs use EGL config 2
  and offscreen targets. These results do not measure HDMI refresh, frame
  pacing or long-term display stability.

The multisample color blit test
`KHR-GL46.framebuffer_blit.multisampled_to_singlesampled_blit_color_config_test`
ran on all four targets. The table uses the individual QPA test durations.

| Session | Render target | Blit result | Seconds |
| ---: | --- | --- | ---: |
| 8 | 64×64 | Pass | 1.45 |
| 9 | 113×47 | Pass | 1.71 |
| 10 | 64×16384 | Pass | 131.68 |
| 11 | 16384×64 | Pass | 98.49 |

## Official results

| # | Session log | Cases | Pass | NotSupported | Warnings |
|---:|---|---:|---:|---:|---:|
| 1 | `config-gl45-es3-main-cfg-1-run-0-width-256-height-256-egl.qpa` | 1,325 | 1,325 | 0 | 0 |
| 2 | `config-gl45-es31-main-cfg-1-run-1-width-256-height-256-egl.qpa` | 31,248 | 30,866 | 382 | 0 |
| 3 | `config-gl30-khr-main-cfg-1-run-0-width-64-height-64-seed-1-egl.qpa` | 1 | 0 | 1 | 0 |
| 4 | `config-gl40-khr-main-cfg-1-run-1-width-64-height-64-seed-1-egl.qpa` | 1 | 1 | 0 | 0 |
| 5 | `config-gl43-khr-main-cfg-1-run-2-width-64-height-64-seed-1-egl.qpa` | 12 | 0 | 12 | 0 |
| 6 | `config-gl45-khr-main-cfg-1-run-3-width-64-height-64-seed-1-egl.qpa` | 8 | 2 | 6 | 0 |
| 7 | `config-gl46-khr-single-cfg-1-run-3-width-64-height-64-seed-1-egl.qpa` | 11,348 | 5,056 | 6,292 | 0 |
| 8 | `config-gl46-main-cfg-2-run-0-width-64-height-64-seed-1-egl.qpa` | 19,714 | 15,353 | 4,360 | 1 |
| 9 | `config-gl46-main-cfg-2-run-1-width-113-height-47-seed-2-egl.qpa` | 19,714 | 15,353 | 4,360 | 1 |
| 10 | `config-gl46-main-cfg-2-run-2-width-64-height--1-seed-3-egl.qpa` | 19,714 | 15,353 | 4,360 | 1 |
| 11 | `config-gl46-main-cfg-2-run-3-width--1-height-64-seed-3-egl.qpa` | 19,714 | 15,353 | 4,360 | 1 |

Every NotSupported result is justified by a rule in [notsupported.md](notsupported.md).

| Class | Results |
|---|---:|
| minimum-limit | 35 |
| not-applicable | 871 |
| optional-extension | 22,676 |
| sample-count | 532 |
| surface-type | 19 |

## Context creation

Nineteen cases in sessions 3–6 require a window. Those results remain
`NotSupported` in the official run. Two separate launches used the same
executable and the same 22 context cases. Both passed all 22, including
the GL 4.0 shared-context uniform preservation check. Neither launch
contributes to the official totals.

| Mode | Surface | Results |
| --- | --- | --- |
| `PS5_CTS_OFFSCREEN_WINDOW=1` | Offscreen surface exposed as a window | [22 passes](window-surface-cases.csv) |
| `PS5_CTS_NATIVE_WINDOW=1` | Double-buffered 1920×1080 native window on EGL config 1 | [22 passes](native-window.json) |

## Verify the results

[run.json](run.json) records the official command lines, runner status,
timings and QPA hashes. [hardware.json](hardware.json) adds the SDK and
app hashes, toolchains, flags, controls and launch records. The flag lists
omit local include, sysroot and output paths. [SHA256SUMS](SHA256SUMS)
covers the exported files. The hardware record also hashes that manifest,
the comparison and the native window report.

The [compressed CSV](cases.csv.gz) contains the session, case, status,
configuration, public reason and classification rule for each result.
[The runner summary](cts-run-summary.xml) and [unsupported classifications](notsupported.json)
can be checked without the private console logs. From the repository root, run

```sh
python3 tools/verify-cts-official-run.py validation/2026-12-29-gl46-conformance \
    --require-release --baseline validation/2026-10-01-gl46-conformance
python3 tools/test_published_gl46.py
```

The [testing guide](../../docs/testing.md#opengl-46-conformance-run)
describes how to reproduce the checks on hardware.
