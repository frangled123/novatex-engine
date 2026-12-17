/* SPDX-License-Identifier: GPL-2.0-or-later
   Include after ptexlib.h. Only the private reader and C controls use this. */
#ifndef NOVATEX_FMT_LEAVES_H
#define NOVATEX_FMT_LEAVES_H

#include <stdint.h>
#include <limits.h>
#include <string.h>

/* Decide once, before load_fmt_file changes any tables. */
static int nv_leaf_policy(const char *setting, int initializing, const char **reason)
{
    *reason = NULL;
    if (!setting || !strcmp(setting, "0"))
        return 0;
    if (strcmp(setting, "1"))
        *reason = "unknown-setting";
    else if (initializing)
        *reason = "initex";
#if defined(NO_DUMP_SHARE) || defined(WORDS_BIGENDIAN) || !defined(__linux__) || !defined(__x86_64__)
    else
        *reason = "unsupported-build";
#else
    else if (CHAR_BIT != 8 || sizeof(int) != 4 || sizeof(unsigned) != 4 ||
             UINT_MAX != UINT32_MAX || INT_MAX != INT32_MAX)
        *reason = "unsupported-abi";
#endif
    return *reason == NULL;
}

/* One logical span. Do not fetch bytes belonging to the next field.
   A positive short read can be followed by either data or a terminal error. */
static int nv_fmt_exact(gzFile stream, unsigned char *dst, int size, int count)
{
    unsigned left;
    if (size <= 0 || count < 0 || count > INT_MAX / size)
        return 0;
    left = (unsigned)(size * count);
    while (left) {
        int got = gzread(stream, dst, left);
        if (got <= 0 || (unsigned)got > left)
            return 0;
        dst += got;
        left -= (unsigned)got;
    }
    return 1;
}

static inline uint32_t nv_word(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

/* Bounds are checked for the complete fixed-width leaf before the first store.
   A two-word entry is two independently ordered integers, never a uint64_t. */
static int nv_decode_leaf(sa_tree_item *row, int type, const unsigned char *p, size_t length)
{
    if (type == 1 && length == LOWPART * 4u) {
        for (int i = 0; i < LOWPART; ++i, p += 4)
            row[i].uint_value = nv_word(p);
    } else if (type == 2 && length == LOWPART * 8u) {
        for (int i = 0; i < LOWPART; ++i, p += 8) {
            row[i].dump_uint.value_1 = nv_word(p);
            row[i].dump_uint.value_2 = nv_word(p + 4);
        }
    } else {
        return 0;
    }
    return 1;
}

static int nv_take_leaf(gzFile stream, sa_tree_item *row, int type)
{
    unsigned char raw[LOWPART * 8];
    if (type != 1 && type != 2)
        return 0;
    return nv_fmt_exact(stream, raw, 4, LOWPART * type) &&
           nv_decode_leaf(row, type, raw, (size_t)LOWPART * type * 4);
}
#endif
