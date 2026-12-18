/* SPDX-License-Identifier: GPL-2.0-or-later */
struct nv_range *nv_live;
#ifdef NVCP_AUDIT
struct nv_audit nv_data;
#endif
static void nv_shutdown(void)
{
#ifdef NVCP_AUDIT
    /* Two common host counters. All detailed accounting is in NVARENA. */
    fprintf(stderr, "\nNVSPAN %lu %lu\nNVARENA", (unsigned long)nv_data.reads,
            (unsigned long)nv_data.calls);
#define NV_PRINT(field) fprintf(stderr, " " #field "=%lu", (unsigned long)nv_data.field);
    NV_FIELDS(NV_PRINT)
#undef NV_PRINT
    fprintf(stderr, " capacity=%d\n", param_size);
#endif
    nv_ranges_free(nv_live);
    nv_live = NULL;
}

static void nv_start(void)
{
    const char *s = getenv("NOVATEX_TOKEN_BODIES");
    if (!s || !strcmp(s, "0")) return;
    if (strcmp(s, "1") || ini_version || ready_already) {
        fputs("NovaTeX span fallback unsupported-mode\n", stderr);
        return;
    }
    nv_live = nv_ranges(param_size);
    if (nv_live && !atexit(nv_shutdown)) return;
    nv_ranges_free(nv_live);
    nv_live = NULL;
    fputs("NovaTeX span fallback no-parameter-table\n", stderr);
}
