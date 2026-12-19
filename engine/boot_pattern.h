/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included immediately before lp_match, in the pinned LPeg 1.0.1 build. */
#include "boot.h"
#include "boot_tables.h"

static int nv_mode = -1;
#ifdef NVCP_AUDIT
unsigned long nv_patterns_used, nv_caps, nv_modules_used, nv_compiled, nv_declined;
#endif

int nv_allowed(int part)
{
    if (nv_mode < 0) {
        const char *p = getenv("NOVATEX_BOOT");
        nv_mode = !p || !strcmp(p,"0") ? 0 : !strcmp(p,"P") ? NV_PATTERN :
                  !strcmp(p,"M") ? NV_MODULE : !strcmp(p,"1") ? NV_PATTERN | NV_MODULE : 0;
        if (!nv_mode && p && strcmp(p,"0"))
            fprintf(stderr, "\nNovaTeX startup fallback unsupported-mode\n");
    }
    return nv_mode & part;
}

/* Called once, before the initial document token or the first holder. */
void nv_boot_finish(void)
{
#ifdef NVCP_AUDIT
    if (nv_allowed(NV_PATTERN | NV_MODULE))
        fprintf(stderr, "\nNVBOOT %d %lu %lu %lu %lu %lu\n", nv_mode, nv_patterns_used,
                nv_caps, nv_modules_used, nv_compiled, nv_declined);
#endif
    nv_mode = 0;
}

static int nv_same_program(const Instruction *p, int n, const unsigned char *expected)
{
    for (int i=0; i<n; ) {
        int code = p[i].i.code;
        int size = sizei(p+i);
        if (code == ICloseRunTime || size < 1 || size > n-i)
            return 0;
        /* Only the capture instructions consume key at run time. Compare
           every payload word including all sets and all branch offsets. */
        int bytes = (code == IOpenCapture || code == IFullCapture || code == ICloseCapture) ? 4 : 2;
        if (memcmp(p+i,expected+4*i,bytes) ||
            memcmp(p+i+1,expected+4*(i+1),4*(size-1)))
            return 0;
        i += size;
    }
    return 1;
}

/* Match-time Lua, stack extension, prefix matches and nonzero start offsets
   were excluded during derivation. No Lua values or addresses are reused.
   getcaptures below still executes all normal user functions and folds. */
static int nv_replay(lua_State *L, Pattern *p, const char *s, size_t size, size_t start,
                     Capture *cap, int top)
{
    _Static_assert(sizeof(Instruction)==4 && sizeof(Capture)==16, "Changed LPeg ABI");
    if (start || size != NV_SUBJECT_SIZE || !nv_allowed(NV_PATTERN))
        return 0;
    for (size_t k=0; k<sizeof(nv_rules)/sizeof(nv_rules[0]); ++k) {
        const struct nv_rule *r = &nv_rules[k];
        if (p->codesize != r->words ||
            !nv_same_program(p->code,r->words,nv_blob+r->program))
            continue;
        if (memcmp(s,nv_blob,size))
            break;
        lua_pushlightuserdata(L, cap);
        /* Preserve LPeg's allocation schedule, including the high-water
           capacity of branches that backtracked. No stale data to copy. */
        for (int n=INITCAPSIZE; n<r->capacity; n*=2)
            cap = doublecap(L,cap,n,n,top);
        const unsigned char *item = nv_blob+r->positions;
        for (int i=0; i<r->count; ++i, item+=8) {
            uint32_t position;
            memcpy(&position,item,4);
            cap[i].s = s+position;
            memcpy(&cap[i].idx,item+4,2);
            cap[i].kind = item[6];
            cap[i].siz = item[7];
        }
        cap[r->count].kind = Cclose;
        cap[r->count].s = NULL;
        NV_NOTE(++nv_patterns_used; nv_caps += r->count);
        return 1;
    }
    NV_NOTE(++nv_declined);
    return 0;
}
