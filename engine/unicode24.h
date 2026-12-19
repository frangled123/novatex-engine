/* SPDX-License-Identifier: GPL-2.0-or-later */
/* In Lua 5.3 ldo.c, after function and stack checks and before luaD_poscall.
   Keep the original CallInfo, stack and call/return discipline. */
#include <stdio.h>
extern lua_CFunction const nv_builtin_number;
static int nv_unicode, nv_sealed;
#ifdef NVCP_AUDIT
static unsigned long nv_hex, nv_slow;
#endif

void nv_unicode_start(void)
{
    if (nv_sealed) return;
    const char *s = getenv("NOVATEX_UNICODE");
    nv_unicode = s && !strcmp(s,"1");
    if (s && !nv_unicode && strcmp(s,"0"))
        fprintf(stderr, "NovaTeX Unicode fallback unsupported-mode\n");
}

void nv_unicode_end(void)
{
#ifdef NVCP_AUDIT
    if (nv_unicode) fprintf(stderr, "\nNVUNICODE %lu %lu\n", nv_hex, nv_slow);
#endif
    nv_unicode = 0;
    nv_sealed = 1;
}

static inline int nv_fast_number(lua_State *L, CallInfo *ci)
{
    StkId value = ci->func + 1;
    /* Like luaB_tonumber, read indices one and two only. An unused
       trailing argument stays in the frame until luaD_poscall. */
    if (L->hookmask || L->top - value < 2 || !ttisshrstring(value) ||
        !ttisinteger(value+1) || ivalue(value+1) != 16) goto slow;
    const unsigned char *s = (const unsigned char *)svalue(value);
    unsigned len = tsvalue(value)->shrlen;
    if (!len || len > 6) goto slow;
    unsigned n = 0;
    for (unsigned j = 0; j < len; j++) {
        unsigned c = s[j];
        if (c >= '0' && c <= '9') c -= '0';
        else if (c >= 'A' && c <= 'F') c -= 'A'-10;
        else goto slow;
        n = (n << 4) + c;
    }
    setivalue(L->top, (lua_Integer)n);
    L->top++;
#ifdef NVCP_AUDIT
    nv_hex++;
#endif
    return 1;
  slow:
#ifdef NVCP_AUDIT
    nv_slow++;
#endif
    return 0;
}
