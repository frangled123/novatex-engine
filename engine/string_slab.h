/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included in the pinned stringpool.c. Only the strings loaded by undump
   belong to this allocation. A slot can be flushed and reused at any time.
   Never infer ownership from str_ptr, init_str_ptr or the slot number. */
#include <stdint.h>
#include <time.h>

static struct {
    unsigned char *base;
    size_t capacity, used;
    unsigned live;
} nv_strings;

static int nv_slab_begin(unsigned count)
{
    const char *mode = getenv("NOVATEX_POOL");
    if (!mode || !strcmp(mode, "0")) return 0;
    const char *why = "unsupported-mode";
    if (strcmp(mode, "1")) goto fallback;
    why = "layout-disabled";
    if (!nv_bulk25) goto fallback;
    why = "busy";
    if (nv_strings.base) goto fallback;
    /* The bound comes from the very same verified, native-order stream. */
    if (count != NV_POOL_SLOTS || NV_POOL_BYTES == 0) nv_bulk_corrupt25();
    nv_strings.base = xmalloc(NV_POOL_BYTES);
    nv_strings.capacity = NV_POOL_BYTES;
    nv_strings.used = nv_strings.live = 0;
    return 1;
  fallback:
    fprintf(stderr, "NovaTeX pool fallback %s\n", why);
    return 0;
}

static unsigned char *nv_slab_string(unsigned len)
{
    /* Match xmallocarray(unsigned char, len+1), including the extra byte. */
    size_t bytes = (size_t)len + 2;
    if (!nv_strings.base || bytes < len || nv_strings.used > nv_strings.capacity ||
        bytes > nv_strings.capacity - nv_strings.used || nv_strings.live >= NV_POOL_LIVE)
        nv_bulk_corrupt25();
    unsigned char *start = nv_strings.base + nv_strings.used;
    nv_strings.used += bytes;
    nv_strings.live++;
    return start;
}

static void nv_slab_check(void)
{
    if (nv_strings.used != nv_strings.capacity || nv_strings.live != NV_POOL_LIVE)
        nv_bulk_corrupt25();
}

static void nv_release_string(unsigned char **slot)
{
    if (nv_strings.base &&
        (uintptr_t)*slot - (uintptr_t)nv_strings.base < nv_strings.capacity) {
        if (!nv_strings.live) nv_bulk_corrupt25();
        *slot = NULL;
        if (!--nv_strings.live) {
            xfree(nv_strings.base);
            nv_strings.used = nv_strings.capacity = 0;
        }
    } else {
        xfree(*slot);
    }
}

#ifdef NVCP_AUDIT
static long long nv_pool_clock(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) nv_bulk_corrupt25();
    return 1000000000LL * t.tv_sec + t.tv_nsec;
}
#endif
