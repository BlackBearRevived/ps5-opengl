# Testing

Use risk-based regression selection. Documentation and example changes do not
justify repeating the full CTS matrix; compiler, resource, ownership and
synchronization changes require broader affected-family coverage.

## Host checks

```sh
make test
make test-imgui
make test-staging
make test-regressions
make test-depth-targets
make test-compiler
```

`make test` needs no SDK or console. It runs unit/structural checks, strict
auditor self-tests and the published evidence verifier. Other targets need
the dependencies documented by their scripts and the [build guide](building.md).

`test-staging` runs production CPU helpers under ASan/UBSan and public GL
oracles on software Mesa. It covers layout, depth/stencil preservation, mip
generation, transfers, clears, array/sample addressing and deliberate-fault
rejection. Mocked queue/cache operations do not establish GPU execution or
cache coherence. Uniform per-sample data does not establish independent MSAA
sample isolation.

`test-regressions` runs the public GL, framebuffer, conditional rendering,
indirect drawing, [shadow texture](texture-shadow-lod.md), timer, startup
and transfer programs on a surfaceless llvmpipe pbuffer. The host uses OpenGL 4.5 with
`GL_ARB_indirect_parameters` and removes inherited version overrides.
A missing extension or a failed pixel or timer check fails the job.
The native regression program uses OpenGL 4.6 count commands and adds
window swaps. The [profile checks](performance.md#synchronous-control)
link the regression and framebuffer apps plus the three performance programs
for each runtime. The profiled deferred build also links the raw clock
diagnostic. Only a PS5 run exercises presentation.

After fetching the pinned Mesa source, run
`python3 tests/ps5/test_flush_completion.py` alone or through `make test`.
It compiles the Mesa flush, finish and client wait paths with the EGL and
Gallium functions from this checkout. A simulated queue holds an invisible
write until retirement. The test checks zero, finite and infinite waits,
an older fence with younger work ready, allocation failures and 100,000
mixed-interval swaps. Failed preparation and flips must leave the buffer
index unchanged and release all fence references. Separate processes inject
a failed native retirement during finish, a waiting swap, a client wait,
a sync wait and an allocation fallback. Each must terminate before releasing
the affected resources. These are host simulations of the driver response
to a timeout. They do not induce a real GPU stall.

`test-depth-targets` retains a strict attachment-layer query oracle. Unpatched
system Mesa can return layer zero for a 1D-array attachment selecting layer two;
that known discrepancy exits with failure, not a waived pass. The PS5 Mesa
patch and its production query-arm regression are checked separately.

Compiler checks exercise real NIR/ACO paths and invalid-input rejection.
They supplement, rather than replace, native shader/rendering checks.
See [CI execution](ci-releases.md#cpu-and-software-opengl-ci-checks) for the
software-renderer environment and required host packages.

### Performance controls

Use the [native test procedure](#native-tests) for each program. Keep the
SDK flags, workload, dimensions and capture settings the same across runs.
Host checks exercise the public GL results. The build jobs link the native
apps without running them on a console. CI does not impose latency thresholds.

| Native target | Measurements and checks |
| --- | --- |
| `egl_public_gl46_clock` | Brackets raw GPU ticks with CPU intervals on a profiled deferred SDK. Run [the clock checker](timer-queries.md#establish-the-clock-rate) before choosing a conversion rate. |
| `egl_public_gl46_timers` | Four pairs of 64 groups with and without elapsed queries. Checks a 100 ms clock interval, timestamp ordering, buffer guards, reuse and pixels. Run `python3 tools/check-timers.py APP_LOG` on the native capture. |
| `egl_public_gl46_startup` | Three cold and warm pairs in fresh contexts. Measures setup, linking, first completion and 32 steady frames. Checks compute output, pixels, linked geometry draws and native cache occupancy. |
| `egl_public_gl46_transfers` | Three warmups and 32 samples per operation. Checks full and inset color reads, depth reads, four-sample resolves and mipmaps against an asymmetric pattern. |

The startup program uses private temporary directories in title storage and
removes its own test files. A warm context can also benefit from process and
filesystem warmup. None of the three programs measure HDMI refresh.

## SDK consumers

```sh
bash tools/verify-installed-sdk.sh
python3 tools/check-sdk-consumers.py --help
python3 tools/test_sdl_sdk.py --help
```

The first command installs/rebuilds a fresh SDK. **Do not use it on a frozen
candidate.** Use the existing-prefix consumer checker instead, with a new output
directory. Verify GL exports and Make/pkg-config/CMake links; when distributing
SDL, also verify its manifest/provenance and relocated consumers.

Archive acceptance requires a fresh extraction, all file checksums, both
applicable prefix manifests and consumer links using the extracted libraries.
Host linkage does not execute the GPU.

## Native tests

```sh
bash tools/build-native-test-app.sh --list
PS5_OPENGL_PREFIX=/path/to/frozen/sdk \
  bash tools/build-native-test-app.sh egl_public_core33_texture_rectangle
```

Run the [window and framebuffer checks](framebuffer-checks.md) with
`egl_public_gl46_framebuffers` and the SDL2 example against the same SDK.
Use the [window matrix and timed soak](window-stability.md) for measured
interval behavior, high-refresh reopen, fence counts and allocation stability.

Freeze source, executable, runtime and title-metadata hashes before deployment.
Use the native folder app `PPSA99005`; never send the graphics executable to
an ELF loader. The optional Windows/WSL wrappers use the separate
[homebrew development protocol](https://github.com/blackbearreloaded/ps5-homebrew-dev-protocol),
which is not required to build the SDK.

Each cycle owns its exact lock token, establishes idle foreground, verifies
uploaded bytes, observes the intended title, closes it, checks declared services
and releases only its token. Use existing owner-started services. Do not change
settings or blindly retry faults. Preserve failed and incomplete receipts.

Batch compatible numerical checks in one launch, upload only changed verified
files and stop observation at completion. Use 30-second performance samples and
at most two-minute normal-session checks. Screenshots or physical interaction
are needed only when the assertion concerns visible display or input behavior.

The [lifecycle contract](lifecycle-reopen.md) requires runtime settling for
reopened HFR presenters. Check ordered reopen/output events as well as rendering,
memory ownership and final teardown.

## CTS selection and acceptance

For a fresh complete campaign and the additional submission prerequisites, use
the [CTS campaign workflow](cts-campaign.md). Its offline planner batches the
existing inventory without promoting historical results to new acceptance.

```sh
make cts-fetch
bash conformance/vk-gl-cts/prepare.sh
```

The [overlay guide](../conformance/vk-gl-cts/README.md) describes the pinned
upstream inventory and six disclosed adaptations. Full swizzle/LOD-bias
workloads are retained.

Use `prepare-cts-shard.py --suite smoke` or affected case lists during development.
The smoke suite has 51 cases across four target configurations, 204 executions.
A release may declare explicit exclusions before running, with reasons;
[SDK 0.2.0](release-g62.md#final-4k-qualification) declares two slow extreme-axis
executions deferred and therefore claims 202, not 204, passes.

Freeze selection and binary identities. Require every selected result, actual
target dimensions, safe teardown and health. Do not merge different binaries,
omit slow cases after the fact or count incomplete work as passing.
Known frozen results need not be rerun without an affected change.

Use `verify-cts-candidate.py --allow-incomplete` for a strict sample audit.
Its full-matrix `complete=false` remains false; sampled completion is a separate
claim, not inherited full coverage. Widen coverage for unexplained failures or
major compiler/resource/synchronization changes.

A full campaign still requires all 9,886 cases in each of four configurations,
no required-case failures, reviewed optional exclusions and clean renderer/
lifecycle checks. A timeout is incomplete, not an automatic kernel panic.

## OpenGL 4.6 conformance run

The [conformance test run](gl46-conformance-run.md) executes the sessions of
`cts-runner --type=gl46` in the CTS application built with `PS5_CTS_RUNNER=1`:

```sh
CTS_LOG_FLUSH=0 bash tools/cts-console-run.sh launch <run> sessions 1 11
python3 tools/cts-runner-results.py status build/cts-runs/<run> --mustpass <app-dist-dir>
python3 tools/cts-runner-results.py summary build/cts-runs/<run> \
    --output build/cts-runs/<run>/cts-run-summary.xml
python3 tools/cts-notsupported-report.py build/cts-runs/<run>
CTS_ENV="PS5_CTS_OFFSCREEN_WINDOW=1" CTS_LOG_FLUSH=0 \
    bash tools/cts-console-run.sh launch <run>-window sessions 3 6
python3 tools/export-cts-official-run.py build/cts-runs/<run> \
    validation/<date>-gl46-conformance --mustpass <app-dist-dir> --commit <sha> \
    --eboot <eboot.bin> --cts opengl-cts-4.6.8.1 --date <date> \
    --window-run build/cts-runs/<run>-window
python3 tools/verify-cts-official-run.py validation/<date>-gl46-conformance \
    --require-release --baseline validation/2026-10-01-gl46-conformance \
    --diff build/cts-runs/<run>/diff.json
```

First prepare and [verify the release source](../conformance/vk-gl-cts/README.md).
Use the managed hardware procedure for both launches. The example controller
assumes an exclusive lock held by the caller, the registered storage root, an
idle console and the exact installed build. Keep its run directories unique.
Check the available window before launch. Preserve any crash, timeout or
early termination and stop. Resumed logs help diagnosis but a release check
requires a continuous run. Keep the same executable for the supplementary run.
The pinned export also checks each launch's final session status against its
QPA totals and records the runner's elapsed seconds in `run.json`.

The runner writes the initial EGL configuration enumeration to
`configs.qpa` before the 11 sessions. Keep it with `configs.qpa.status`.
The exporter checks this pair separately. Only the planned test sessions
contribute to the case totals and the NotSupported report.

Schema 2 adds the effective command-line configuration, a compact result
reason and a rule ID to every official case. Rule `ns-N` references key `N`
in `notsupported.json`. Other rows use `status-` and the recorded status.
The verifier recomputes the rules and report from the exported rows and
checks all summary counts, including warnings and waivers. Check the final
reasons for publication before sharing. The schema 1 archive remains readable
without inventing the reasons it lacks. The baseline comparison reports each
changed, added or missing result by session and name. It also lists warnings
and waivers even when unchanged. Review every difference before acceptance.

In sessions mode the runner finishes the remaining groups after an error
and reports `runner_failed` if any executed session was incomplete,
ran zero cases, failed a case or lost the device. The native window
diagnostic also requires every executed case to pass. The controller
fetches the logs and records `failed` before returning a nonzero status.
It recognizes the older combination of a failed session and a successful
completion marker too. When resuming, the runner checks only the sessions
it executes in this launch. Verify the complete inventory separately.

The export refuses an incomplete session, a missing or unexpected case, any
failure, a recorded crash and a NotSupported result without a rule. A changed
driver needs a new complete run. The second launch is the supplementary run of
the cases that insist on a window surface.

### Independent native window check

Run the same four context-creation groups separately on a dynamic SDK at
its default 1080p60. Use the managed console procedure, a new run name and
the same frozen executable. The extra control file settings are

```ini
mode=sessions
first=3
last=6
only_caselists=0
env=PS5_CTS_NATIVE_WINDOW=1
```

Omit `PS5_CTS_OFFSCREEN_WINDOW`. The runner rejects mixed modes, other
session ranges and reused plans. It copies each session's arguments, selects
window-capable config 1 and requests a 1920×1080 window. Explicit offscreen
requests still get a pbuffer. The GL 4.0 uniform-preservation case requests
five window contexts. The adapter creates a single real window surface
for the base and binds the same surface when switching among the four
sharing contexts. Each has its own EGL context. The last user destroys
the surface. Check the per-context config, size and `GL_DOUBLEBUFFER`
observations and the four `reused=1` entries in session 4.

The release runner enables termination on device loss by default. This
makes the base context request loss notification. The four peers parse
the command line directly and leave the reset strategy unspecified.
The adapter inherits the parent strategy only for an unspecified request,
including for pbuffers. An explicit conflicting request still reaches
EGL and fails with `EGL_BAD_MATCH`. Check for `reset=lose` on all five contexts.

This checks context creation and the test operations. Use the
[window matrix](window-stability.md) for presentation and pacing.

Retrieve the plan, `stdout.txt`, four `native-*.qpa` logs and their status
files. Check all 22 cases against the unmodified release lists.

```sh
python3 tools/check-cts-native-window.py build/cts-runs/<native-run> \
    --mustpass <app-dist-dir>
```

Config 1 advertises `EGL_NON_CONFORMANT_CONFIG`. Preserve this diagnostic
report separately from the official export and the offscreen supplementary
run. Keep all original primary exclusions in their original sessions.

The [27 December 2026 PS5 results](../validation/2026-12-27-native-window.json)
record both failures and the retest on firmware 6.02. Both early runs
passed 21 cases. Session 4 failed first at window creation, then at peer
context creation. Both runners reported successful completion. The retest
with surface reuse and reset inheritance passed all 22 cases, including
uniform preservation. Check each session and its case results even if
the process exit status is zero.

## Reporting and public evidence

Report exact identities, selection, ordered results, rendering/ownership,
lifecycle and health. Use explicit classifications: pass, partial-pass, failed,
inconclusive, transport-failure or no-run.

Keep raw captures and dated development milestones locally. Public reports
summarize supported behavior, results, identity and limits; do not turn them
into running work diaries.

The [published full-campaign export](validation.md) is immutable evidence for
one candidate. Its exporter reruns the raw audit and includes allowlisted
results/provenance, not raw device logs or private paths:

```sh
python3 tools/export-published-validation.py candidate.json \
  --results results/release --destination validation/NEW-CAMPAIGN \
  --renderer imgui=results/final-imgui/PPSA99005-TIMESTAMP \
  --renderer nanovg=results/final-nanovg/PPSA99005-TIMESTAMP \
  --renderer sokol=results/final-sokol/PPSA99005-TIMESTAMP
python3 tools/verify-published-validation.py validation/NEW-CAMPAIGN
```

Never overwrite an earlier export. Eventful accepted cycles require explicit
review in `eventful_receipts`; an empty mapping asserts none were observed.
Incomplete coverage, damaged rendering oracles and existing destinations are
rejected. Published evidence integrity is not independent hardware reproduction.

## Desktop Compatibility regression

Run `make test-staging` for a separate llvmpipe Compatibility control.
Its version override exercises the API path on the host. Only the native
run checks the PS5 driver. With a verified SDK selected in
`PS5_OPENGL_PREFIX`, build the same source with
`bash tools/build-native-test-app.sh egl_public_gl46_legacy`.
Freeze and run the title using the managed procedure above. Require the
Compatibility profile bit, opaque red (client arrays), blue (display
list), green (ambient lighting), blue (cyan texture modulated by magenta
primary color) and yellow (GLSL 1.20 varying), followed by
`[legacy] result=PASS` and successful teardown. Preserve the first failing
stage separately from Core results.

## Display and context lifecycle qualification

These independent cases need an attended session with the owner. Run each
from a fresh, idle baseline with exclusive console access. Record the SDK
and title hashes, actual mode, firmware, elapsed time, GL/EGL errors,
allocation and mapping counts, and console error records before and after.
Use a numbered two-color frame sequence and compare the first restored
frame against a known reference. Keep the five-second high-refresh reopen
guard. Stop on a lost console connection or an unresolved GPU submission.

| Case | Procedure | Required evidence |
| --- | --- | --- |
| Display hotplug | At 1080p60, have the operator disconnect and reconnect the display cable once during presentation. Repeat separately at requested 120 Hz. | Record loss and reacquisition, negotiated refresh including fallback, and resumed frame numbers. Verify one scanout owner and the reference pixels after recovery. |
| Suspend and resume | With a shared texture and a pending fence, use the platform's supported application suspend and resume path once. Record callback order and stop submitting while suspended. | Verify the fence and texture after resume or record explicit context loss. Check resumed input, presentation and clean teardown. A cold restart alone cannot pass. |
| Device loss | Use a controlled test backend to return device loss with both window and upload contexts live. Run separately for each advertised reset strategy. Never induce a hardware fault. | Record reset status per context, EGL errors, and outstanding resource ownership. No reuse before confirmed retirement. Require safe termination or the documented fail-stop path. Check a clean subsequent launch separately. |

Report unavailable triggers as untested. Passing ordinary reopen, controller
reconnect or context deletion tests does not qualify these cases.
