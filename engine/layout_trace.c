/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Linked only into a private, document-free derivation. No pointers escape. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

extern void __real_do_zundump(char *, int, int, FILE *);
extern int __real_load_fmt_file(const char *);
static uint32_t runs[2][1600000], length, calls, bytes;
static int recording;

void __wrap_do_zundump(char *p, int width, int count, FILE *file)
{
    __real_do_zundump(p, width, count, file);
    if (!recording || !count) return;
    if (width < 1 || width > 16 || count < 0 || count >= (1<<24) ||
        (uint64_t)count*width + bytes > (128u<<20)) abort();
    uint32_t key = ((uint32_t)width<<24) | count;
    if (!length || runs[0][length-1] != key) {
        if (length == 1600000) abort();
        runs[0][length++] = key;
    }
    runs[1][length-1]++;
    calls++;
    bytes += width*count;
}

int __wrap_load_fmt_file(const char *name)
{
    struct timespec start, end;
    recording = getenv("NOVATEX_DERIVE_LAYOUT") != NULL;
    clock_gettime(CLOCK_MONOTONIC, &start);
    int ok = __real_load_fmt_file(name);
    clock_gettime(CLOCK_MONOTONIC, &end);
    fprintf(stderr,"\nLAYOUT_TRACE %u %u %u %ld\n", calls, bytes, length,
            (end.tv_sec-start.tv_sec)*1000000000L+end.tv_nsec-start.tv_nsec);
    if (recording && ok) {
        FILE *out = fopen("layout.runs","wbx");
        if (!out || fwrite(runs[0],4,length,out) != length ||
            fwrite(runs[1],4,length,out) != length || fclose(out)) abort();
    }
    recording = 0;
    return ok;
}
