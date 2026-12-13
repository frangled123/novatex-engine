/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Read path only. No saved state and no change to the format on disk. */
#include <stdint.h>

static int nv_format_enabled;
static unsigned long long nv_items4, nv_items8, nv_other;

static void nv_format_start(void)
{
    const char *setting = getenv("NOVATEX_FORMAT");
    nv_format_enabled = 0;
    nv_items4 = nv_items8 = nv_other = 0;
    if (!setting || !strcmp(setting, "0"))
        return;
    if (strcmp(setting, "1")) {
        fprintf(stderr, "\nNovaTeX format off: unknown setting\n");
        return;
    }
#if !defined(WORDS_BIGENDIAN) && !defined(NO_DUMP_SHARE) && (defined(__GNUC__) || defined(__clang__))
    nv_format_enabled = 1;
#else
    fprintf(stderr, "\nNovaTeX format off: unsupported target\n");
#endif
}

#if !defined(WORDS_BIGENDIAN) && !defined(NO_DUMP_SHARE)
static int nv_format_swap(char *p, int nitems, int width)
{
#if defined(__GNUC__) || defined(__clang__)
    /* The destination can be unaligned or typed as a noninteger object. */
    if (width == 4 && nitems > 0) {
        nv_items4 += (unsigned)nitems;
        while (nitems--) {
            uint32_t x;
            memcpy(&x, p, sizeof(x));
            x = __builtin_bswap32(x);
            memcpy(p, &x, sizeof(x));
            p += sizeof(x);
        }
        return 1;
    }
    if (width == 8 && nitems > 0) {
        nv_items8 += (unsigned)nitems;
        while (nitems--) {
            uint64_t x;
            memcpy(&x, p, sizeof(x));
            x = __builtin_bswap64(x);
            memcpy(p, &x, sizeof(x));
            p += sizeof(x);
        }
        return 1;
    }
#endif
    ++nv_other;
    return 0; /* Delegate all other widths to swap_items. */
}
#endif

static void nv_format_end(void)
{
    if (nv_format_enabled) {
        fprintf(stderr, "\nNOVATEX_FORMAT_V1 %llu %llu %llu\n", nv_items4, nv_items8, nv_other);
        nv_format_enabled = 0;
    }
}
