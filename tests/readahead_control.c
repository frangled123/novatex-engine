/* SPDX-License-Identifier: GPL-2.0-or-later */
/* A deliberately short-reading source with an allocation-failure control. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct stream {
    unsigned position, size, chunk;
} *gzFile;

static unsigned char value(unsigned n)
{
    return (unsigned char)((n ^ (n >> 8) ^ (n >> 16)) & 255);
}

static int gzread(gzFile input, void *p, unsigned count)
{
    if (count > input->size - input->position)
        count = input->size - input->position;
    if (count > input->chunk)
        count = input->chunk;
    for (unsigned i = 0; i < count; ++i)
        ((unsigned char *)p)[i] = value(input->position++);
    return (int)count;
}

static int deny;
static void *allocate(size_t n)
{
    return deny ? NULL : malloc(n);
}

#define malloc allocate
#include "../engine/novatex-readahead.inc"
#undef malloc

int main(void)
{
    unsigned char dest[3 * NV_WINDOW + 17];
    const unsigned widths[] = {1, 2, 4, 8, NV_WINDOW, 2 * NV_WINDOW + 7, 3, 513};
    assert(getenv("NOVATEX_READAHEAD") && !strcmp(getenv("NOVATEX_READAHEAD"), "1"));
    for (unsigned run = 0; run < 2; ++run) {
        struct stream s = {0, 5 * NV_WINDOW, run ? 61 : 2 * NV_WINDOW};
        unsigned pos = 0;
        nv_read_start();
        assert(nv_reader.bytes && !nv_reader.next && !nv_reader.end);
        for (unsigned i = 0; i < sizeof(widths) / sizeof(widths[0]); ++i) {
            unsigned n = widths[i];
            memset(dest, 0xaa, sizeof(dest));
            assert(nv_read_items(&s, (char *)dest + 1, n) == (int)n);
            assert(dest[0] == 0xaa && dest[n+1] == 0xaa);
            for (unsigned j = 1; j <= n; ++j)
                assert(dest[j] == value(pos++));
        }
        assert(nv_reader.copied + nv_reader.bypassed == pos);
        assert(nv_reader.direct && nv_reader.fills);
        assert(nv_read_items(&s, (char *)dest, s.size - pos + 1) < 0);
        nv_read_end();
        assert(!nv_reader.bytes && !nv_reader.requests);
    }
    deny = 1;
    nv_read_start();
    struct stream s = {0, 1000, 1000};
    assert(!nv_reader.bytes && nv_read_items(&s, (char *)dest, 12) == 12);
    assert(s.position == 12 && !nv_reader.requests);
    nv_read_end();
    return 0;
}
