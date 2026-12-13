/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Private to one invocation of the original line breaker. No stored node
   address is used to index memory. Widths and attributes always stay live. */
#include <time.h>
enum { nv_limit = 256 };
struct nv_item {
    halfword index, following;
    int kind;
};
struct nv_view {
    unsigned length, cursor;
    struct nv_item item[nv_limit];
};

static int nv_enabled;
static unsigned long long nv_paragraphs, nv_scans, nv_copied, nv_served;
static unsigned long long nv_linked, nv_invalid, nv_copy_ns;
static int nv_clock_failed;

static void nv_report(void)
{
    fprintf(stderr, "\nNOVATEX_NODES_V1 %llu %llu %llu %llu %llu %llu %llu\n",
            nv_paragraphs, nv_scans, nv_copied, nv_served, nv_linked,
            nv_invalid, nv_clock_failed ? 0 : nv_copy_ns);
}

void nv_nodes_init(void)
{
    const char *setting = getenv("NOVATEX_NODES");
    if (setting && !strcmp(setting, "1")) {
        if (!atexit(nv_report))
            nv_enabled = 1;
        else
            fprintf(stderr, "\nNovaTeX nodes off: no exit handler\n");
    } else if (setting && strcmp(setting, "0")) {
        fprintf(stderr, "\nNovaTeX nodes off: unknown setting\n");
    }
}

/* Called only after callbacks, including when a second pass is needed.
   Never retain a pre-filter list. A longer tail stays on the linked path. */
static void nv_build(struct nv_view *view, halfword p)
{
    struct timespec a, b;
    int started = clock_gettime(CLOCK_MONOTONIC, &a) == 0;
    view->length = view->cursor = 0;
    while (p != null && view->length < nv_limit) {
        struct nv_item *item = &view->item[view->length++];
        item->index = p;
        item->kind = type(p);
        item->following = vlink(p);
        p = item->following;
    }
    ++nv_scans;
    nv_copied += view->length;
    if (started && clock_gettime(CLOCK_MONOTONIC, &b) == 0)
        nv_copy_ns += (b.tv_sec - a.tv_sec) * 1000000000LL + (b.tv_nsec - a.tv_nsec);
    else
        nv_clock_failed = 1;
}

static const struct nv_item *nv_current(struct nv_view *view, halfword p)
{
    if (view->cursor < view->length) {
        const struct nv_item *item = &view->item[view->cursor];
        if (p == item->index && type(p) == item->kind && vlink(p) == item->following)
            return item;
        /* Unexpected traversal or in-place change. Abandon this pass. */
        view->length = 0;
        ++nv_invalid;
    }
    return NULL;
}

static int nv_kind(struct nv_view *view, halfword p)
{
    const struct nv_item *item = nv_current(view, p);
    return item ? item->kind : type(p);
}

static halfword nv_next(struct nv_view *view, halfword p)
{
    const struct nv_item *item = nv_current(view, p);
    if (item) {
        ++view->cursor;
        ++nv_served;
        return item->following;
    }
    ++nv_linked;
    return vlink(p);
}
