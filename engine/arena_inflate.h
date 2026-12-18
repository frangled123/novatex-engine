/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Same file descriptor, immutable per-load input. No side file, prewarm,
   inherited mapping or pointer in a continuation. Linux O2 experiment. */
#include <dlfcn.h>
#include <sys/stat.h>

struct libdeflate_decompressor;
typedef struct libdeflate_decompressor *(*nv_alloc_fn)(void);
typedef void (*nv_free_fn)(struct libdeflate_decompressor *);
typedef int (*nv_gzip_fn)(struct libdeflate_decompressor *, const void *, size_t,
                          void *, size_t, size_t *, size_t *);

static struct {
    unsigned char *data;
    size_t length, cursor;
#ifdef NVCP_AUDIT
    size_t packed, reads, swapped;
#endif
} nv_fmt;

static void nv_bad_format(const char *reason)
{
    fprintf(stderr, "NovaTeX format rejected %s\n", reason);
    uexit(1);
}

/* Do not disturb the gzFile or its offset until all checks have succeeded.
   A real decompression failure is terminal. Never resume zlib halfway. */
static void nv_open_format(int fd, int callback)
{
    const char *mode = getenv("NOVATEX_INFLATE");
    if (!mode || !strcmp(mode, "0")) return;
    const char *reason = "unsupported-mode";
    struct stat a, b;
    unsigned char *src = NULL, *dst = NULL;
    void *handle = NULL;
    size_t used = 0, written = 0;
    if (strcmp(mode, "1") || callback > 0 || ini_version || ready_already != 314159) goto fallback;
    if (nv_fmt.data) nv_bad_format("already-open");
    reason = "not-bounded-regular";
    if (fd < 0 || fstat(fd, &a) || !S_ISREG(a.st_mode) || a.st_size < 18 ||
        a.st_size > (32 << 20) || lseek(fd, 0, SEEK_CUR) != 0) goto fallback;
    size_t length = (size_t)a.st_size;
    reason = "input-buffer";
    src = malloc(length);
    if (!src) goto fallback;
    size_t pos = 0;
    while (pos < length) {
        ssize_t got = pread(fd, src + pos, length - pos, (off_t)pos);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) nv_bad_format("short-file");
        pos += (size_t)got;
    }
    reason = "not-gzip";
    if (src[0] != 0x1f || src[1] != 0x8b) goto fallback;
    const unsigned char *size = src + length - 4;
    size_t count = (size_t)size[0] | (size_t)size[1] << 8 |
                   (size_t)size[2] << 16 | (size_t)size[3] << 24;
    reason = "decoded-size";
    if (!count || count > (128 << 20)) goto fallback;
    reason = "decoder-unavailable";
    handle = dlopen(NV_DECODER_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!handle) goto fallback;
    nv_alloc_fn create = (nv_alloc_fn)dlsym(handle, "libdeflate_alloc_decompressor");
    nv_free_fn release = (nv_free_fn)dlsym(handle, "libdeflate_free_decompressor");
    nv_gzip_fn decode = (nv_gzip_fn)dlsym(handle, "libdeflate_gzip_decompress_ex");
    if (!create || !release || !decode) goto fallback;
    reason = "decoder-memory";
    dst = malloc(count);
    if (!dst) goto fallback;
    struct libdeflate_decompressor *decoder = create();
    if (!decoder) goto fallback;
    int result = decode(decoder, src, length, dst, count, &used, &written);
    release(decoder);
    /* The trailer describes the LAST member. If that is shorter than
       the first member, libdeflate reports INSUFFICIENT_SPACE. */
    reason = "insufficient-space";
    if (result == 3) goto fallback;
    if (result) nv_bad_format("gzip-integrity");
    reason = "multiple-members-or-trailer";
    if (used != length) goto fallback;
    if (written != count) nv_bad_format("decoded-length");
    if (fstat(fd, &b) || a.st_dev != b.st_dev || a.st_ino != b.st_ino || a.st_size != b.st_size ||
        a.st_mtim.tv_sec != b.st_mtim.tv_sec || a.st_mtim.tv_nsec != b.st_mtim.tv_nsec ||
        a.st_ctim.tv_sec != b.st_ctim.tv_sec || a.st_ctim.tv_nsec != b.st_ctim.tv_nsec)
        nv_bad_format("changed-file");
    dlclose(handle);
    free(src);
    nv_fmt.data = dst;
    nv_fmt.length = count;
#ifdef NVCP_AUDIT
    nv_fmt.packed = length;
#endif
    return;
  fallback:
    if (handle) dlclose(handle);
    free(src);
    free(dst);
    fprintf(stderr, "NovaTeX format fallback %s\n", reason);
}

static inline void nv_read_format(char *target, int width, int count)
{
    if (width <= 0 || count < 0 || (size_t)count > (nv_fmt.length - nv_fmt.cursor)/(size_t)width)
        nv_bad_format("read-bounds");
    size_t bytes = (size_t)width * count;
    const unsigned char *source = nv_fmt.data + nv_fmt.cursor;
    nv_fmt.cursor += bytes;
#ifdef NVCP_AUDIT
    nv_fmt.reads++;
    if (width > 1) nv_fmt.swapped += bytes;
#endif
#if defined(WORDS_BIGENDIAN) || defined(NO_DUMP_SHARE)
    memcpy(target, source, bytes);
#else
    /* The stream and destination can be unaligned or have unrelated types. */
#define NV_SWAP(W, T, OP) case W: \
        for (int j = 0; j < count; ++j) { \
            T value; \
            memcpy(&value, source, W); \
            value = OP(value); \
            memcpy(target, &value, W); \
            source += W; target += W; \
        } break
    switch (width) {
        case 1: memcpy(target, source, bytes); break;
        NV_SWAP(2, uint16_t, __builtin_bswap16);
        NV_SWAP(4, uint32_t, __builtin_bswap32);
        NV_SWAP(8, uint64_t, __builtin_bswap64);
        case 12:
        case 16:
            for (int j = 0; j < count; ++j) {
                for (int i = 0; i < width; ++i) target[i] = source[width-1-i];
                source += width;
                target += width;
            }
            break;
        default: nv_bad_format("unsupported-width");
    }
#undef NV_SWAP
#endif
}

static void nv_close_format(void)
{
    if (!nv_fmt.data) return;
    free(nv_fmt.data);
    nv_fmt.data = NULL;
    if (nv_fmt.cursor != nv_fmt.length) nv_bad_format("unconsumed-data");
#ifdef NVCP_AUDIT
    fprintf(stderr, "\nNVINFLATE %zu %zu %zu %zu\n", nv_fmt.packed, nv_fmt.cursor,
            nv_fmt.reads, nv_fmt.swapped);
#endif
    memset(&nv_fmt, 0, sizeof(nv_fmt));
}
