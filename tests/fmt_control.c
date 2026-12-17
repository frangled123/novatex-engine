/* SPDX-License-Identifier: GPL-2.0-or-later
   Exercise the same span and leaf code without a TeX installation. */
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define LOWPART 128
typedef union {
    unsigned int uint_value;
    struct { unsigned int value_1, value_2; } dump_uint;
} sa_tree_item;

struct source {
    const unsigned char *p;
    unsigned left, chunk, calls;
    int terminal;
};
typedef struct source *gzFile;

static int gzread(gzFile s, void *dst, unsigned n)
{
    ++s->calls;
    if (!s->left) return s->terminal;
    if (n > s->chunk) n = s->chunk;
    if (n > s->left) n = s->left;
    memcpy(dst, s->p, n);
    s->p += n;
    s->left -= n;
    return (int)n;
}
#include "../engine/novatex-fmt-leaves.h"

static void leaf(int kind)
{
    unsigned n = 4*LOWPART*kind;
    unsigned char raw[8*LOWPART+2];
    sa_tree_item cells[LOWPART+2], sentinel[LOWPART+2];
    memset(sentinel, 0xa5, sizeof(sentinel));
    for (unsigned i = 0; i < n/4; ++i) {
        raw[1+i*4] = 0x80;
        raw[2+i*4] = 1;
        raw[3+i*4] = 0x7e;
        raw[4+i*4] = (unsigned char)i;
    }
    /* Unaligned input. A short request must never partially install a leaf. */
    memcpy(cells, sentinel, sizeof(cells));
    assert(!nv_decode_leaf(cells+1, kind, raw+1, n-1));
    assert(!nv_decode_leaf(cells+1, kind, raw+1, n+1));
    assert(!nv_decode_leaf(cells+1, 3, raw+1, n));
    for (unsigned stop = 0; stop < n; ++stop) {
        struct source s = {raw+1, stop, 31, 0, stop % 2 ? -1 : 0};
        assert(!nv_take_leaf(&s, cells+1, kind));
        assert(!memcmp(cells, sentinel, sizeof(cells)));
    }
    assert(nv_decode_leaf(cells+1, kind, raw+1, n));
    for (unsigned chunk = 1; chunk <= n*2; chunk *= 2) {
        struct source s = {raw+1, n+1, chunk, 0, -1};
        memcpy(cells, sentinel, sizeof(cells));
        assert(nv_take_leaf(&s, cells+1, kind));
        assert(s.p == raw+1+n && s.left == 1 && s.calls == (n+chunk-1)/chunk);
        assert(!memcmp(cells, sentinel, sizeof(*cells)));
        assert(!memcmp(cells+LOWPART+1, sentinel, sizeof(*cells)));
        for (int i = 0; i < LOWPART; ++i) {
            unsigned v = 0x80017e00u + (unsigned)(kind*i);
            if (kind == 1) assert(cells[1+i].uint_value == v);
            else {
                assert(cells[1+i].dump_uint.value_1 == v);
                assert(cells[1+i].dump_uint.value_2 == v+1);
            }
        }
    }
}

int main(void)
{
    const char *reason;
    unsigned char b[4] = {0};
    struct source s = {b, 0, 1, 0, 5};
    assert(!nv_leaf_policy(NULL, 0, &reason) && !reason);
    assert(!nv_leaf_policy("0", 0, &reason) && !reason);
    assert(!nv_leaf_policy("yes", 0, &reason) && !strcmp(reason, "unknown-setting"));
    assert(!nv_leaf_policy("1", 1, &reason) && !strcmp(reason, "initex"));
#if defined(NO_DUMP_SHARE) || defined(WORDS_BIGENDIAN) || !defined(__linux__) || !defined(__x86_64__)
    assert(!nv_leaf_policy("1", 0, &reason) && !strcmp(reason, "unsupported-build"));
#else
    assert(nv_leaf_policy("1", 0, &reason) && !reason);
#endif
    assert(nv_fmt_exact(&s, b, 4, 0));
    assert(!nv_fmt_exact(&s, b, 4, INT_MAX));
    assert(!nv_fmt_exact(&s, b, 4, -1));
    assert(!nv_fmt_exact(&s, b, 0, 1));
    assert(!nv_take_leaf(&s, NULL, -1));
    assert(!s.calls && !nv_fmt_exact(&s, b, 4, 1));
    leaf(1);
    leaf(2);
    return 0;
}
