/* SPDX-License-Identifier: GPL-2.0-or-later
   Linked only into the isolated Linux diagnostics. Neither the stock executable
   nor the timed whole-document candidate includes any of these wrappers. */
#define _GNU_SOURCE
#include "ptexlib.h"
#include <time.h>
#include <dlfcn.h>
#include <stdint.h>

extern boolean __real_load_fmt_file(const char *);
extern sa_tree __real_undump_sa_tree(const char *);

#ifdef NV_FMT_CLOCK
/* A separate link for the two coarse timers. No per-word observation here. */
static unsigned long long trees;
static unsigned long long now_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (unsigned long long)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

boolean __wrap_load_fmt_file(const char *path)
{
    trees = 0;
    unsigned long long start = now_ns();
    boolean ok = __real_load_fmt_file(path);
    fprintf(stderr, "\nNV16 clock %llu %llu\n", now_ns() - start, trees);
    return ok;
}

sa_tree __wrap_undump_sa_tree(const char *name)
{
    unsigned long long start = now_ns();
    sa_tree a = __real_undump_sa_tree(name);
    trees += now_ns() - start;
    return a;
}

#else
/* Stream evidence and logical state, for one trusted input in a fresh cwd.
   Never include pointer values, unused halves of unions, or unused stack slots. */
static FILE *raw, *state;
static size_t position, reads, allocs, copied;
static int inside;
static struct site {
    void *pc;
    size_t calls, small, bytes;
} sites[2048];

extern int __real_gzread(gzFile, void *, unsigned);
extern void *__real_xmalloc(size_t);
extern void *__real_memcpy(void *, const void *, size_t);
extern void __real_do_zundump(char *, int, int, FILE *);

int __wrap_gzread(gzFile stream, void *dst, unsigned size)
{
    /* Count the swap temporary only, excluding zlib and our evidence writes. */
    int saved = inside;
    inside = 0;
    int n = __real_gzread(stream, dst, size);
    if (raw && n > 0) {
        if (fwrite(dst, 1, (size_t)n, raw) != (size_t)n) abort();
        position += n;
        reads++;
    }
    inside = saved;
    return n;
}

void *__wrap_xmalloc(size_t size)
{
    if (inside) ++allocs;
    return __real_xmalloc(size);
}

void *__wrap_memcpy(void *dst, const void *src, size_t size)
{
    if (inside) copied += size;
    return __real_memcpy(dst, src, size);
}

void __wrap_do_zundump(char *p, int size, int n, FILE *file)
{
    void *pc = __builtin_return_address(0);
    size_t i = ((uintptr_t)pc >> 3) % 2048;
    for (int k = 0; sites[i].pc && sites[i].pc != pc; ++k) {
        if (k == 2048) abort();
        i = (i + 1) % 2048;
    }
    sites[i].pc = pc;
    sites[i].calls += n != 0;
    sites[i].small += n > 0 && (size_t)size*n <= 8;
    sites[i].bytes += (size_t)size*n;
    inside = 1;
    __real_do_zundump(p, size, n, file);
    inside = 0;
}

static void save(unsigned value)
{
    if (fwrite(&value, sizeof(value), 1, state) != 1) abort();
}

sa_tree __wrap_undump_sa_tree(const char *name)
{
    size_t before = position, first = 0, rows = 0;
    sa_tree a = __real_undump_sa_tree(name);
    save(a->stack_step);
    save(a->stack_size);
    save(a->stack_ptr);
    save(a->dflt.uint_value);
    save(a->stack != NULL);
    save(a->tree != NULL);
    int type = a->tree ? a->stack_type : 0;
    save(type);
    size_t cursor = before + (a->tree ? 4 : 3) * sizeof(int);
    if (a->tree) {
        for (int h = 0; h < HIGHPART; ++h) {
            cursor += sizeof(boolean);
            save(a->tree[h] != NULL);
            if (!a->tree[h]) continue;
            for (int m = 0; m < MIDPART; ++m) {
                cursor += sizeof(boolean);
                sa_tree_item *row = a->tree[h][m];
                save(row != NULL);
                if (!row) continue;
                if (!rows++) first = cursor;
                cursor += LOWPART * sizeof(int) * (type == 2 ? 2 : 1);
                for (int i = 0; i < LOWPART; ++i) {
                    if (type == 2) {
                        save(row[i].dump_uint.value_1);
                        save(row[i].dump_uint.value_2);
                    } else {
                        save(row[i].uint_value);
                    }
                }
            }
        }
    }
    if (cursor != position) abort();
    fprintf(stderr, "\nNV16 tree %s %zu %zu %d %zu %zu\n", name, before, position, type, rows, first);
    return a;
}

boolean __wrap_load_fmt_file(const char *path)
{
    raw = fopen("stream.bin", "wbx");
    state = fopen("tables.bin", "wbx");
    if (!raw || !state) abort();
    boolean ok = __real_load_fmt_file(path);
    if (fclose(raw) || fclose(state)) abort();
    raw = state = NULL;
    for (int i=0; i<2048; ++i) if (sites[i].pc) {
        Dl_info d;
        const char *name = dladdr(sites[i].pc, &d) && d.dli_sname ? d.dli_sname : "local";
        fprintf(stderr, "\nNV16 site %s %zu %zu %zu\n", name, sites[i].calls,
                sites[i].small, sites[i].bytes);
    }
    fprintf(stderr, "\nNV16 counts %zu %zu %zu %zu\n", position, reads, allocs, copied);
    return ok;
}
#endif
