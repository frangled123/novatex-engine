/* SPDX-License-Identifier: GPL-2.0-or-later */
/* C owns the calloc allocation between Rust calls. An iterator holds
   indices, never a pointer into mutable Rust storage or the token arena. */
#define CP_FRAMES 4096u
#define CP_SLOTS 4096u
#define CP_WIDTH 96u

struct cp_cell {
    int32_t pos;
    smemory_word data;
};
struct cp_body {
    uint32_t epoch;
    int32_t owner;
    uint32_t len;
    struct cp_cell cells[CP_WIDTH];
};
_Static_assert(sizeof(struct cp_cell) == 12 && offsetof(struct cp_cell, data) == 4 &&
               sizeof(struct cp_body) == 1164 && offsetof(struct cp_body, cells) == 12,
               "contiguous body layout");
struct cp_frame { uint32_t epoch, at; };
struct cp_history { int32_t owner, begin; int rejected; };
struct cp_state {
    struct cp_frame frames[CP_FRAMES];
    struct cp_history recent[CP_SLOTS];
#ifdef NVCP_AUDIT
    uint64_t calls, reused, requests, first_use, suppressed, continued, runs, lost, limit;
#endif
};
extern struct cp_state cp_run;
uint32_t cp_run_install(void *, const smemory_word *, size_t, int32_t, int32_t);

#ifdef NVCP_AUDIT
#define CP_TICK(k) (++cp_run.k)
#else
#define CP_TICK(k) ((void)0)
#endif

static inline const struct cp_body *cp_view(unsigned slot)
{
    const unsigned char *base = (const unsigned char *)cp_reverse;
    return (const struct cp_body *)(base + sizeof(uint64_t) * (1u << 20) +
                                    sizeof(struct cp_body) * slot);
}

static inline void cp_enter(int32_t owner, int32_t pos)
{
    unsigned slot = (unsigned)owner & (CP_SLOTS - 1);
    const struct cp_body *b;
    struct cp_history *h;
    struct cp_frame *f;
    if ((unsigned)input_ptr >= CP_FRAMES) {
        CP_TICK(limit);
        return;
    }
    f = &cp_run.frames[input_ptr];
    f->epoch = f->at = 0;
    if (lua_active || pos <= 0 || owner <= 0)
        return;
    CP_TICK(calls);
    b = cp_view(slot);
    if (b->epoch && b->owner == owner && b->cells[0].pos == pos) {
        CP_TICK(reused);
        f->epoch = b->epoch;
        return;
    }
    /* A hint only controls admission. Even a recycled address cannot
       authorize a read. A new body must be rebuilt from the live chain. */
    h = &cp_run.recent[slot];
    if (h->owner != owner || h->begin != pos) {
        h->owner = owner;
        h->begin = pos;
        h->rejected = 0;
        CP_TICK(first_use);
        return;
    }
    if (h->rejected) {
        CP_TICK(suppressed);
        return;
    }
    f->epoch = cp_run_install(cp_reverse, fixmem, (size_t)fix_mem_end + 1, owner, pos);
    h->rejected = !f->epoch;
}

static inline int cp_next(int32_t owner, int32_t pos, smemory_word *out)
{
    struct cp_frame *f;
    const struct cp_body *b;
    unsigned i;
    CP_TICK(requests);
    if ((unsigned)input_ptr >= CP_FRAMES)
        return 0;
    f = &cp_run.frames[input_ptr];
    if (!f->epoch)
        return 0;
    b = cp_view((unsigned)owner & (CP_SLOTS - 1));
    i = f->at;
    if (lua_active || b->epoch != f->epoch || b->owner != owner ||
        i >= CP_WIDTH || i >= b->len || b->cells[i].pos != pos) {
        f->epoch = 0;
        CP_TICK(lost);
        return 0;
    }
    *out = b->cells[i].data;
    f->at = i + 1;
    if (i) CP_TICK(continued);
    if (i == 1) CP_TICK(runs);
    return 1;
}
#undef CP_TICK
