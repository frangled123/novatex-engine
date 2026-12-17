/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included by expand.c. See LuaTeX macro_call and get_next_tokenlist. */
#include "context.h"

struct nv2_cell { int32_t pos, value, next; };
struct nv2_plan {
    int32_t owner;
    uint32_t len, body, argc;
    int32_t delim[9];
    struct nv2_cell cells[64];
};
struct nv2_arg { uint32_t start, len, strip; };
struct nv2_batch {
    uint32_t len;
    struct nv2_arg args[9];
    struct nv2_cell cells[96];
};
_Static_assert(sizeof(smemory_word) == 8 && offsetof(smemory_word, hhlh) == 0 &&
               sizeof(halfword) == 4 && sizeof(struct nv2_plan) == 820 &&
               sizeof(struct nv2_batch) == 1264, "wrong token ABI");
int32_t nv2_compile(uint32_t, const smemory_word *, size_t, int32_t, struct nv2_plan *);
int32_t nv2_scan(uint32_t, const smemory_word *, size_t, int32_t,
                 const struct nv2_plan *, struct nv2_batch *);

#define NV2_BUCKETS 4096u
struct nv2_table {
    struct nv2_plan plans[NV2_BUCKETS];
    uint32_t cursors[NV2_BUCKETS];
    int32_t names[hash_prime];
};
int nv2_c;
int32_t *nv2_names;
static struct nv2_table *nv2_table;
#ifdef NV2_AUDIT
unsigned long nv2_counts[16];
static int nv2_compare;
#endif

static void nv2_macro_close(void)
{
#ifdef NV2_AUDIT
    fprintf(stderr, "\nNV2 C");
    for (unsigned i = 0; i < 16; i++) fprintf(stderr, " %lu", nv2_counts[i]);
    fputc('\n', stderr);
#endif
    nv2_c = 0;
    if (!nv2_lease) free(nv2_table);
    nv2_table = NULL;
    nv2_names = NULL;
}

void nv2_macro_open(void)
{
    if (!nv2_enabled("NOVATEX_V2_C")) return;
    if (ini_version || ready_already) goto decline;
    if (nv2_lease) {
        const struct nv2_request req = { NV_PLANS, sizeof(*nv2_table), 1 };
        if (nv2_reserve(&nv2_job, nv2_lease, &req, 1)) goto decline;
        nv2_table = nv2_job.slots[NV_PLANS].data;
    } else {
        nv2_table = calloc(1, sizeof(*nv2_table));
        if (!nv2_table) goto decline;
    }
    if (atexit(nv2_macro_close)) {
        if (!nv2_lease) free(nv2_table);
        goto decline;
    }
    nv2_names = nv2_table->names;
    nv2_c = 1;
#ifdef NV2_AUDIT
    nv2_compare = nv2_enabled("NV2_COMPARE");
#endif
    return;
decline:
    fputs("NovaTeX V2 fallback C lifecycle-or-budget\n", stderr);
}

/* A resumed or recursive input can lose the sequential cursor. A stale
   cursor is only a miss. Read the actual list before using any cached cell. */
int nv2_fetch(int32_t owner, int32_t pos, int32_t *value, int32_t *next)
{
    unsigned slot = (unsigned)owner % NV2_BUCKETS;
    struct nv2_plan *plan = &nv2_table->plans[slot];
    unsigned i = nv2_table->cursors[slot];
    if (plan->owner == owner && i < plan->len) {
        const struct nv2_cell *cell = &plan->cells[i];
        if (cell->pos == pos && cell->value == token_info(pos) && cell->next == token_link(pos)) {
            *value = cell->value;
            *next = cell->next;
            nv2_table->cursors[slot]++;
            NV2_COUNT(7);
            return 1;
        }
    }
    NV2_COUNT(11);
    return 0;
}

static int nv2_header(const struct nv2_plan *plan, halfword owner)
{
    if (owner != plan->owner || token_link(owner) != plan->cells[0].pos) return 0;
    for (unsigned i = 0; i < plan->body; i++) {
        const struct nv2_cell *c = &plan->cells[i];
        if (token_info(c->pos) != c->value || token_link(c->pos) != c->next) return 0;
    }
    return 1;
}

static int nv2_safe_args(const struct nv2_batch *b)
{
    if (fix_mem_max - fix_mem_end <= b->len) return 0;
    for (unsigned i = 0; i < b->len; i++) {
        int t = b->cells[i].value;
        if (t == par_token) return 0;
        if (t >= cs_token_flag) {
            int cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top) return 0;
            int cmd = eq_type(cs);
            if (cmd >= outer_call_cmd || cmd == tab_mark_cmd || cmd == car_ret_cmd) return 0;
        }
    }
    return 1;
}

/* Preserve the exact upstream allocation and release order, including
   stripped braces. Lua can see token identifiers. No callback is required. */
static void nv2_bind(const struct nv2_batch *b, unsigned argc)
{
    scanner_status = matching;
    long_state = eq_type(cur_cs);
    no_new_control_sequence = true;
    for (unsigned j = 0; j < argc; j++) {
        const struct nv2_arg *a = &b->args[j];
        halfword p = temp_token_head, q, before = null;
        set_token_link(p, null);
        for (unsigned i = 0; i < a->len; i++) {
            before = p;
            fast_store_new_token(b->cells[a->start + i].value);
        }
        if (a->strip) {
            set_token_link(before, null);
            free_avail(p);
            p = token_link(temp_token_head);
            pstack[j] = token_link(p);
            free_avail(p);
        } else {
            pstack[j] = token_link(temp_token_head);
        }
    }
    const struct nv2_cell *last = &b->cells[b->len - 1];
    iloc = last->next;
    cur_tok = last->value;
    cur_cs = cur_tok >= cs_token_flag ? cur_tok - cs_token_flag : 0;
    cur_cmd = cur_cs ? eq_type(cur_cs) : token_cmd(cur_tok);
    cur_chr = cur_cs ? equiv(cur_cs) : token_chr(cur_tok);
}

struct nv2_attempt {
    struct nv2_batch batch;
#ifdef NV2_AUDIT
    unsigned check, seen;
    int depth, target;
#endif
};
#ifdef NV2_AUDIT
static void nv2_step(struct nv2_attempt *a)
{
    if (!a->check) return;
    if (a->seen >= a->batch.len || a->batch.cells[a->seen++].value != cur_tok) abort();
    NV2_COUNT(13);
}

static void nv2_check(const struct nv2_attempt *a, unsigned argc, halfword r)
{
    if (!a->check) return;
    const struct nv2_batch *b = &a->batch;
    if (a->seen != b->len || b->cells[b->len-1].next != iloc || a->depth != align_state ||
        a->check != argc || a->target != r) abort();
    for (unsigned i = 0; i < argc; i++) {
        const struct nv2_arg *arg = &b->args[i];
        halfword at = pstack[i];
        for (unsigned j = arg->strip; j < arg->len - arg->strip; j++) {
            if (!at || token_info(at) != b->cells[arg->start+j].value) abort();
            at = token_link(at);
        }
        if (at) abort();
    }
    NV2_COUNT(10);
}
#else
#define nv2_step(a) ((void)0)
#define nv2_check(a,n,r) ((void)0)
#endif

#include "history.inc"

static int nv2_dispatch(halfword owner, halfword *end, int *argc, struct nv2_attempt *a)
{
    if (tracing_macros_par > 0 || interrupt || lua_active || cur_cs <= 0 ||
        eq_type(cur_cs) >= outer_call_cmd) {
        NV2_COUNT(12);
        return 0;
    }
    unsigned slot = (unsigned)owner % NV2_BUCKETS;
    struct nv2_plan *plan = &nv2_table->plans[slot];
    if (nv2_header(plan, owner)) {
        NV2_COUNT(1);
    } else {
        if (!nv2_compile(NV2_ABI, fixmem, (size_t)fix_mem_end+1, owner, plan)) {
            NV2_COUNT(14);
            return 0;
        }
        NV2_COUNT(0);
    }
    if (plan->argc) {
        if (istate != token_list || !iloc ||
            !nv2_scan(NV2_ABI, fixmem, (size_t)fix_mem_end+1, iloc, plan, &a->batch) ||
            !nv2_safe_args(&a->batch)) {
            NV2_COUNT(15);
            return 0;
        }
#ifdef NV2_AUDIT
        if (nv2_compare) {
            a->check = plan->argc;
            a->seen = 0;
            a->depth = align_state;
            a->target = plan->cells[plan->body-1].pos;
            return 0;
        }
        for (unsigned i = 0; i < plan->argc; i++) {
            NV2_COUNT(4);
            if (plan->delim[i]) NV2_COUNT(5);
            if (a->batch.args[i].strip) NV2_COUNT(6);
        }
#endif
        if (nv2_d) nv2_learn(plan, &a->batch);
        nv2_bind(&a->batch, plan->argc);
    }
    *argc = (int)plan->argc;
    *end = plan->cells[plan->body-1].pos;
    nv2_table->cursors[slot] = plan->body;
    NV2_COUNT(2);
    return 1;
}
