# Compiler update validation

This comparison starts from Mesa 26.2.0 with the public PSBC base
`a92a1228`. It updates both inputs together to
[Mesa 26.2.8](https://docs.mesa3d.org/relnotes/26.2.8.html) and
[PSBC 28697f00](https://github.com/PS4-OpenGNM/opengnm-psbc/commit/28697f007862427ebec54388ec972ce6e3545912).
The pins in [dependencies.json](../dependencies.json) and the
[Mesa patch](../toolchain/mesa-ps5.patch) identify the resulting sources.

## Integration decisions

- Use the 26.2.8 primitive conversion cleanup and count checks. Calculate
  converted counts with the effective primitive mask for each restart
  range. Preserve the original U8 index and primitive restart flags.
- Keep the PS5 resource binding layout and linked-stage parameter exports.
  The upstream standalone layout and legacy parameter export setup
  conflict with those paths. Retain the updated legacy register limits.
- Match intrinsic and opcode tables on both sides of the NIR handoff.
  Update the associated explicit IO, divergence and cooperative matrix
  handling. Clear the shader specification pointer during serialization.
  The compiler has no use for the source specification string.
- Keep the two-pass geometry and tessellation rendering paths. This update
  does not change their advertised capabilities.

## Reproduce the compiler check

Use separate clean Git worktrees for the parent and the updated revision.
Keep the old worktree intact. Each revision needs its own `third_party` and
`build` directories. The source fetcher rejects a compiler checkout at a
different revision. See [Building](building.md) for host dependencies and
the native toolchain environment.

Run the following in each worktree with the same toolchain.

```sh
make source-fetch
make sdk-gl46
bash tests/ps5/test_mesa_patch_sources.sh
bash tests/ps5/glsl_handoff/configure.sh
ninja -C build/mesa-host-frontend -j6 src/compiler/glsl/glsl_compiler
python3 tests/ps5/glsl_handoff/run.py
python3 tests/ps5/glsl_handoff/run.py --private-arrays
make test test-staging test-regressions
```

From the updated worktree, supply the absolute path of the earlier
worktree in `BEFORE` and compare the two sets of outputs.

```sh
python3 tests/ps5/glsl_handoff/compare.py "$BEFORE" "$PWD"
```

The comparison relinks each handoff's backend with an observer around
`psbc_compile_nir`. It checks the GLSL source identity and compares the
PS5 machine code and metadata bytes. Metadata includes struct padding,
so compare on the same host with the same compiler settings. A mismatch
needs inspection before it can be classified as a rendering difference.

All six compute fixtures had different serialized NIR and identical PS5
code and metadata. Code lengths were 84, 76 and 88 bytes for the regular
fixtures and 2,652, 424 and 432 bytes for the private-array fixtures.
The host and target ABI probes agreed on all 1,872 bytes. Both SDK
profiles linked, the consumer checks passed and the capability and link
audits retained 344 behavioral commands and 657 exported core commands.

## Focused hardware comparison

The [comparison record](../validation/2026-12-28-compiler.json) identifies
both compiler inputs, the driver file, the shader cache identities and
the per-build outcome digests. The comparison selected every case in 17
families from the 64×64 main configuration of the [October
run](../validation/2026-10-01-gl46-conformance). These include compute,
image access, shader storage, atomic counters, SPIR-V, indirect drawing,
shader draw parameters, transform feedback, geometry and tessellation.

The PS5 used firmware 6.02. Both runs used the same driver source, settings,
CTS revision and ordered list of 670 cases. The runner required an explicit
case list. The full 19,714-entry session was checked against the
[pinned inventory](../conformance/vk-gl-cts/gl46-4.6.8.1-inventory.json)
before selecting the families. An earlier check with the 4.6.0.x list
covered 667 cases. This record uses the complete selection from
`main/gl46-main.txt`, which adds transform feedback geometry, a negative
atomic-counter offset and SPIR-V capabilities validation.

Both 670-case runs completed without a failed case, warning, waiver or
device loss. Each recorded 668 passes and the same two unsupported cases
as the October capture. Neither unsupported case counts as a pass.

- `KHR-GL46.draw_elements_base_vertex_tests.valid_active_tf`
- `KHR-GL46.tessellation_shader.tessellation_shader_tessellation.max_in_out_attributes`

Run `python3 -m unittest discover -s tools -p test_compiler_upgrade.py` to
reconstruct the selected case list from the retained CSV and check both
outcome digests, the build identities and the compiler comparison records.
The tested compiler snapshots predate the final documentation and test
packaging. The hashes in the capture identify those snapshots. This check
covers the selected families and leaves the full qualification unchanged.

## Files written by the SPIR-V capabilities test

The [CTS test](https://github.com/KhronosGroup/VK-GL-CTS/blob/067e8832315e79817ede1c4863804e440f5d1c80/external/openglcts/modules/gl/gl4cGlSpirvTests.cpp)
calls `commonUtils::writeSpirV` when the package directory is writable.
On this PS5 it regenerated eight `.nspv` files in
`gl_cts/data/spirv/spirv_validation_capabilities/`. The original inputs
and the generated files have different hashes. Both launches generated
the same eight outputs. These files come from the CTS reference compiler.
The six machine code comparisons above measure the PS5 compiler separately.

A subsequent install check detected the changed files and stopped before
launch. To reproduce this comparison, keep the original candidate intact.
After closing each test under the shared lock, archive its result files
and the eight outputs. Compare the complete inventory against the frozen
candidate and the recorded results. Investigate any additional change.
Each output here had a one-byte count of 1 followed by a four-byte shader
type. After removing this header, all eight modules passed
`spirv-val --target-env opengl4.5`. Each entry point and stage matched
the original. The saved post-run inventory was used only to verify the
closed installation. The next launch restored and verified every input.
