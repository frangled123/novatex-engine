/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Read-only, single gz stream. No decoded objects or bytes survive zwclose. */
#include <limits.h>

enum { NV_WINDOW = 32768 };
static struct {
    unsigned char *bytes;
    unsigned next, end;
    unsigned long long requests, fills, direct, copied, bypassed;
} nv_reader;

static void nv_read_start(void)
{
    const char *setting = getenv("NOVATEX_READAHEAD");
    if (!setting || !strcmp(setting, "0"))
        return;
    if (strcmp(setting, "1")) {
        fprintf(stderr, "\nNovaTeX readahead off: unknown setting\n");
        return;
    }
    nv_reader.bytes = malloc(NV_WINDOW);
    if (!nv_reader.bytes)
        fprintf(stderr, "\nNovaTeX readahead off: allocation failed\n");
}

static int nv_read_items(gzFile input, char *p, unsigned count)
{
    if (!nv_reader.bytes)
        return gzread(input, p, count);
    if (!count || count > INT_MAX)
        return -1;
    ++nv_reader.requests;
    unsigned left = count;
    while (left) {
        unsigned avail = nv_reader.end - nv_reader.next;
        if (!avail) {
            /* Large ranges go straight to TeX. Never skip unread bytes. */
            if (left >= NV_WINDOW) {
                int n = gzread(input, p, left);
                if (n <= 0 || (unsigned)n > left)
                    return -1;
                ++nv_reader.direct;
                nv_reader.bypassed += (unsigned)n;
                p += n;
                left -= (unsigned)n;
                continue;
            }
            int n = gzread(input, nv_reader.bytes, NV_WINDOW);
            if (n <= 0 || n > NV_WINDOW)
                return -1;
            ++nv_reader.fills;
            nv_reader.next = 0;
            nv_reader.end = avail = (unsigned)n;
        }
        unsigned take = left < avail ? left : avail;
        memcpy(p, nv_reader.bytes + nv_reader.next, take);
        nv_reader.copied += take;
        nv_reader.next += take;
        p += take;
        left -= take;
    }
    return (int)count;
}

static void nv_read_end(void)
{
    if (nv_reader.bytes) {
        fprintf(stderr, "\nNOVATEX_READAHEAD_V1 %llu %llu %llu %llu %llu\n",
                nv_reader.requests, nv_reader.fills, nv_reader.direct,
                nv_reader.copied, nv_reader.bypassed);
        free(nv_reader.bytes);
        memset(&nv_reader, 0, sizeof(nv_reader));
    }
}
