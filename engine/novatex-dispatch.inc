/* SPDX-License-Identifier: GPL-2.0-or-later */
/* No token, address or expansion result survives the current get_next(). */
static int nv_dispatch = -1;
static unsigned long long nv_chars, nv_controls, nv_special, nv_other, nv_lua;

static void nv_dispatch_report(void)
{
    fprintf(stderr, "\nNOVATEX_DISPATCH_V1 %llu %llu %llu %llu %llu\n",
            nv_chars, nv_controls, nv_special, nv_other, nv_lua);
}

static void nv_dispatch_start(void)
{
    const char *setting = getenv("NOVATEX_DISPATCH");
    nv_dispatch = 0;
    if (setting && !strcmp(setting, "1")) {
        if (atexit(nv_dispatch_report) == 0)
            nv_dispatch = 1;
        else
            fprintf(stderr, "\nNovaTeX dispatch off: no exit handler\n");
    } else if (setting && strcmp(setting, "0")) {
        fprintf(stderr, "\nNovaTeX dispatch off: unknown setting\n");
    }
}
