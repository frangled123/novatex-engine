/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Borrow only the remaining homogeneous 4-byte words of a checked run.
   All values, including occupancy flags, come from the immutable image.
   The window cannot span a change of shape or a second decoder. */
#include <stdint.h>
typedef struct {
    const unsigned char *base;
    uint32_t used, words;
} nv_window25;
extern int nv_bulk25;
nv_window25 nv_window_open25(void);
void nv_window_end25(nv_window25 w);
void nv_bulk_corrupt25(void);

static inline const unsigned char *nv_part25(nv_window25 *w, unsigned count)
{
    if (!count || w->used > w->words || count > w->words - w->used)
        nv_bulk_corrupt25();
    const unsigned char *p = w->base + 4u*w->used;
    w->used += count;
    return p;
}

#ifdef NV_LAYOUT_OWNER
int nv_bulk25;
#ifdef NVCP_AUDIT
static unsigned nv_tables25, nv_words25;
#endif

static int nv_select25(int fd, int callback)
{
    nv_bulk25 = 0;
    const char *setting = getenv("NOVATEX_BULK");
    int requested = setting && !strcmp(setting, "1");
    if (setting && !requested && strcmp(setting, "0"))
        fputs("NovaTeX bulk fallback unsupported-mode\n", stderr);
    if (!nv_layout_open(fd, callback)) {
        const char *n = getenv("NOVATEX_LAYOUT");
        if (requested && (!n || !strcmp(n, "0")))
            fputs("NovaTeX bulk fallback layout-disabled\n", stderr);
        return 0;
    }
    if (requested) {
        if (sizeof(boolean) != 4 || HIGHPART != 128 || MIDPART != 128)
            fputs("NovaTeX bulk fallback abi\n", stderr);
        else nv_bulk25 = 1;
    }
#ifdef NVCP_AUDIT
    nv_tables25 = nv_words25 = 0;
#endif
    return 1;
}

void nv_bulk_corrupt25(void)
{
    nv_bad_format("bulk-bounds");
    abort();
}

nv_window25 nv_window_open25(void)
{
    if (!nv_layout_active || !nv_bulk25 || nv_run >= NV_RUNS || !nv_left ||
        nv_runs24[0][nv_run] != ((4u<<24)|1u) ||
        nv_offset > NV_NATIVE || nv_left > (NV_NATIVE - nv_offset) / 4u)
        nv_bad_format("bulk-shape");
    return (nv_window25){nv_native24 + nv_offset, 0, nv_left};
}

void nv_window_end25(nv_window25 w)
{
    if (!nv_bulk25 || w.words != nv_left || !w.used || w.used > w.words ||
        w.base != nv_layout_take(4, 1, w.used))
        nv_bad_format("bulk-commit");
#ifdef NVCP_AUDIT
    nv_tables25++;
    nv_words25 += w.used;
#endif
}

static void nv_finish25(void)
{
    nv_layout_close();
#ifdef NVCP_AUDIT
    if (nv_bulk25) fprintf(stderr, "\nNVBULK %u %u\n", nv_tables25, nv_words25);
#endif
    nv_bulk25 = 0;
}
#endif
