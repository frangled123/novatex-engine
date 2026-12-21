/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Test the production primitives with a fragmented allocator and forced OOM. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

typedef int halfword;
typedef struct { int hhlh, hhrh; } smemory_word;
static smemory_word *fixmem;
enum { null, param_size = 2 };
static int avail, dyn_used, fix_mem_end, fix_mem_max, param_stack[param_size];
static int ini_version, ready_already, nv_live, nv_fused;
#define token_link(i) fixmem[i].hhrh
#define token_info(i) fixmem[i].hhlh
#define set_token_link(i,n) (token_link(i) = (n))
#define set_token_info(i,n) (token_info(i) = (n))
#define NV_CHECK(expr) assert(expr)

static int nv_exact(smemory_word *mem, size_t n, int p, int last, int count)
{
    for (; count; --count) {
        if (p <= 0 || (size_t)p >= n || (count == 1 && p != last)) return 0;
        p = mem[p].hhrh;
    }
    return !p;
}

static int failures;
static void *allocate(void *p, size_t n)
{
    if (!failures) return realloc(p, n);
    --failures;
    return NULL;
}
static halfword get_avail(void);
#define realloc allocate
#define V31_OWNER
#include "v3store.h"
#undef realloc

static halfword get_avail(void)
{
    assert(!avail && fix_mem_end == fix_mem_max);
    fix_mem_max += 3;
    fixmem = v31_grow(fix_mem_max + 1u);
    assert(fixmem);
    ++dyn_used;
    return ++fix_mem_end;
}

int main(void)
{
    fix_mem_end = fix_mem_max = 9;
    fixmem = calloc(10, sizeof(*fixmem));
    v31_slots = calloc(param_size, sizeof(*v31_slots));
    assert(fixmem && v31_slots);
    avail = 3;
    token_link(3) = 7;
    token_link(7) = 2;
    int tail = 1;
    const int ids[] = {3, 7, 2, 10, 11, 12, 13, 14};
    for (int i = 0; i < 8; ++i) {
        tail = v31_append(tail, 20+i);
        assert(tail == ids[i] && !token_link(tail) && dyn_used == i+1);
    }
    assert(v31_capacity == 19 && fix_mem_max == 15);
    v31_install(0, 3, (struct v31_extent){14, 8});
    v31_install(1, 0, (struct v31_extent){0, 0});
    assert(!param_stack[1] && !v31_slots[1].count);
    failures = 2;
    assert(!v31_grow(32) && !failures && v31_capacity == 19);
    failures = 1;
    fixmem = v31_grow(32);
    assert(fixmem && v31_capacity == 32 && !failures);
    avail = 9;
    v31_pop(0);
    assert(!dyn_used && !v31_slots[0].count);
    for (int i = 0; i < 8; ++i) {
        assert(avail == ids[i] && token_info(avail) == 20+i);
        avail = token_link(avail);
    }
    assert(avail == 9);
    free(fixmem);
    free(v31_slots);
    return 0;
}
