/* SPDX-License-Identifier: GPL-2.0-or-later */
struct cp_state cp_run;
#ifdef NVCP_AUDIT
static void cp_run_report(void)
{
    fprintf(stderr, "\nNVSPAN %lu %lu %lu %lu %lu %lu %lu\n",
            (unsigned long)cp_hits, (unsigned long)cp_run.calls,
            (unsigned long)cp_run.reused, (unsigned long)cp_span_count(cp_reverse, 2),
            (unsigned long)cp_run.requests, (unsigned long)cp_span_count(cp_reverse, 4),
            (unsigned long)cp_span_count(cp_reverse, 5));
    fprintf(stderr, "NVRUN %lu %lu %lu %lu %lu %lu %lu %lu\n",
            (unsigned long)cp_span_count(cp_reverse, 0), (unsigned long)cp_span_count(cp_reverse, 3),
            (unsigned long)cp_run.first_use, (unsigned long)cp_run.suppressed,
            (unsigned long)cp_run.continued, (unsigned long)cp_run.runs,
            (unsigned long)cp_run.lost, (unsigned long)cp_run.limit);
}
#endif
