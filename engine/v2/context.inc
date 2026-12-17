/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included once, after ptexlib.h. C borrows the slots until Lua is closed.
   The host is single threaded. No allocator calls into the engine. */
#include "context.h"
uint64_t nv2_lease;
struct nv2_context nv2_job;
static int nv2_entered;

int nv2_enabled(const char *name)
{
    const char *value = getenv(name);
    if (!value || !strcmp(value, "0")) return 0;
    if (!strcmp(value, "1")) return 1;
    fprintf(stderr, "NovaTeX V2 fallback %s unknown-setting\n", name);
    return 0;
}

static void nv2_close(void)
{
    if (!nv2_lease) return;
    NV2_LOG("\nNV2 A %zu %zu %zu %zu %zu %zu %zu %zu %zu\n", nv2_job.used,
        nv2_job.slots[NV_NEST].bytes, nv2_job.slots[NV_SAVE].bytes,
        nv2_job.slots[NV_INPUT].bytes, nv2_job.slots[NV_PARAM].bytes,
        nv2_job.slots[NV_HASH].bytes, nv2_job.slots[NV_EQTB].bytes,
        nv2_job.slots[NV_TOKEN].bytes, nv2_job.slots[NV_PLANS].bytes);
    nest = NULL;
    save_stack = NULL;
    input_stack = NULL;
    param_stack = NULL;
    hash = NULL;
    eqtb = NULL;
    fixmem = NULL;
    if (nv2_reset(&nv2_job, nv2_lease)) abort();
    nv2_lease = 0;
    NV2_LOG("NV2 reset %zu\n", nv2_job.used);
}

static void nv2_reserve_or_exit(const struct nv2_request *batch, size_t count)
{
    int reason = nv2_reserve(&nv2_job, nv2_lease, batch, count);
    if (reason) {
        /* No TeX error or Lua longjmp until the foreign call has returned. */
        fprintf(stderr, "NovaTeX V2 region allocation rejected (%d)\n", reason);
        uexit(1);
    }
}

#define NV2_ARRAY(zone, type, size) { zone, sizeof(type), (size_t)(size) + 1u }
static void nv2_open(void)
{
    if (nv2_entered++) {
        fputs("NovaTeX V2 reentrant job rejected\n", stderr);
        uexit(1);
    }
    if (!nv2_enabled("NOVATEX_V2_A")) return;
    if (ini_version || ready_already || atexit(nv2_close)) {
        fputs("NovaTeX V2 fallback A unsupported-lifecycle\n", stderr);
        return;
    }
    const struct nv2_request stacks[] = {
        NV2_ARRAY(NV_NEST, list_state_record, nest_size),
        NV2_ARRAY(NV_SAVE, save_record, save_size),
        NV2_ARRAY(NV_INPUT, in_state_record, stack_size),
        NV2_ARRAY(NV_PARAM, halfword, param_size),
    };
    nv2_lease = nv2_start(&nv2_job, NV2_ABI, (size_t)512 << 20);
    if (!nv2_lease || nv2_reserve(&nv2_job, nv2_lease, stacks, 4)) {
        if (nv2_lease) nv2_reset(&nv2_job, nv2_lease);
        nv2_lease = 0;
        fputs("NovaTeX V2 fallback A stack-budget\n", stderr);
    }
}

void *nv2_tables(size_t hashes, size_t equivalents)
{
    const struct nv2_request tables[] = {
        NV2_ARRAY(NV_HASH, two_halves, hashes),
        NV2_ARRAY(NV_EQTB, memory_word, equivalents),
    };
    nv2_reserve_or_exit(tables, 2);
    return nv2_job.slots[NV_HASH].data;
}

void *nv2_tokens(size_t words)
{
    const struct nv2_request batch[] = { NV2_ARRAY(NV_TOKEN, smemory_word, words) };
    nv2_reserve_or_exit(batch, 1);
    return nv2_job.slots[NV_TOKEN].data;
}

void *nv2_extend(void *old, size_t amount)
{
    if (!nv2_lease) return realloc(old, amount);
    return nv2_grow(&nv2_job, nv2_lease, NV_TOKEN, old, amount);
}
