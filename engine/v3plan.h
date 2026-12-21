/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Definition-local, immutable shapes. There is no reference from a plan
   to an eqtb meaning, Lua object, allocated pointer or private token copy. */
enum { V31_BUCKETS = 4096, V31_LIMIT = 128, V31_OPS = 8 };
enum { V31_COLD, V31_REJECTED, V31_READY };
enum { V31_TEXT = 1, V31_GROUP, V31_SLOT, V31_CS, V31_OTHER };
struct v31_op {
    halfword start;
    unsigned char kind, length;
};
struct v31_shape {
    halfword ref, first, pattern, end;
    unsigned short delimited;
    unsigned char state, arity, prefix, used;
    struct v31_op op[V31_OPS];
};
extern struct v31_shape *v31_shapes;

#ifdef NVCP_AUDIT
#include <time.h>
#define V31_PLAN(X) X(cold) X(hits) X(built) X(rejected) X(negative) X(evicted) \
    X(invalidated) X(stale) X(simple) X(zero) X(general) X(protected_defs) \
    X(pattern_words) X(body_words) X(segments) X(partial) X(plain) X(control) \
    X(brace) X(slot) X(unusual) X(cpu_ticks) X(ticks_per_sec) X(table_bytes)
struct v31_profile {
#define V31_FIELD(k) uint64_t k;
    V31_PLAN(V31_FIELD)
#undef V31_FIELD
};
extern struct v31_profile v31_p;
#define V31P(k,n) (v31_p.k += (n))
#else
#define V31P(k,n) ((void)0)
#endif

static inline struct v31_shape *v31_bucket(halfword ref)
{
    return v31_shapes + ((unsigned)ref & (V31_BUCKETS-1));
}

/* The final reference release calls flush_list before publishing the free
   chain. Mapping by definition (not its name) keeps aliases and saved meanings
   independent. Clear even a negative or single-touch entry on reuse. */
static inline void v31_forget(halfword ref)
{
    if (v31_shapes && ref) {
        struct v31_shape *s = v31_bucket(ref);
        if (s->ref == ref) {
            s->ref = null;
            V31P(invalidated, 1);
        }
    }
}

#ifdef V31_OWNER
struct v31_shape *v31_shapes;
#ifdef NVCP_AUDIT
struct v31_profile v31_p;
#endif

static inline int v31_class(halfword t)
{
    if (t >= cs_token_flag) return V31_CS;
    int cmd = token_cmd(t);
    if (cmd == out_param_cmd) return V31_SLOT;
    if (cmd == left_brace_cmd || cmd == right_brace_cmd) return V31_GROUP;
    if (cmd == tab_mark_cmd || t < right_brace_limit) return V31_OTHER;
    return V31_TEXT;
}

/* Template recognition is all-or-nothing. Body classification is a bounded
   prefix of maximal contiguous runs. The suffix always has a live decoder. */
static int v31_compile(struct v31_shape *s)
{
    halfword i = s->first;
    if (!i) return 0;
    if (token_info(i) == protected_token) {
        V31P(protected_defs, 1);
        i = token_link(i);
    }
    s->pattern = i;
    s->arity = s->prefix = s->used = s->delimited = 0;
    int budget = V31_LIMIT;
    for (;;) {
        if (!i || !budget--) return 0;
        V31P(pattern_words, 1);
        halfword t = token_info(i);
        if (t == end_match_token) break;
        if (t >= match_token && t < end_match_token) {
            if (++s->arity > 9) return 0;
        } else if (!s->arity) s->prefix++;
        else s->delimited |= 1u << (s->arity-1);
        i = token_link(i);
    }
    s->end = i;
    i = token_link(i);
    while (i && budget && s->used < V31_OPS) {
        struct v31_op *op = &s->op[s->used++];
        op->start = i;
        op->kind = v31_class(token_info(i));
        op->length = 0;
        V31P(segments, 1);
        do {
            op->length++;
            --budget;
            i = token_link(i);
        } while (i && budget && i == op->start + op->length && v31_class(token_info(i)) == op->kind);
        V31P(body_words, op->length);
#ifdef NVCP_AUDIT
        switch (op->kind) {
        case V31_TEXT: V31P(plain, op->length); break;
        case V31_CS: V31P(control, op->length); break;
        case V31_GROUP: V31P(brace, op->length); break;
        case V31_SLOT: V31P(slot, op->length); break;
        default: V31P(unusual, op->length); break;
        }
#endif
    }
    V31P(partial, i != null);
    return 1;
}

/* No slot pointer may be carried past a call that can run TeX again. */
static inline const struct v31_shape *v31_plan(halfword ref)
{
    struct v31_shape *s = v31_bucket(ref);
    halfword first = token_link(ref);
    if (s->ref != ref || s->first != first) {
        if (s->ref && s->ref != ref) V31P(evicted, 1);
        if (s->ref == ref) V31P(stale, 1);
        s->ref = ref;
        s->first = first;
        s->state = V31_COLD;
        V31P(cold, 1);
        return NULL;
    }
    if (s->state == V31_READY) {
        V31P(hits, 1);
        return s;
    }
    if (s->state == V31_REJECTED) {
        V31P(negative, 1);
        return NULL;
    }
#ifdef NVCP_AUDIT
    clock_t before = clock();
#endif
    int ok = v31_compile(s);
    V31P(cpu_ticks, (clock() - before));
    if (!ok) {
        V31P(rejected, 1);
        s->state = V31_REJECTED;
        return NULL;
    }
    s->state = V31_READY;
    V31P(built, 1);
    return s;
}

static void v31_close_plans(void)
{
    if (!v31_shapes) return;
#ifdef NVCP_AUDIT
    v31_p.ticks_per_sec = CLOCKS_PER_SEC;
    v31_p.table_bytes = V31_BUCKETS * sizeof(*v31_shapes);
    fputs("\nNVPLAN", stderr);
#define V31_PRINT(k) fprintf(stderr, " " #k "=%llu", (unsigned long long)v31_p.k);
    V31_PLAN(V31_PRINT)
#undef V31_PRINT
    fputc('\n', stderr);
#endif
    free(v31_shapes);
    v31_shapes = NULL;
}
#endif
