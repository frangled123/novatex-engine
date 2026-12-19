/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Only the executable owns this read-only image. The interpreter still owns
   every writable array, including holes, and may grow or free them normally. */
#include <stdint.h>
extern int nv_layout_active;
const unsigned char *nv_layout_take(int width, int count, unsigned repeat);

#ifdef NV_LAYOUT_OWNER
#include <time.h>
enum { NV_PACKED = 5582697, NV_NATIVE = 15385854, NV_RUNS = 98327 };
extern const unsigned char nv_packed24[NV_PACKED], nv_native24[NV_NATIVE];
extern const uint32_t nv_runs24[2][NV_RUNS];
int nv_layout_active;
static uint32_t nv_offset, nv_run, nv_left;
#ifdef NVCP_AUDIT
static long long nv_started, nv_verified;
static unsigned nv_spans;
static long long nv_time24(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) nv_bad_format("layout-clock");
    return 1000000000LL*t.tv_sec+t.tv_nsec;
}
#endif

/* Same descriptor as gzdopen. There is no lookup by name, time, size or
   digest alone and no seek on failure. A changed source takes the ordinary
   decoder (including its own bounds, trailer and version checks). */
static int nv_layout_open(int fd, int callback)
{
    const char *flag = getenv("NOVATEX_LAYOUT");
    if (!flag || !strcmp(flag, "0")) return 0;
    const char *reason = "unsupported-mode";
    if (strcmp(flag, "1")) goto fallback;
    reason = "abi";
#if defined(__linux__) && defined(__x86_64__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__ && \
    !defined(WORDS_BIGENDIAN) && !defined(NO_DUMP_SHARE)
    if (sizeof(int) != 4 || sizeof(void *) != 8 || sizeof(smemory_word) != 8 ||
        sizeof(sa_tree_item) != 8 || LOWPART != 128) goto fallback;
    reason = "context";
    if (callback > 0 || ini_version || ready_already != 314159 || nv_layout_active) goto fallback;
#ifdef NVCP_AUDIT
    nv_started = nv_time24();
#endif
    struct stat a, b;
    reason = "source";
    if (fd < 0 || fstat(fd, &a) || !S_ISREG(a.st_mode) || a.st_size != NV_PACKED ||
        lseek(fd, 0, SEEK_CUR) != 0) goto fallback;
    unsigned char buf[32768];
    for (size_t pos = 0; pos < NV_PACKED;) {
        size_t n = NV_PACKED - pos;
        if (n > sizeof(buf)) n = sizeof(buf);
        ssize_t got = pread(fd, buf, n, (off_t)pos);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0 || memcmp(buf, nv_packed24 + pos, (size_t)got)) goto fallback;
        pos += (size_t)got;
    }
    reason = "unstable";
    if (fstat(fd,&b) || a.st_dev != b.st_dev || a.st_ino != b.st_ino || a.st_size != b.st_size ||
        a.st_mtim.tv_sec != b.st_mtim.tv_sec || a.st_mtim.tv_nsec != b.st_mtim.tv_nsec ||
        a.st_ctim.tv_sec != b.st_ctim.tv_sec || a.st_ctim.tv_nsec != b.st_ctim.tv_nsec) goto fallback;
    reason = "image";
    if (crc32(0,nv_native24,NV_NATIVE) != NV_DATA_CRC ||
        crc32(0,(const unsigned char *)nv_runs24,sizeof(nv_runs24)) != NV_RUN_CRC) goto fallback;
    nv_offset = nv_run = 0;
    nv_left = nv_runs24[1][0];
    nv_layout_active = 1;
#ifdef NVCP_AUDIT
    nv_verified = nv_time24();
    nv_spans = 0;
#endif
    return 1;
#endif
  fallback:
    fprintf(stderr,"NovaTeX layout fallback %s\n", reason);
    return 0;
}

/* No decoder switch after the first write to interpreter memory. */
const unsigned char *nv_layout_take(int width, int count, unsigned repeat)
{
    if (!nv_layout_active || nv_run >= NV_RUNS || width < 1 || width > 12 ||
        count < 1 || count >= (1<<24) || !repeat || repeat > nv_left ||
        nv_runs24[0][nv_run] != (((uint32_t)width<<24) | (unsigned)count))
        nv_bad_format("layout-shape");
    uint64_t bytes = (uint64_t)width * count * repeat;
    if (bytes > NV_NATIVE - nv_offset) nv_bad_format("layout-bounds");
    const unsigned char *p = nv_native24 + nv_offset;
    nv_offset += (uint32_t)bytes;
    nv_left -= repeat;
    if (!nv_left && ++nv_run < NV_RUNS) nv_left = nv_runs24[1][nv_run];
#ifdef NVCP_AUDIT
    nv_spans++;
#endif
    return p;
}

static void nv_layout_close(void)
{
    if (!nv_layout_active) return;
    if (nv_offset != NV_NATIVE || nv_run != NV_RUNS || nv_left) nv_bad_format("layout-incomplete");
#ifdef NVCP_AUDIT
    fprintf(stderr,"\nNVLAYOUT %u %u %lld %lld\n",nv_offset,nv_spans,
            nv_verified-nv_started,nv_time24()-nv_verified);
#endif
    nv_layout_active = 0;
}
#endif
