/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Inside Lua 5.3.6's lvm.c. A raw lookup lives only until the original
   luaV_fastget/fastset has finished using the slot. There is no second
   hash, cached pointer, generation number or shared Lua value. */
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static int nv_lookup28;
#ifdef NVCP_AUDIT
static unsigned long nv_slots28[2][4];
static void nv_lookup_totals28(void)
{
    fprintf(stderr, "\nNVLOOKUP");
    for (int i = 0; i < 2; ++i)
        for (int j = 0; j < 4; ++j) fprintf(stderr, " %lu", nv_slots28[i][j]);
    fputc('\n', stderr);
}
#endif

void nv_lookup_start28(void)
{
    const char *s = getenv("NOVATEX_LOOKUP");
    if (!s || !strcmp(s, "0")) return;
    if (strcmp(s, "1") || LUA_VERSION_NUM != 503) {
        fputs("NovaTeX lookup fallback unsupported-mode-or-vm\n", stderr);
        return;
    }
#ifdef NVCP_AUDIT
    if (atexit(nv_lookup_totals28)) {
        fputs("NovaTeX lookup fallback audit\n", stderr);
        return;
    }
#endif
    nv_lookup28 = 1;
}

static inline const TValue *nv_slot28(Table *table, const TValue *key, int write)
{
    if (!nv_lookup28) return luaH_get(table, key);
    const TValue *slot;
    int kind;
    if (ttisinteger(key) && l_castS2U(ivalue(key)) - 1 < table->sizearray) {
        slot = table->array + (ivalue(key) - 1);
        kind = 0;
    } else if (ttisshrstring(key)) {
        TString *str = tsvalue(key);
        Node *first = gnode(table, lmod(str->hash, sizenode(table)));
        const TValue *present = gkey(first);
        if (ttisshrstring(present) && eqshrstr(tsvalue(present), str)) {
            slot = gval(first);
            kind = 1;
        } else if (!gnext(first)) {
            slot = luaO_nilobject;
            kind = 2;
        } else goto normal;
    } else {
      normal:
#ifdef NVCP_AUDIT
        ++nv_slots28[write][3];
#endif
        return luaH_get(table, key);
    }
#ifdef NVCP_AUDIT
    /* Includes the distinction between an existing nil slot and absence. */
    if (slot != luaH_get(table, key)) abort();
    ++nv_slots28[write][kind];
#else
    (void)kind;
    (void)write;
#endif
    return slot;
}

#define nv_read28(t, k)  nv_slot28((t), (k), 0)
#define nv_write28(t, k) nv_slot28((t), (k), 1)
