/* SPDX-License-Identifier: GPL-2.0-or-later */
/* One undelimited argument. No scanner state is retained across calls. */
static int nv_argument = -1;
static unsigned long long nv_single, nv_general;

static void nv_argument_report(void)
{
    fprintf(stderr, "\nNOVATEX_ARGUMENT_V1 %llu %llu\n", nv_single, nv_general);
}

static void nv_argument_init(void)
{
    const char *setting = getenv("NOVATEX_ARGUMENT");
    nv_argument = 0;
    if (setting && !strcmp(setting, "1")) {
        if (atexit(nv_argument_report) == 0)
            nv_argument = 1;
        else
            fprintf(stderr, "\nNovaTeX argument off: no exit handler\n");
    } else if (setting && strcmp(setting, "0")) {
        fprintf(stderr, "\nNovaTeX argument off: unknown setting\n");
    }
}
