/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Only count completed protected calls. Never retain a Lua reference. */
static int nv_slots;
static unsigned long long nv_calls, nv_errors;

static void nv_slots_report(void)
{
    fprintf(stderr, "\nNOVATEX_SLOTS_V1 %llu %llu\n", nv_calls, nv_errors);
}

static void nv_slots_init(void)
{
    const char *value = getenv("NOVATEX_SLOTS");
    if (value && !strcmp(value, "1")) {
        if (atexit(nv_slots_report) == 0)
            nv_slots = 1;
        else
            fprintf(stderr, "\nNovaTeX slots off: no exit handler\n");
    } else if (value && strcmp(value, "0")) {
        fprintf(stderr, "\nNovaTeX slots off: unknown setting\n");
    }
}
