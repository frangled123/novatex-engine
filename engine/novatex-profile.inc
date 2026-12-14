/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included once by luatex.c. No allocation, input hooks or TeX string creation. */
#include <time.h>

typedef unsigned long long nv_ns;
static const char *const nv_names[NV_AREAS] = {
    "lua_initialize", "load_fmt_file", "main_control", "start_input",
    "tex_def_font", "macro_call", "luacall", "luafunctioncall",
    "do_run_callback", "line_break", "ship_out", "wrapup_backend", "luatokencall"
};

int nv_profiling, nv_document_seen;
static int nv_started, nv_invalid;
static unsigned nv_depth;
static nv_ns nv_origin, nv_document_ns, nv_paragraph_ns;
static struct {
    enum nv_area area;
    nv_ns start, children;
} nv_stack[1024];
static struct {
    nv_ns first, last, inclusive, self, calls;
} nv_totals[NV_AREAS];

static nv_ns nv_now(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        nv_invalid = 1;
        return 0;
    }
    return (nv_ns) ts.tv_sec * 1000000000ULL + (nv_ns) ts.tv_nsec;
}

static void nv_begin(void)
{
    const char *setting = getenv("NOVATEX_PROFILE");
    if (!setting || !strcmp(setting, "0"))
        return;
    if (strcmp(setting, "1")) {
        fprintf(stderr, "NovaTeX: unknown NOVATEX_PROFILE value, timing disabled\n");
        return;
    }
    nv_origin = nv_now();
    nv_started = nv_profiling = 1;
}

void nv_enter(enum nv_area area)
{
    nv_ns stamp;
    if (nv_depth >= sizeof(nv_stack) / sizeof(nv_stack[0])) {
        nv_invalid = 1;
        nv_profiling = 0;
        return;
    }
    stamp = nv_now();
    nv_stack[nv_depth].area = area;
    nv_stack[nv_depth].start = stamp;
    nv_stack[nv_depth].children = 0;
    nv_depth++;
    if (!nv_totals[area].calls++)
        nv_totals[area].first = stamp - nv_origin;
}

void nv_leave(enum nv_area area)
{
    nv_ns stamp = nv_now();
    nv_ns duration;
    if (!nv_depth || nv_stack[nv_depth - 1].area != area) {
        nv_invalid = 1;
        nv_profiling = 0;
        return;
    }
    nv_depth--;
    duration = stamp - nv_stack[nv_depth].start;
    if (nv_depth)
        nv_stack[nv_depth - 1].children += duration;
    nv_totals[area].last = stamp - nv_origin;
    nv_totals[area].inclusive += duration;
    nv_totals[area].self += duration - nv_stack[nv_depth].children;
}

void nv_document(void)
{
    nv_document_seen = 1;
    nv_document_ns = nv_now() - nv_origin;
}

void nv_paragraph(void)
{
    if (nv_document_seen && !nv_paragraph_ns)
        nv_paragraph_ns = nv_now() - nv_origin;
}

void nv_report(void)
{
    nv_ns elapsed;
    unsigned i;
    if (!nv_started)
        return;
    elapsed = nv_now() - nv_origin;
    if (nv_invalid || nv_depth) {
        fprintf(stderr, "\nNOVATEX_PROFILE_V1 {\"valid\":false}\n");
        return;
    }
    fprintf(stderr, "\nNOVATEX_PROFILE_V1 {\"valid\":true,\"elapsed_ns\":%llu,"
            "\"document_ns\":%llu,\"first_paragraph_ns\":%llu,\"functions\":{",
            elapsed, nv_document_ns, nv_paragraph_ns);
    for (i = 0; i < NV_AREAS; i++) {
        fprintf(stderr, "%s\"%s\":{\"calls\":%llu,\"first_ns\":%llu,\"last_ns\":%llu,"
                "\"inclusive_ns\":%llu,\"self_ns\":%llu}",
                i ? "," : "", nv_names[i], nv_totals[i].calls, nv_totals[i].first,
                nv_totals[i].last, nv_totals[i].inclusive, nv_totals[i].self);
    }
    fprintf(stderr, "}}\n");
}
