/* SPDX-License-Identifier: GPL-2.0-or-later */
/* The format, scanner and Lua all address the same eight-byte cells by ID.
   Only a parameter slot owns a finished extent. Its internal links need not
   be contiguous. Never retain fixmem addresses across an allocation. */
#include "v3plan.h"
struct v31_extent { halfword tail; int count; };
extern struct v31_extent *v31_slots;
extern int v31_level;
extern size_t v31_capacity;
void v31_start(void);

#ifdef NVCP_AUDIT
#define V31_STORE(X) X(calls) X(guard) X(fresh) X(recycled) X(pushed) X(popped) \
    X(owned) X(released) X(blocks) X(adjacent) X(grows) X(reserves) X(reserve_failed) \
    X(logical) X(physical) X(slot_bytes) X(peak_slots) X(high_id)
struct v31_stats {
#define V31_FIELD(k) uint64_t k;
    V31_STORE(V31_FIELD)
#undef V31_FIELD
};
extern struct v31_stats v31_c;
#define V31(k,n) (v31_c.k += (n))
#else
#define V31(k,n) ((void)0)
#endif

/* Reserve physical capacity geometrically while TeX and status.fix_mem_max
   retain the exact old logical growth sequence. The original caller zeros
   just the logical extension. A failed reserve leaves the old base valid. */
static inline smemory_word *v31_grow(size_t required)
{
    V31(grows, 1);
    if (required <= v31_capacity) return fixmem;
    size_t spare = required / 2;
    if (spare > 1048576) spare = 1048576;
    if (required > SIZE_MAX / sizeof(*fixmem) - spare) return NULL;
    smemory_word *base = realloc(fixmem, (required + spare) * sizeof(*base));
    if (base) {
        v31_capacity = required + spare;
        V31(reserves, 1);
    } else {
        V31(reserve_failed, 1);
        base = realloc(fixmem, required * sizeof(*base));
        if (base) v31_capacity = required;
    }
    return base;
}

/* Consume the original avail order, then the virgin suffix. Never reserve
   visible IDs beyond the value being committed, even on an error path. */
static inline halfword v31_append(halfword tail, halfword value)
{
    halfword id = avail;
    if (id) {
        avail = token_link(id);
        ++dyn_used;
        V31(recycled, 1);
    } else {
        if (fix_mem_end < fix_mem_max) {
            id = ++fix_mem_end;
            ++dyn_used;
        } else id = get_avail();
        V31(fresh, 1);
    }
    V31(adjacent, id == tail + 1);
    set_token_link(tail, id);
    set_token_info(id, value);
    set_token_link(id, null);
    return id;
}

static inline void v31_install(int slot, halfword head, struct v31_extent span)
{
    NV_CHECK(slot >= 0 && slot < param_size && !v31_slots[slot].count);
    NV_CHECK(span.count >= 0 && (span.count ?
        nv_exact(fixmem, (size_t)fix_mem_end + 1, head, span.tail, span.count) : !head));
    param_stack[slot] = head;
    v31_slots[slot] = span;
    if (span.count) {
        V31(pushed, 1);
        V31(owned, span.count);
#ifdef NVCP_AUDIT
        uint64_t live = v31_c.pushed - v31_c.popped;
        if (live > v31_c.peak_slots) v31_c.peak_slots = live;
#endif
    }
}

/* Unpublish before linking the whole extent back onto the allocator.
   An empty or unregistered slot belongs to the original stack machinery. */
static inline void v31_pop(int slot)
{
    struct v31_extent span = v31_slots[slot];
    halfword head = param_stack[slot];
    NV_CHECK(nv_exact(fixmem, (size_t)fix_mem_end + 1, head, span.tail, span.count));
    v31_slots[slot] = (struct v31_extent){0};
    set_token_link(span.tail, avail);
    avail = head;
    dyn_used -= span.count;
    V31(popped, 1);
    V31(released, span.count);
}

#ifdef V31_OWNER
#include "v3execute.h"
struct v31_extent *v31_slots;
int v31_level;
size_t v31_capacity;
#ifdef NVCP_AUDIT
struct v31_stats v31_c;
#endif

static void v31_finish(void)
{
    v31_close_run();
    v31_close_plans();
#ifdef NVCP_AUDIT
    v31_c.logical = ((size_t)fix_mem_max + 1) * sizeof(*fixmem);
    v31_c.physical = v31_capacity ? v31_capacity * sizeof(*fixmem) : v31_c.logical + sizeof(*fixmem);
    v31_c.high_id = fix_mem_end;
    v31_c.slot_bytes = (size_t)param_size * sizeof(*v31_slots);
    fprintf(stderr, "\nNVSTORE level=%d", v31_level);
#define V31_PRINT(k) fprintf(stderr, " " #k "=%llu", (unsigned long long)v31_c.k);
    V31_STORE(V31_PRINT)
#undef V31_PRINT
    fputc('\n', stderr);
#endif
    free(v31_slots);
    v31_slots = NULL;
    v31_level = 0;
}

void v31_start(void)
{
    const char *request = getenv("NOVATEX_V3");
    if (!request || !strcmp(request, "0")) return;
    int level = !strcmp(request, "store") ? 1 : !strcmp(request, "plan") ? 2 :
                !strcmp(request, "run") ? 3 : 0;
    if (!level || ini_version || ready_already || nv_live || nv_fused ||
        getenv("NOVATEX_CHECKPOINT_FD") || getenv("NOVATEX_STREAM")) {
        fputs("NovaTeX v3 fallback unsupported-mode-or-owner\n", stderr);
        return;
    }
    v31_slots = calloc((size_t)param_size, sizeof(*v31_slots));
    if (!v31_slots || atexit(v31_finish)) {
        free(v31_slots);
        v31_slots = NULL;
        fputs("NovaTeX v3 fallback no-slot-table\n", stderr);
        return;
    }
    if (level >= 2 && !(v31_shapes = calloc(V31_BUCKETS, sizeof(*v31_shapes)))) {
        fputs("NovaTeX v3 fallback no-plan-table\n", stderr);
        level = 1;
    }
    v31_level = level;
}
#endif
