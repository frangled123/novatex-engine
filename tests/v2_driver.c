/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Link the real no_std object to a C consumer. No LuaTeX or runner emulation here. */
#include "v2/context.h"
#include "layout.h"
#include <string.h>

#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)
int main(void)
{
    struct nv2_context ctx = {0};
    struct nv2_request req[] = {
        {NV_TOKEN, sizeof(smemory_word), 20},
        {NV_PLANS, sizeof(struct nv2_plan), 1}
    };
    uint64_t lease = nv2_start(&ctx, NV2_ABI, 8192);
    CHECK(lease && !nv2_reserve(&ctx, lease, req, 2));
    smemory_word *words = ctx.slots[NV_TOKEN].data;
    struct nv2_plan *plan = ctx.slots[NV_PLANS].data;
    const int32_t values[] = {0, 0, 0x1a00023, 0x180002f, 0x1a00023, 0x1c00000, 0xa00002,
                              0xa00001, 0x20007b, 0x1600041, 0x40007d, 0x180002f, 0x1600042};
    for (int i = 0; i < 13; i++) {
        words[i].hhlh = values[i];
        words[i].hhrh = (i == 7 || i == 12) ? 0 : i+1;
    }
    CHECK(nv2_compile(NV2_ABI, words, 20, 1, plan));
    CHECK(plan->argc == 2 && plan->body == 4 && plan->len == 6);
    CHECK(plan->cells[4].value == 0xa00002 && plan->cells[5].next == 0);
    struct nv2_batch batch;
    /* Production passes uninitialized stack output, including on a D-only miss. */
    CHECK(nv2_scan(NV2_ABI, words, 20, 8, plan, &batch));
    CHECK(batch.len == 5 && batch.cells[4].pos == 12);
    CHECK(!nv2_scan(NV2_ABI, words, 20, 8, plan, NULL));
    memset(&batch, 0xa5, sizeof(batch));
    CHECK(!nv2_scan(NV2_ABI-1, words, 20, 8, plan, &batch));
    CHECK(!nv2_scan(NV2_ABI, words, 12, 8, plan, &batch));
    CHECK(nv2_scan(NV2_ABI, words, 20, 8, plan, &batch));
    CHECK(batch.cells[5].value == (int32_t)0xa5a5a5a5u && batch.args[2].len == 0xa5a5a5a5u);
    CHECK(batch.len == 5 && batch.args[0].strip && batch.args[1].start == 4);
    CHECK(batch.cells[4].pos == 12 && batch.cells[4].value == 0x1600042);
    words[11].hhlh++;
    CHECK(!nv2_scan(NV2_ABI, words, 20, 8, plan, &batch));
    CHECK(batch.len == 0);
    CHECK(!nv2_reset(&ctx, lease) && !ctx.used);
    CHECK(nv2_reset(&ctx, lease));
    printf("V2 ABI run %zu %zu %zu\n", sizeof(ctx), sizeof(*plan), sizeof(batch));
    return 0;
}
