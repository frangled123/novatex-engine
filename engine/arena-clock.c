/* SPDX-License-Identifier: GPL-2.0-or-later
   Independent Linux diagnostic. This object is never linked into a timed arm. */
#define _GNU_SOURCE
#include "ptexlib.h"
#define NV17_SAMPLE
#include "lpeg-observe.c"

static uint64_t format_ns, lookup_ns, font_ns;
static unsigned finds, fonts;
static int first_page = -1;
static uint64_t tick(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

extern boolean __real_load_fmt_file(const char *);
boolean __wrap_load_fmt_file(const char *name)
{
    uint64_t before = tick();
    boolean result = __real_load_fmt_file(name);
    format_ns += tick() - before;
    return result;
}

extern string __real_kpse_find_file(const_string, kpse_file_format_type, boolean);
string __wrap_kpse_find_file(const_string name, kpse_file_format_type kind, boolean must)
{
    uint64_t before = tick();
    string result = __real_kpse_find_file(name, kind, must);
    lookup_ns += tick() - before;
    ++finds;
    return result;
}

extern int __real_read_font_info(pointer, char *, scaled, int);
int __wrap_read_font_info(pointer u, char *name, scaled size, int dir)
{
    uint64_t before = tick();
    int result = __real_read_font_info(u, name, size, dir);
    font_ns += tick() - before;
    ++fonts;
    return result;
}

extern void __real_ship_out(PDF, halfword, shipping_mode_e);
void __wrap_ship_out(PDF output, halfword box, shipping_mode_e kind)
{
    if (kind == SHIPPING_PAGE && first_page < 0) first_page = n;
    __real_ship_out(output, box, kind);
}

static void __attribute__((destructor)) emit_sections(void)
{
    fprintf(stderr, "\nNV22 clock %lu %lu %u %lu %u %d\n",
            (unsigned long)format_ns, (unsigned long)lookup_ns, finds,
            (unsigned long)font_ns, fonts, first_page);
}
