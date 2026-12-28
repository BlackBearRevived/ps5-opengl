// PS5 OpenGL - OpenGL implementation for PlayStation 5.
// Copyright (C) 2026 BlackBearReloaded
// SPDX-License-Identifier: GPL-3.0-or-later

/* Observe the host handoff without changing the compiler or the linked shaders.
 * The private-array tests also compile a negative control with private storage
 * turned off. Only the three positive cases belong in this comparison. */
#include <assert.h>
#include <stdio.h>
#include "psbc_compile.h"

PsbcResult __real_psbc_compile_nir(const struct nir_shader *,
                                  const PsbcCompileOptions *, PsbcShaderOutput *);

static void
record(unsigned index, const char *suffix, const void *bytes, size_t size)
{
   char path[48];
   snprintf(path, sizeof(path), "fixture-%u.%s", index, suffix);
   FILE *fp = fopen(path, "wb");
   assert(fp && size && fwrite(bytes, 1, size, fp) == size);
   assert(fclose(fp) == 0);
}

PsbcResult
__wrap_psbc_compile_nir(const struct nir_shader *nir,
                        const PsbcCompileOptions *options, PsbcShaderOutput *output)
{
   static unsigned index;
   PsbcResult status = __real_psbc_compile_nir(nir, options, output);
   if (options->compute_private_buffer == CAPTURE_PRIVATE) {
      assert(index < 3 && status == PSBC_RESULT_OK);
      record(index, "code", output->machine_code, output->machine_code_size);
      record(index, "metadata", &output->metadata, sizeof(output->metadata));
      ++index;
   }
   return status;
}
