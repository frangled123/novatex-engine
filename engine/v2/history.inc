/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Re-execute everything except a previously observed, pure parameter scan.
   No mutable pointers, output effects or caller-owned file names in the tape. */
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <zlib.h>

struct nv2_point {
    int32_t cs, cmd, frame, status, depth, table;
    struct nv2_plan plan;
    struct nv2_batch batch;
};
struct nv2_tape {
    char identity[65];
    uint32_t abi, generation;
    struct nv2_point entries[2048];
    uint32_t crc;
};
static int nv2_d, nv2_out_fd;
static struct nv2_tape *nv2_in, *nv2_out;
#ifdef NV2_AUDIT
static unsigned long nv2_d_stats[16];
static uint64_t nv2_order;
#define NV2_D_COUNT(i) (++nv2_d_stats[i])
/* A reproducible summary for audits only. It never authorizes a hit. */
void nv2_event(unsigned kind, int32_t key, int32_t op, int32_t value)
{
    if (!nv2_d) return;
    nv2_d_stats[7+kind]++;
    nv2_order = (nv2_order ^ kind) * UINT64_C(1099511628211);
    nv2_order = (nv2_order ^ (uint32_t)key) * UINT64_C(1099511628211);
    nv2_order = (nv2_order ^ (uint32_t)op) * UINT64_C(1099511628211);
    nv2_order = (nv2_order ^ (uint32_t)value) * UINT64_C(1099511628211);
}
void nv2_file(unsigned kind, const char *name, int n)
{
    if (!nv2_d) return;
    uint32_t hashval = 0;
    if (name) while (*name) hashval = hashval * 33u + (unsigned char)*name++;
    nv2_event(kind, n, (int32_t)hashval, 0);
}
#else
#define NV2_D_COUNT(i) ((void)0)
#endif

static void nv2_invalid(const char *reason)
{
    fprintf(stderr, "NovaTeX V2 rejected D %s\n", reason);
    uexit(1);
}

#define NV2_LOCK (F_SEAL_WRITE|F_SEAL_SHRINK|F_SEAL_GROW|F_SEAL_SEAL)
static uint32_t nv2_checksum(const struct nv2_tape *history)
{
    return (uint32_t)crc32(0, (const Bytef *)history, offsetof(struct nv2_tape, crc));
}

static struct nv2_tape *nv2_attach(const char *name, int input)
{
    const char *env = getenv(name);
    if (!env && input) return NULL;
    if (!env || !*env) nv2_invalid("channel");
    char *end;
    long fd = strtol(env, &end, 10);
    struct stat st;
    size_t bytes = sizeof(struct nv2_tape);
    if (*end || fd < 3 || fd > INT_MAX || fstat((int)fd, &st) || st.st_nlink ||
        !S_ISREG(st.st_mode) || fcntl((int)fd, F_GET_SEALS) != (input ? NV2_LOCK : 0) ||
        st.st_size != (input ? (off_t)bytes : 0)) nv2_invalid("channel");
    if (!input) {
        nv2_out_fd = (int)fd;
        if (ftruncate(nv2_out_fd, bytes)) nv2_invalid("size");
    }
    struct nv2_tape *tape = mmap(NULL, bytes, input ? PROT_READ : PROT_READ|PROT_WRITE,
                                  MAP_SHARED, (int)fd, 0);
    if (tape == MAP_FAILED) nv2_invalid("map");
    if (input && (memcmp(tape->identity, NV2_ID, sizeof(NV2_ID)) || tape->abi != NV2_ABI ||
                  tape->generation == UINT32_MAX || tape->crc != nv2_checksum(tape)))
        nv2_invalid("integrity");
    return tape;
}

static void nv2_history_close(void)
{
    nv2_d = 0;
#ifdef NV2_AUDIT
    fprintf(stderr, "\nNV2 D %u %zu %llu", nv2_out->generation, sizeof(*nv2_out),
            (unsigned long long)nv2_order);
    for (unsigned i = 0; i < 16; i++) fprintf(stderr, " %lu", nv2_d_stats[i]);
    fputc('\n', stderr);
#endif
    nv2_out->crc = nv2_checksum(nv2_out);
    /* Cannot retry a job from an exit handler. The parent will reject a
       missing seal and never promote a tape after abnormal termination. */
    if ((nv2_in && munmap(nv2_in, sizeof(*nv2_in))) || munmap(nv2_out, sizeof(*nv2_out)) ||
        fcntl(nv2_out_fd, F_ADD_SEALS, NV2_LOCK)) {
        fputs("NovaTeX V2 rejected D close\n", stderr);
        _Exit(1);
    }
    nv2_in = nv2_out = NULL;
}

void nv2_history_open(void)
{
    if (!nv2_enabled("NOVATEX_V2_D")) return;
    if (ini_version || ready_already || !getenv("NOVATEX_V2_WRITE")) {
        fputs("NovaTeX V2 fallback D no-session\n", stderr);
        return;
    }
    nv2_in = nv2_attach("NOVATEX_V2_READ", 1);
    nv2_out = nv2_attach("NOVATEX_V2_WRITE", 0);
    memcpy(nv2_out->identity, NV2_ID, sizeof(NV2_ID));
    nv2_out->abi = NV2_ABI;
    nv2_out->generation = nv2_in ? nv2_in->generation+1 : 1;
    if (atexit(nv2_history_close)) nv2_invalid("lifecycle");
    nv2_d = 1;
}

static unsigned nv2_site(void)
{
    /* Collisions can only evict work. No hash authorizes a transition. */
    return ((unsigned)cur_cs * 2654435761u ^ (unsigned)iloc * 2246822519u) >> 21;
}

static void nv2_learn(const struct nv2_plan *plan, const struct nv2_batch *b)
{
    struct nv2_point *p = &nv2_out->entries[nv2_site()];
    p->cs = cur_cs;
    p->cmd = eq_type(cur_cs);
    p->frame = token_type;
    p->status = scanner_status;
    p->depth = align_state;
    p->table = cat_code_table_par;
    p->plan = *plan;
    p->batch.len = b->len;
    memcpy(p->batch.cells, b->cells, b->len * sizeof(*b->cells));
    memcpy(p->batch.args, b->args, plan->argc * sizeof(*b->args));
    NV2_D_COUNT(4);
}

/* Only follow links proven to be current. Check the entire definition,
   including protected tokens, body, and the end of the list. */
static int nv2_matches(halfword start, const struct nv2_cell *cells, unsigned n, int complete)
{
    for (unsigned i = 0; i < n; i++) {
        if (start <= 0 || (unsigned)start > fix_mem_end || start != cells[i].pos ||
            token_info(start) != cells[i].value || token_link(start) != cells[i].next) return 0;
        start = cells[i].next;
    }
    return !complete || !start;
}

static int nv2_resume(halfword owner, halfword *end, int *argc, struct nv2_attempt *attempt)
{
    if (istate != token_list || !iloc || tracing_macros_par > 0 || interrupt || lua_active ||
        cur_cs <= 0 || eq_type(cur_cs) >= outer_call_cmd) {
        NV2_D_COUNT(6);
        return 0;
    }
    NV2_D_COUNT(0);
    const struct nv2_point *p = nv2_in ? &nv2_in->entries[nv2_site()] : NULL;
    if (!p || !p->cs) {
        NV2_D_COUNT(1);
    } else {
        const struct nv2_plan *plan = &p->plan;
        const struct nv2_batch *b = &p->batch;
        if (!plan->argc || plan->argc > 9 || !plan->body || plan->body > plan->len ||
            plan->len > 64 || !b->len || b->len > 96) nv2_invalid("shape");
        for (unsigned i = 0; i < plan->argc; i++) {
            const struct nv2_arg *a = &b->args[i];
            if (a->start > b->len || a->len > b->len-a->start ||
                a->strip > 1 || a->strip*2 > a->len) nv2_invalid("slice");
        }
        if (cur_cs != p->cs || owner != plan->owner || eq_type(cur_cs) != p->cmd ||
            scanner_status != p->status || token_type != p->frame || align_state != p->depth ||
            cat_code_table_par != p->table ||
            !nv2_matches(token_link(owner), plan->cells, plan->len, 1)) {
            NV2_D_COUNT(2);
        } else if (!nv2_matches(iloc, b->cells, b->len, 0) || !nv2_safe_args(b)) {
            NV2_D_COUNT(3);
        } else {
            /* Nothing between validation and binding may execute arbitrary
               TeX or Lua. Meanings of argument CSs are read again, never saved. */
            NV2_D_COUNT(5);
            nv2_learn(plan, b);
            if (nv2_c) {
                unsigned key = (unsigned)owner % NV2_BUCKETS;
                nv2_table->plans[key] = *plan;
                nv2_table->cursors[key] = plan->body;
            }
            nv2_bind(b, plan->argc);
            *end = plan->cells[plan->body-1].pos;
            *argc = (int)plan->argc;
            return 1;
        }
    }
    if (!nv2_c) {
        /* D alone observes a pure segment on the first execution. The
           current call still goes through the upstream scanner on a miss. */
        struct nv2_plan local = { 0 };
        if (nv2_compile(NV2_ABI, fixmem, (size_t)fix_mem_end+1, owner, &local) && local.argc &&
            nv2_scan(NV2_ABI, fixmem, (size_t)fix_mem_end+1, iloc, &local, &attempt->batch) &&
            nv2_safe_args(&attempt->batch)) nv2_learn(&local, &attempt->batch);
    }
    return 0;
}
