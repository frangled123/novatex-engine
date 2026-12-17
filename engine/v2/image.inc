/* SPDX-License-Identifier: GPL-2.0-or-later */
/* One local, anonymous immutable image. No paths for loading or saving dumps. */
#include "context.h"
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
/* pplib utilsha.h, already linked by LuaHBTeX. SHA_BYTES == 0. */
extern void sha256_digest(const void *, size_t, uint8_t *, int);

enum { NV2_CAP = 64 << 20 };

struct nv2_header {
    char identity[65];
    char search[1024];
    uint64_t dev, ino;
    uint32_t abi, bytes, calls, check;
};
static struct nv2_image {
    unsigned char *base;
    size_t capacity, cursor;
    uint32_t calls;
    int fd, read_only;
} nv2_image;

static void nv2_bad_image(const char *reason)
{
    fprintf(stderr, "NovaTeX V2 rejected B %s\n", reason);
    uexit(1);
}

/* Read the file actually opened by Kpathsea, without moving gzFile's offset.
   The compressed source must be the trusted format named by the twin build. */
static void nv2_check_format(int fd, const struct stat *st)
{
    uint8_t digest[32];
    char hex[65];
    if (st->st_size <= 0 || st->st_size > NV2_CAP) nv2_bad_image("format-size");
    size_t n = (size_t)st->st_size, at = 0;
    unsigned char *src = xmalloc(n);
    while (at < n) {
        ssize_t got = pread(fd, src + at, n-at, (off_t)at);
        if (got <= 0) nv2_bad_image("format-read");
        at += (size_t)got;
    }
    sha256_digest(src, n, digest, 0);
    free(src);
    for (int i = 0; i < 32; ++i) snprintf(hex + 2*i, 3, "%02x", digest[i]);
    if (strcmp(hex, NV2_FORMAT)) nv2_bad_image("format-content");
}

static uint32_t nv2_crc(const unsigned char *data, size_t n)
{
    size_t pos = offsetof(struct nv2_header, check);
    uLong crc = crc32(0, data, (uInt)pos);
    pos += sizeof(uint32_t);
    return (uint32_t)crc32(crc, data+pos, (uInt)(n-pos));
}

static void nv2_format_begin(FILE *input, int callback)
{
    if (!nv2_enabled("NOVATEX_V2_B")) return;
    const char *value = getenv("NOVATEX_V2_BASE");
    const char *search = getenv("TEXFORMATS");
    const size_t head = sizeof(struct nv2_header);
    struct nv2_image *im = &nv2_image;
    struct stat src, mem;
    if (!value || !*value || !search || strlen(search) >= sizeof(((struct nv2_header *)0)->search)
            || ini_version || callback > 0 || !input) {
        fputs("NovaTeX V2 fallback B no-verified-channel\n", stderr);
        return;
    }
    char *end;
    long fd = strtol(value, &end, 10);
    if (im->base || *end || fd < 3 || fd > INT_MAX || fstat((int)fd, &mem)
            || !S_ISREG(mem.st_mode) || mem.st_nlink || fstat(fileno(input), &src)
            || !S_ISREG(src.st_mode)) nv2_bad_image("descriptor");
    int seals = fcntl((int)fd, F_GET_SEALS);
    im->read_only = mem.st_size != 0;
    if ((!im->read_only && seals != 0) ||
        (im->read_only && (seals != (F_SEAL_SEAL|F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK)
                           || mem.st_size < (off_t)head || mem.st_size > NV2_CAP)))
        nv2_bad_image("unsealed-or-short");
    nv2_check_format(fileno(input), &src);
    im->fd = (int)fd;
    im->capacity = im->read_only ? (size_t)mem.st_size : NV2_CAP;
    if (!im->read_only && ftruncate(im->fd, NV2_CAP)) nv2_bad_image("size");
    im->base = mmap(NULL, im->capacity, im->read_only ? PROT_READ : PROT_READ|PROT_WRITE,
                    MAP_SHARED, im->fd, 0);
    if (im->base == MAP_FAILED) nv2_bad_image("mapping");
    struct nv2_header *h = (void *)im->base;
    im->cursor = head;
    if (im->read_only) {
        if (h->abi != NV2_ABI || memcmp(h->identity, NV2_ID, sizeof(NV2_ID)))
            nv2_bad_image("build-or-abi");
        if (h->dev != src.st_dev || h->ino != src.st_ino || strncmp(h->search, search, sizeof(h->search)))
            nv2_bad_image("selection");
        if (h->bytes != im->capacity || h->check != nv2_crc(im->base, im->capacity))
            nv2_bad_image("integrity");
    } else {
        memcpy(h->identity, NV2_ID, sizeof(NV2_ID));
        strcpy(h->search, search);
        h->dev = src.st_dev;
        h->ino = src.st_ino;
        h->abi = NV2_ABI;
    }
}

/* Store the result of the original decoder, not the addresses it populated.
   The typed request sequence is also part of the proof on every use. */
static void nv2_record(char *dst, int width, int count)
{
    struct nv2_image *im = &nv2_image;
    uint32_t tag;
    if (width < 1 || width > 16 || count < 1 || count > NV2_CAP / width)
        nv2_bad_image("request");
    size_t n = (size_t)width * (size_t)count;
    if (n + sizeof(tag) > im->capacity - im->cursor) nv2_bad_image("bounds");
    uint32_t expected = ((uint32_t)count << 4) | (uint32_t)(width-1);
    unsigned char *p = im->base + im->cursor;
    if (im->read_only) {
        memcpy(&tag, p, sizeof(tag));
        if (tag != expected) nv2_bad_image("order");
        memcpy(dst, p+sizeof(tag), n);
    } else {
        memcpy(p, &expected, sizeof(expected));
        memcpy(p+sizeof(tag), dst, n);
    }
    im->cursor += sizeof(tag) + n;
    im->calls++;
}

static void nv2_format_end(void)
{
    struct nv2_image *im = &nv2_image;
    if (!im->base) return;
    struct nv2_header *h = (void *)im->base;
    if (im->read_only) {
        if (im->cursor != im->capacity || h->calls != im->calls) nv2_bad_image("incomplete");
    } else {
        h->bytes = (uint32_t)im->cursor;
        h->calls = im->calls;
        h->check = nv2_crc(im->base, im->cursor);
    }
    if (munmap(im->base, im->capacity)) nv2_bad_image("unmap");
    if (!im->read_only && (ftruncate(im->fd, (off_t)im->cursor) ||
        fcntl(im->fd, F_ADD_SEALS, F_SEAL_SEAL|F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK)))
        nv2_bad_image("seal");
    NV2_LOG("\nNV2 B %d %u %zu %zu\n", im->read_only, im->calls, im->cursor,
            im->cursor-sizeof(*h)-im->calls*sizeof(uint32_t));
    *im = (struct nv2_image){0};
}
