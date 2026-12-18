/* SPDX-License-Identifier: GPL-2.0-or-later */
/* No address into the resizable TeX arena is retained. The segment array and
   reverse table have a fixed lifetime, including in a restored child. */
#define FT_SLOTS 4096u
#define FT_DEPTH 4096u
#define FT_WIDTH 96u
struct ft_word { int32_t value, number; };
struct ft_segment {
    uint32_t generation;
    int32_t owner;
    uint16_t body, repeated;
    uint32_t len;
    struct ft_word words[FT_WIDTH];
};
_Static_assert(out_param_token == 0x0a00000 && offsetof(struct ft_segment, repeated) == 10 &&
               sizeof(struct ft_word) == 8 && offsetof(struct ft_word, number) == 4 &&
               _Alignof(smemory_word) == 4 && _Alignof(struct ft_segment) == 4 &&
               offsetof(struct ft_segment, body) == 8 && offsetof(struct ft_segment, words) == 16 &&
               sizeof(struct ft_segment) == 784 && sizeof(*cp_reverse) == 2, "frame ABI");

struct ft_cursor { uint32_t generation, at; };
struct ft_hint { int32_t owner, first; int declined; };
#define FT_COUNTS(X) \
    X(calls) X(arguments) X(cold) X(reuse) X(install) X(rejected) X(suppressed) \
    X(guarded) X(lost) X(barriers) X(retire) X(template_values) X(template_links) \
    X(rescans) X(scanned) X(copies) X(allocations) X(released) X(parameter_frames) \
    X(list_reads) X(requests) X(hits) X(expansion) X(execution) \
    X(template_hits) X(arg_install) X(arg_reject) X(shared) X(groups) X(interiors) X(group_reads) \
    X(direct) X(substitute) X(scan_direct) X(simple) X(delivered) X(main_direct)
struct ft_state {
    int scan, dispatch;
    halfword ids[FT_WIDTH], values[FT_WIDTH];
    struct ft_cursor inputs[FT_DEPTH];
    struct ft_hint hints[FT_SLOTS];
#ifdef NVCP_AUDIT
#define FT_FIELD(k) uint64_t k;
    FT_COUNTS(FT_FIELD)
#undef FT_FIELD
    int observe;
#endif
};
extern struct ft_state ft;
uint32_t ft_install(void *, const smemory_word *, size_t, int32_t, int32_t, int32_t);
#ifdef NVCP_AUDIT
#define FT_COUNT(k) (++ft.k)
#else
#define FT_COUNT(k) ((void)0)
#endif

static inline const struct ft_segment *ft_view(unsigned slot)
{
    return (const struct ft_segment *)(cp_reverse + (1u << 20)) + slot;
}

/* Each macro_call keeps this ticket locally while its arguments are being
   scanned. Recursive calls can mutate or evict the segment before entry. */
static inline struct ft_cursor ft_prepare(int32_t owner, int32_t first)
{
    struct ft_cursor ticket = {0, 0};
    unsigned slot = (unsigned) owner & (FT_SLOTS - 1);
    const struct ft_segment *seg;
    struct ft_hint *hint;
    FT_COUNT(calls);
#ifdef NVCP_AUDIT
    if (ft.observe) {
        FT_COUNT(guarded);
        return ticket;
    }
#endif
    if (owner <= 0 || first <= 0 || lua_active || (unsigned) input_ptr >= FT_DEPTH) {
        FT_COUNT(guarded);
        return ticket;
    }
    seg = ft_view(slot);
    if (seg->generation && seg->owner == owner && seg->words[0].number == first) {
        FT_COUNT(reuse);
        ticket.generation = seg->generation;
        return ticket;
    }
    hint = &ft.hints[slot];
    if (hint->owner != owner || hint->first != first) {
        *hint = (struct ft_hint){owner, first, 0};
        FT_COUNT(cold);
    } else if (hint->declined) {
        FT_COUNT(suppressed);
    } else {
        FT_COUNT(install);
        ticket.generation = ft_install(cp_reverse, fixmem, (size_t)fix_mem_end + 1,
                                       owner, first, end_match_token);
        if (!ticket.generation) {
            hint->declined = 1;
            FT_COUNT(rejected);
        }
    }
    return ticket;
}

static inline void ft_enter(struct ft_cursor ticket)
{
    if ((unsigned)input_ptr < FT_DEPTH) {
        if (ticket.generation) {
            const struct ft_segment *seg = ft_view((unsigned)istart & (FT_SLOTS - 1));
            ticket.at = seg->body;
        }
        ft.inputs[input_ptr] = ticket;
    }
}

/* The live token number and generation are checked even after a callback.
   A miss leaves iloc untouched so the ordinary fetch can still use it. */
static inline const struct ft_segment *ft_current(void)
{
    struct ft_cursor *cursor;
    const struct ft_segment *seg;
    if ((unsigned)input_ptr >= FT_DEPTH)
        return NULL;
    cursor = &ft.inputs[input_ptr];
    if (!cursor->generation)
        return NULL;
    int32_t owner = token_type == macro ? istart : -istart;
    seg = ft_view((unsigned)owner & (FT_SLOTS - 1));
    if (seg->generation == cursor->generation && !lua_active && seg->owner == owner &&
        cursor->at < seg->len && seg->words[cursor->at].number == iloc)
        return seg;
    cursor->generation = 0;
    FT_COUNT(lost);
    return NULL;
}

static inline int ft_next(smemory_word *out)
{
    const struct ft_segment *seg;
    unsigned at;
    FT_COUNT(requests);
    seg = ft_current();
    if (!seg)
        return 0;
    at = ft.inputs[input_ptr].at++;
    out->hhlh = seg->words[at].value;
    out->hhrh = at + 1 < seg->len ? seg->words[at + 1].number : null;
    FT_COUNT(hits);
    return 1;
}
