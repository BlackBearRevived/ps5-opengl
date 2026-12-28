#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise real NIR compilation, persisted output, invalidation and damaged records."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
psbc = root / 'third_party/opengnm-psbc'
code = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include <dirent.h>
#include <sys/stat.h>
#include <pthread.h>
#include <errno.h>
#include <unistd.h>
#include "compiler/nir/nir_builder.h"
#include "psbc_compile.h"
static unsigned compilations;
#ifdef PS5_DRAW_PROFILE
static uint64_t os_time_get_nano(void) { static uint64_t t; return ++t; }
static bool ps5_profile_log(void) { return false; }
#endif
static PsbcResult counted(const nir_shader *nir, const PsbcCompileOptions *o, PsbcShaderOutput *out) {
    ++compilations; return psbc_compile_nir(nir,o,out);
}
/* Script short reads, interrupted operations and a hard error on the
 * final EOF probe without changing the driver or the other threads. */
static _Thread_local size_t remaining;
static _Thread_local int scripted, interrupted;
static ssize_t read_test(int fd, void *dst, size_t n) {
    if (!scripted) return read(fd,dst,n);
    if (interrupted) { interrupted=0; errno=EINTR; return -1; }
    interrupted=1;
    if (!remaining) { errno=EIO; return -1; }
    if (n>37) n=37;
    if (n>remaining) n=remaining;
    ssize_t result=read(fd,dst,n);
    if (result>0) remaining-=result;
    return result;
}
#define read read_test
#define psbc_compile_nir counted
#include "ps5_shader_cache.h"
#undef psbc_compile_nir
#undef read

static void check_temporary_files(const char *dir) {
    char path[512], stale[17][544], tmp[544], other[544];
    assert(snprintf(path, sizeof(path), "%s/reserve.bin", dir) < sizeof(path));
    /* An interrupted process can leave every candidate in a probe occupied. */
    for (unsigned i=0; i<17; ++i) {
        snprintf(stale[i], sizeof(stale[i]), "%s.%08x.%08x", path, (unsigned)getpid(), i);
        int fd=open(stale[i], O_WRONLY|O_CREAT|O_EXCL, 0600);
        assert(fd>=0 && write(fd,"x",1)==1 && !close(fd));
    }
    assert(ps5_shader_cache_create(path,tmp,sizeof(tmp))==-1);
    int a=ps5_shader_cache_create(path,tmp,sizeof(tmp));
    int b=ps5_shader_cache_create(path,other,sizeof(other));
    assert(a>=0 && b>=0 && strcmp(tmp,other) && strcmp(tmp,stale[16]));
    struct stat st;
    assert(!fstat(a,&st) && !(st.st_mode & 0077));
    assert(!close(a) && !close(b) && !unlink(tmp) && !unlink(other));
    assert(ps5_shader_cache_create(path,tmp,strlen(path)+1)==-1);
    assert(access(path,F_OK)==-1 && errno==ENOENT);
    for (unsigned i=0; i<17; ++i) {
        int fd=open(stale[i],O_RDONLY);
        char c=0;
        assert(fd>=0 && read(fd,&c,1)==1 && c=='x' && !close(fd) && !unlink(stale[i]));
    }
}

struct writer { const char *path; uint8_t *key; const PsbcShaderOutput *shader; };
static void *replace_slot(void *data) {
    const struct writer *w=data;
    for (unsigned i=0; i<16; ++i) {
        PsbcShaderOutput found={0};
        assert(ps5_shader_cache_write(w->path,w->key,w->shader));
        bool occupied;
        assert(ps5_shader_cache_read(w->path,w->key,&found,&occupied) && !occupied);
        assert(found.machine_code_size==w->shader->machine_code_size);
        assert(!memcmp(found.machine_code,w->shader->machine_code,found.machine_code_size));
        psbc_free_output(&found);
    }
    return NULL;
}

static void check_two_slots(const char *dir, const PsbcShaderOutput *shader, const PsbcShaderOutput *compute) {
    char path[4096], a[4096], b[4096];
    uint8_t first[BLAKE3_KEY_LEN]={0}, second[BLAKE3_KEY_LEN]={2}, other[BLAKE3_KEY_LEN]={4};
    PsbcShaderOutput found={0};
    snprintf(a,sizeof(a),"%s/000.bin",dir);
    snprintf(b,sizeof(b),"%s/001.bin",dir);
    assert(ps5_shader_cache_lookup(dir,0,first,&found,path,sizeof(path))==-1);
    assert(ps5_shader_cache_lookup(dir,2,first,&found,path,4)==-1);
    assert(ps5_shader_cache_lookup(dir,2,first,&found,path,sizeof(path))==0 && !strcmp(path,a));
    assert(ps5_shader_cache_write(path,first,shader));
    assert(ps5_shader_cache_lookup(dir,1,second,&found,path,sizeof(path))==0 && !strcmp(path,a));
    assert(ps5_shader_cache_lookup(dir,2,second,&found,path,sizeof(path))==0 && !strcmp(path,b));
    assert(ps5_shader_cache_write(path,second,compute));
    for (unsigned i=0; i<32; ++i) {
        assert(ps5_shader_cache_lookup(dir,2,i%2 ? second : first,&found,path,sizeof(path))==1);
        assert(!strcmp(path,i%2 ? b : a));
        const PsbcShaderOutput *expected=i%2 ? compute : shader;
        assert(found.machine_code_size==expected->machine_code_size);
        assert(!memcmp(found.machine_code,expected->machine_code,found.machine_code_size));
        assert(!memcmp(&found.metadata,&expected->metadata,sizeof(found.metadata)));
        psbc_free_output(&found);
    }
    assert(ps5_shader_cache_lookup(dir,2,other,&found,path,sizeof(path))==0 && !strcmp(path,a));
    assert(!truncate(b,1));
    assert(ps5_shader_cache_lookup(dir,2,second,&found,path,sizeof(path))==0 && !strcmp(path,b));
    assert(!unlink(a) && !unlink(b));
    /* The last unpaired slot of an odd-sized cache has no second filename. */
    assert(ps5_shader_cache_lookup(dir,3,second,&found,path,sizeof(path))==0);
    assert(ps5_shader_cache_write(path,second,compute));
    other[0]=5;
    assert(ps5_shader_cache_lookup(dir,3,other,&found,a,sizeof(a))==0 && !strcmp(a,path));
    assert(!unlink(path));
}

int main(int argc, char **argv) {
    assert(argc==3);
    check_temporary_files(argv[1]);
    assert(!unsetenv("PS5_SHADER_CACHE_MAX_BYTES"));
    assert(ps5_shader_cache_slots(NULL)==65536);
    assert(ps5_shader_cache_slots("4294967296")==65536);
    assert(ps5_shader_cache_slots("18446744073709551615")==65536);
    assert(ps5_shader_cache_slots("131071")==1);
    assert(ps5_shader_cache_slots("131072")==2);
    const char *bad_budgets[]={"", "0", "65535", "-1", " 65536", "65536B", "18446744073709551616"};
    for (unsigned i=0; i<sizeof(bad_budgets)/sizeof(*bad_budgets); ++i)
        assert(!ps5_shader_cache_slots(bad_budgets[i]));
    assert(!setenv("PS5_SHADER_CACHE_DIR",argv[1],1));
    psbc_init();
    nir_builder b=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,
        psbc_get_nir_options(PSBC_STAGE_FRAGMENT),"cache-check");
    nir_variable *color=nir_variable_create(b.shader,nir_var_shader_out,glsl_vec4_type(),"color");
    color->data.location=FRAG_RESULT_DATA0;
    nir_store_var(&b,color,nir_imm_vec4(&b,1,0.25,0.125,1),15);
    PsbcCompileOptions o; memset(&o,0,sizeof(o));
    o.target=PSBC_TARGET_PS5; o.stage=PSBC_STAGE_FRAGMENT; o.entrypoint="main"; o.optimise=true;
    PsbcShaderOutput a={0},cached={0};
    assert(ps5_compile_cached_nir(b.shader,&o,&a)==PSBC_RESULT_OK);
    assert(compilations==(unsigned)atoi(argv[2]));
    unsigned before=compilations;
    char entry[]="main"; o.entrypoint=entry;
    assert(ps5_compile_cached_nir(b.shader,&o,&cached)==PSBC_RESULT_OK);
    assert(compilations==before && cached.machine_code!=a.machine_code && cached.data!=a.data);
    assert(a.size==cached.size && a.machine_code_size==cached.machine_code_size);
    assert(!memcmp(a.data,cached.data,a.size));
    assert(!memcmp(a.machine_code,cached.machine_code,a.machine_code_size));
    assert(!memcmp(&a.metadata,&cached.metadata,sizeof(a.metadata)));
    psbc_free_output(&cached);
    nir_builder cs=nir_builder_init_simple_shader(MESA_SHADER_COMPUTE,
        psbc_get_nir_options(PSBC_STAGE_COMPUTE),"compute-cache-check");
    cs.shader->info.num_ssbos=1;
    cs.shader->info.workgroup_size[0]=cs.shader->info.workgroup_size[1]=
        cs.shader->info.workgroup_size[2]=1;
    nir_def *zero=nir_imm_int(&cs,0);
    nir_store_ssbo(&cs,nir_imm_int(&cs,911),zero,zero,.write_mask=1,.align_mul=4);
    PsbcCompileOptions co={.target=PSBC_TARGET_PS5,.stage=PSBC_STAGE_COMPUTE,.optimise=true,
        .address32_hi=2,.gallium_buffer_arrays=true,.descriptor_binding_count=1,
        .descriptor_bindings={{.binding=PSBC_GALLIUM_SSBO_ARRAY_BINDING(PSBC_STAGE_COMPUTE),
        .type=PSBC_DESCRIPTOR_STORAGE_BUFFER,.array_size=16,.stride=16}}};
    PsbcShaderOutput first={0};
    assert(ps5_compile_cached_nir(cs.shader,&co,&first)==PSBC_RESULT_OK);
    assert(compilations==before*2);
    assert(ps5_compile_cached_nir(cs.shader,&co,&cached)==PSBC_RESULT_OK);
    assert(compilations==before*2 && first.machine_code_size==cached.machine_code_size);
    assert(!memcmp(first.machine_code,cached.machine_code,first.machine_code_size));
    assert(!memcmp(&first.metadata,&cached.metadata,sizeof(first.metadata)));
    char pair_dir[4096];
    snprintf(pair_dir,sizeof(pair_dir),"%s/pair",argv[1]);
    assert(!mkdir(pair_dir,0700));
    check_two_slots(pair_dir,&a,&first);
    assert(!rmdir(pair_dir));
    psbc_free_output(&first); psbc_free_output(&cached); ralloc_free(cs.shader);
#ifdef PS5_DRAW_PROFILE
    assert(SHADER_READ(hits)==4-before*2 && SHADER_READ(compute_hits)==2-before);
    assert(SHADER_READ(misses)==before*2 && SHADER_READ(writes)==before*2);
    assert(SHADER_READ(compilations)==compilations && !SHADER_READ(failures));
    assert(SHADER_READ(read_bytes)>0 && SHADER_READ(lookup_ns)==4);
    assert(SHADER_READ(longest_ns)==before && SHADER_READ(compile_ns)==compilations);
    assert(SHADER_READ(store_ns)==before*2 && !!SHADER_READ(written_bytes)==!!before);
    ps5_shader_profile_report();
#endif
    if (!before) { psbc_free_output(&a); ralloc_free(b.shader); psbc_shutdown(); return 0; }
    assert(!setenv("PS5_SHADER_CACHE_MAX_BYTES","0",1));
    before=compilations;
    assert(ps5_compile_cached_nir(b.shader,&o,&cached)==PSBC_RESULT_OK && compilations==before+1);
    psbc_free_output(&cached);
#ifdef PS5_DRAW_PROFILE
    assert(SHADER_READ(bypass)==1);
#endif
    assert(!unsetenv("PS5_SHADER_CACHE_MAX_BYTES"));
    /* A changed compile option must miss even with identical input NIR. */
    before=compilations; o.address32_hi=1;
    assert(ps5_compile_cached_nir(b.shader,&o,&cached)==PSBC_RESULT_OK && compilations==before+1);
    psbc_free_output(&cached); o.address32_hi=0;
    nir_builder changed=nir_builder_init_simple_shader(MESA_SHADER_FRAGMENT,
        psbc_get_nir_options(PSBC_STAGE_FRAGMENT),"changed-input");
    nir_variable *changed_color=nir_variable_create(changed.shader,nir_var_shader_out,glsl_vec4_type(),"color");
    changed_color->data.location=FRAG_RESULT_DATA0;
    nir_store_var(&changed,changed_color,nir_imm_vec4(&changed,0,1,0,1),15);
    before=compilations;
    assert(ps5_compile_cached_nir(changed.shader,&o,&cached)==PSBC_RESULT_OK && compilations==before+1);
    assert(a.machine_code_size!=cached.machine_code_size || memcmp(a.machine_code,cached.machine_code,a.machine_code_size));
    psbc_free_output(&cached); ralloc_free(changed.shader);
    /* Exercise exact record parser independently, including a colliding slot. */
    char path[4096]; snprintf(path,sizeof(path),"%s/test.bin",argv[1]);
    uint8_t key[BLAKE3_KEY_LEN]={0}, wrong[BLAKE3_KEY_LEN]={1};
    struct writer w={path,key,&a};
    pthread_t threads[4];
    for (unsigned i=0; i<4; ++i) assert(!pthread_create(&threads[i],NULL,replace_slot,&w));
    for (unsigned i=0; i<4; ++i) assert(!pthread_join(threads[i],NULL));
    /* Rename cannot replace the directory. No temporary file may leak. */
    assert(!ps5_shader_cache_write(argv[1],key,&a));
    bool occupied;
    assert(!ps5_shader_cache_read(path,wrong,&cached,&occupied) && occupied);
    assert(ps5_shader_cache_read(path,key,&cached,&occupied)); psbc_free_output(&cached);
    struct stat st;
    assert(!stat(path,&st) && st.st_size>(off_t)sizeof(struct ps5_shader_cache_record));
    scripted=interrupted=1; remaining=st.st_size+1;
    assert(ps5_shader_cache_read(path,key,&cached,&occupied) && !occupied && remaining==1);
    assert(cached.machine_code_size==a.machine_code_size &&
           !memcmp(cached.machine_code,a.machine_code,a.machine_code_size));
    psbc_free_output(&cached);
    remaining=st.st_size;
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied) && !occupied && !remaining);
    remaining=st.st_size-1;
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied) && !occupied && !remaining);
    scripted=0;
    FILE *f=fopen(path,"ab"); assert(f); fputc(1,f); assert(!fclose(f));
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied) && !occupied);
    assert(!truncate(path,st.st_size-1));
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied) && !occupied);
    assert(ps5_shader_cache_write(path,key,&a));
    f=fopen(path,"r+b"); assert(f); assert(!fseek(f,-1,SEEK_END));
    int value=fgetc(f); assert(!fseek(f,-1,SEEK_END)); fputc(value^1,f); fclose(f);
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied));
    f=fopen(path,"wb"); assert(f); fputc(1,f); fclose(f);
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied));
    struct ps5_shader_cache_record bad={0}; bad.code_size=UINT32_MAX;
    f=fopen(path,"wb"); assert(f); fwrite(&bad,sizeof(bad),1,f); fclose(f);
    assert(!ps5_shader_cache_read(path,key,&cached,&occupied)); unlink(path);
    assert(!setenv("PS5_SHADER_CACHE_DIR","/nonexistent/cache",1)); before=compilations;
    assert(ps5_compile_cached_nir(b.shader,&o,&cached)==PSBC_RESULT_OK && compilations==before+1);
    psbc_free_output(&cached); psbc_free_output(&a); ralloc_free(b.shader); psbc_shutdown();
}
'''
with tempfile.TemporaryDirectory() as directory:
    directory = Path(directory)
    cache = directory / 'cache'
    cache.mkdir()
    member = directory / 'member.o'
    member.write_bytes(b'first compiler object')
    archive = directory / 'compiler.a'
    subprocess.run(['ar', 'rcT', str(archive), str(member)], check=True)
    header = directory / 'identity.h'
    identify = ['python3', str(root / 'tools/shader-cache-build-id.py'), str(header), str(archive)]
    subprocess.run(identify, check=True)
    original = header.read_text()
    member.write_bytes(b'changed compiler object')
    subprocess.run(identify, check=True)
    assert original != header.read_text(), 'Thin archive member change must invalidate cache'
    for version in ('first', 'changed'):
        obj, exe = str(directory / 'check.o'), str(directory / 'check')
        subprocess.run(['clang-18', '-std=gnu11', '-O2', '-Wall', '-Werror',
            '-DHAVE_ENDIAN_H=1', '-DHAVE_FUNC_ATTRIBUTE_PACKED=1', '-DHAVE_PTHREAD=1',
            '-DHAVE_STRUCT_TIMESPEC=1', '-D_GNU_SOURCE',
            *(['-DPS5_DRAW_PROFILE=1'] if version == 'changed' else []),
            f'-DPS5_SHADER_CACHE_BUILD_ID="{version}"',
            '-I', str(psbc / 'include/mesa'), '-I', str(psbc / 'include'),
            '-I', str(psbc / 'src'), '-I', str(psbc / 'libpsbc'),
            '-I', str(root / 'src/gallium/ps5'), '-x', 'c', '-c', '-o', obj, '-'],
            input=code, text=True, check=True)
        subprocess.run(['g++', '-o', exe, obj, str(psbc / 'libpsbc.a'), '-pthread', '-lm'], check=True)
        for expect in ('1', '0'):
            run = subprocess.run([exe, str(cache), expect], check=True, timeout=30,
                                 stdout=subprocess.PIPE, text=True)
            assert not list(directory.glob('cache.*')), 'failed rename leaked a temporary file'
            assert all(p.suffix == '.bin' for p in cache.iterdir()), 'unexpected temporary file'
            assert '[ps5-shader-cache]' not in run.stdout
            assert ('[ps5-shader-summary]' in run.stdout) == (version == 'changed')
print('PASS: real compiled output survives restart; option/build changes miss; corruption, truncation, oversized records and unavailable storage fall back')
