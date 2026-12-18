/* SPDX-License-Identifier: GPL-2.0-or-later */
struct ft_state ft;
static int ft_configure(void)
{
    const char *mode = getenv("NOVATEX_FRAME_MODE");
    ft.scan = !mode || !strcmp(mode, "FS");
    return ft.scan || !strcmp(mode, "F");
}
#ifdef NVCP_AUDIT
extern uint64_t ft_reads(const void *);
static void ft_report(void)
{
    fprintf(stderr, "\nNVSPAN %lu %lu %lu %lu %lu %lu %lu\n",
            (unsigned long)ft.hits, (unsigned long)ft.calls, (unsigned long)ft.reuse,
            (unsigned long)ft_reads(cp_reverse), (unsigned long)ft.requests,
            (unsigned long)ft.retire, (unsigned long)(ft.install - ft.rejected));
    fputs("NVFRAME", stderr);
#define FT_PRINT(k) fprintf(stderr, " " #k "=%lu", (unsigned long)ft.k);
    FT_COUNTS(FT_PRINT)
#undef FT_PRINT
    fputc('\n', stderr);
}
#endif
