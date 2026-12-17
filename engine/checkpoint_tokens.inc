/* SPDX-License-Identifier: GPL-2.0-or-later */
uint64_t *cp_reverse;
void *cp_span_new(void);
void cp_span_free(void *);

#ifdef NVCP_AUDIT
uint64_t cp_hits;
extern uint64_t cp_span_count(void *, size_t);
#endif

static void cp_spans_close(void)
{
#ifdef NVCP_AUDIT
    int i;
    fprintf(stderr, "\nNVSPAN %lu", (unsigned long)cp_hits);
    for (i = 0; i < 6; i++)
        fprintf(stderr, " %lu", (unsigned long)cp_span_count(cp_reverse, i));
    fputc('\n', stderr);
#endif
    cp_span_free(cp_reverse);
    cp_reverse = NULL;
}

static void cp_spans_open(void)
{
    const char *arg = getenv("NOVATEX_TOKEN_BODIES");
    if (!arg || !strcmp(arg, "0"))
        return;
    if (strcmp(arg, "1") || ini_version || ready_already)
        goto decline;
    cp_reverse = cp_span_new();
    if (!cp_reverse)
        goto decline;
    if (!atexit(cp_spans_close))
        return;
    cp_span_free(cp_reverse);
    cp_reverse = NULL;
decline:
    fputs("NovaTeX span fallback mode-or-allocation\n", stderr);
}
