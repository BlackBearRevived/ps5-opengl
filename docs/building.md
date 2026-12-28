# Building

Build on x86-64 Linux or WSL. A [prebuilt SDK](release-g62.md)
is available separately. [GitHub Actions](ci-releases.md) can also build fresh
SDK archives; those binaries are host-checked, not console-validated. Neither
package includes ready-to-launch applications.

## Prerequisites

- Git, Make, GCC/G++, binutils, CMake, Bison and Flex.
- Clang/LLD 18 for the native app adapter, plus the Clang/LLD selected by the
  public SDK wrappers (21.1.8 in the recorded Mesa/PSBC builds).
- Python 3.12+, Meson, Ninja, Mako, PyYAML and packaging.
- `glslangValidator` and SPIR-V Tools for shader-compiler checks.
- Host EGL/OpenGL development headers/libraries for optional renderer tests.
- The public PS5 Payload SDK supplied by the pinned native app boilerplate.

The recorded toolchain used Clang 18.1.8 for native-title conversion/link glue,
Clang 21.1.8 through the public SDK for Mesa, and Meson 1.10.1. Verify the SDK
wrapper's `--version` as well as `clang-18 --version`; they are distinct build
paths. Upstream commits and archive hashes are pinned in
[dependencies.json](../dependencies.json).

## Native app boilerplate

Place the repositories alongside each other:

```sh
git clone https://github.com/BlackBearRevived/ps5-native-app-boilerplate.git ../ps5-native-app-boilerplate
git -C ../ps5-native-app-boilerplate checkout 7d3b97577f7d2e05c150e01300f3d399f5a647c7
bash ../ps5-native-app-boilerplate/tools/setup-native-dependencies.sh
```

Its setup verifies the SDK v0.42 archive and prepares build-time dependencies.
For another layout, set `PS5_NATIVE_APP_TEMPLATE` to its absolute path; Make
derives `PS5_PAYLOAD_SDK` from its `.deps/native/ps5-payload-sdk` directory.
Keep that same SDK for library and folder-app builds. The SDK installer can also
accept an explicit `PS5_PAYLOAD_SDK` for library-only workflows. Do not copy
vendor SDKs or firmware modules here.

## Fetch and build

```sh
make source-fetch
make sdk-gl46
make imgui-demo
```

Source fetch checks immutable commits and the Mesa archive hash. Unexpected
revisions or tracked edits are rejected, not reset. PSBC changes are supplied as
one patch over public commit `28697f00`; the resulting Git tree must match
`psbc_patch.patched_tree` in `dependencies.json`. The frozen campaign in
[Validation](validation.md) identifies its tested sources; later runtime changes
have focused checks, not inherited full-matrix acceptance. No private research
commit is a build prerequisite.

When upgrading from the previous Mesa and PSBC pins, build in a clean
worktree to keep existing source and build directories intact. See the
[compiler comparison](compiler-upgrade.md) for the paired validation steps.

The Mesa patch is checked before application. `make sdk` and its explicit alias
`make sdk-gl46` build host and PS5
compiler libraries, Mesa, the native backend and the installed SDK. ImGui,
NanoVG and Sokol consume that package without rebuilding the graphics stack.
Rebuild the SDK after runtime changes before testing those consumers.
Native builds enable bounded ordinary/multi-draw batching by default; see
[Performance](performance.md) for its scope and the explicit synchronous opt-out.
For an isolated candidate, pass its prefix to `tools/verify-installed-sdk.sh`
(which installs and verifies it), then set `PS5_OPENGL_PREFIX` to that same
absolute path when invoking `tools/build-native-test-app.sh`. This leaves the
default SDK unchanged.
`make cubes` instead links the current source runtime for performance comparisons;
it does not update the installed SDK. `make test-cubes` runs its software-Mesa
reference and deliberate fault checks locally, without console access.
Native test/CTS builds verify the patched compiler source and reuse its archive
only when source, build configuration, compiler identity and archive hash match.
A changed compiler patch triggers a rebuild even when upstream Git HEAD is unchanged.

| Output | Purpose |
| --- | --- |
| `build/sdk/ps5-opengl-gl46/` | Relocatable OpenGL 4.6 headers, archives and build integration |
| `build/sdk/ps5-opengl-gl46/manifest.sha256` | Installed-file identity |
| `build/native-app/PPSA99005/dist/PPSA99005/` | Native homebrew folder app |
| `build/native-app/PPSA99005/selected-test.txt` | Selected example/test identity |

`make nanovg` and `make sokol` replace the same reusable output. Archive frozen
candidates before building another if their bytes are needed for validation.

### Local release profiles

After `make source-fetch`, choose `make sdk-dynamic` for the CI default or
`make sdk-1080p60` for a fixed display. Each command runs the normal SDK
build with draw profiling, multi-draw, deferred draw and GPU presentation
batching enabled. The dynamic SDK reserves 2160p120 capacity and starts at
1080p60. It includes the three runtime display-mode functions. The fixed
1080p60 SDK omits those functions and their header.

Each invocation uses a fresh directory under `build/sdk` named with the
source revision and profile. The last line prints `PS5_OPENGL_PREFIX` for
the application build. Keep the same prefix for every step that uses a
specific SDK. The local targets produce installed SDKs and check their
manifests and release configuration. Release packaging, signing and native
validation remain separate steps.

Run `make test-sdk-reinstall` after building either profile or `make sdk-gl46`.
The test builds in a temporary directory and reuses a single runtime build
directory across profile changes. It installs dynamic → 1080p60 → dynamic
into the same prefix, checks both reinstalls against clean manifests and
checks the runtime exports and high-refresh title flags. It links the three
example consumers against each reinstalled SDK. The ordinary installation
under `build/sdk/ps5-opengl-gl46` stays untouched.

## Install and run

Use an owner-configured console that already supports native folder apps.
Upload the generated folder to `/data/homebrew/PPSA99005`, then launch its
registered title. Subsequent iterations replace files there and relaunch.
Console enablement is outside this project.

Do not submit the OpenGL application ELF to elfldr. Optional Windows/WSL managed
testing uses the separately approved title control path in [Testing](testing.md).

## Reproducibility boundary

The publication preserves validated runtime sources and supplies the previously
local compiler changes. Source reproducibility is distinct from byte-identical
executables: compiler versions, debug paths and packaging can change hashes.
A fresh executable needs its own hardware receipt. Published results belong to
the frozen identities in [the validation report](validation.md).

## Native preparation workers

See [Native preparation and rendering updates](native-preparation-updates.md#build-configuration)
for opt-in asynchronous preparation, worker counts, and profiling restrictions.
