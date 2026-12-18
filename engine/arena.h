/* SPDX-License-Identifier: GPL-2.0-or-later */
/* There is no mirror and no reverse map. A live parameter stack slot owns
   its ordinary list, plus a disposable end and length for constant-time pop. */
struct nv_range { int32_t tail, count; };
_Static_assert(sizeof(halfword) == 4 && sizeof(smemory_word) == 8 &&
               _Alignof(smemory_word) == 4 && offsetof(smemory_word, hhlh) == 0 &&
               offsetof(smemory_word, hhrh) == 4 && sizeof(struct nv_range) == 8 &&
               _Alignof(struct nv_range) == 4 && offsetof(struct nv_range, count) == 4 &&
               sup_param_size == 32767, "incompatible numbered arena");
extern struct nv_range *nv_live;
struct nv_range *nv_ranges(int32_t);
void nv_ranges_free(struct nv_range *);

#ifdef NVCP_AUDIT
extern int32_t nv_exact(const smemory_word *, size_t, int32_t, int32_t, int32_t);
#define NV_FIELDS(X) \
    X(calls) X(guarded) X(simple) X(templated) X(template_values) X(template_links) X(rewinds) \
    X(scanned) X(copies) X(groups) X(delimited) X(interior) X(linear) X(probed) \
    X(refused) X(published) X(reclaimed) X(recycled) X(peak) X(live_slots) X(attempted) X(reads) X(contiguous) \
    X(ordinary) X(parameters) X(substitutions) X(scan_take) X(main_take) X(execute) X(control)
struct nv_audit {
#define NV_DECLARE(field) uint64_t field;
    NV_FIELDS(NV_DECLARE)
#undef NV_DECLARE
};
extern struct nv_audit nv_data;
#define NV_ADD(field, delta) (nv_data.field += (delta))
#define NV_CHECK(expr) do { if (!(expr)) abort(); } while (0)
#else
#define NV_ADD(field, delta) ((void)0)
#define NV_CHECK(expr) ((void)0)
#endif
#define NV_INC(field) NV_ADD(field, 1)

/* Called after the ordinary stack-size guard. The caller cannot attach a
   record until the complete argument and its real param_stack slot exist. */
static inline void nv_publish(int slot, halfword head, struct nv_range span)
{
    if (!span.count) {
        NV_CHECK(!head);
        return;
    }
    NV_CHECK(!nv_live[slot].count && nv_exact(fixmem, (size_t)fix_mem_end+1,
                                              head, span.tail, span.count));
    nv_live[slot] = span;
#ifdef NVCP_AUDIT
    NV_INC(published);
    if (++nv_data.live_slots > nv_data.peak) nv_data.peak = nv_data.live_slots;
#endif
}

/* Lua tokens are allocated separately. The only consumers of param_stack
   borrow by number and never relink a live argument. This ends the borrow
   before making any cell visible to the free list again. */
static inline void nv_return(int slot)
{
    halfword head = param_stack[slot];
    if (nv_live && nv_live[slot].count) {
        struct nv_range span = nv_live[slot];
        nv_live[slot] = (struct nv_range){0, 0};
        NV_CHECK(nv_exact(fixmem, (size_t)fix_mem_end+1, head, span.tail, span.count));
        NV_INC(reclaimed);
        NV_ADD(recycled, span.count);
#ifdef NVCP_AUDIT
        --nv_data.live_slots;
#endif
        set_token_link(span.tail, avail);
        avail = head;
        dyn_used -= span.count;
    } else {
        flush_list(head);
    }
}
