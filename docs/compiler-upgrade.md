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
