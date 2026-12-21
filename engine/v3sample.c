/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Diagnostic-only Linux x86-64 preload. No loader, allocation or I/O in
   SIGPROF. Never disclose an absolute PC or build path in the receipt. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <ucontext.h>
#if !defined(__linux__) || !defined(__x86_64__)
#error "Requires Linux x86-64 ucontext"
#endif

enum { LIMIT = 65536 };
static volatile sig_atomic_t used, lo[LIMIT], hi[LIMIT];
static uintptr_t image;
static struct sigaction saved;
static void sample(int sig, siginfo_t *info, void *ctx)
{
    (void)sig;
    (void)info;
    uintptr_t pc = ((ucontext_t *)ctx)->uc_mcontext.gregs[REG_RIP];
    sig_atomic_t pos = used;
    if (pos < LIMIT) {
        lo[pos] = (sig_atomic_t)(uint32_t)pc;
        hi[pos] = (sig_atomic_t)(pc >> 32);
        used = pos+1;
    }
}

static int base(struct dl_phdr_info *info, size_t size, void *unused)
{
    (void)size;
    (void)unused;
    if (*info->dlpi_name) return 0;
    image = info->dlpi_addr;
    return 1;
}

static void __attribute__((constructor)) start(void)
{
    struct sigaction act = {0};
    struct itimerval timer = {{0, 1000}, {0, 1000}}, old;
    act.sa_flags = SA_SIGINFO | SA_RESTART;
    act.sa_sigaction = sample;
    sigemptyset(&act.sa_mask);
    if (unsetenv("LD_PRELOAD") || !dl_iterate_phdr(base, NULL) || !image ||
        sigaction(SIGPROF, NULL, &saved) || saved.sa_handler != SIG_DFL ||
        getitimer(ITIMER_PROF, &old) || old.it_value.tv_sec || old.it_value.tv_usec ||
        sigaction(SIGPROF, &act, NULL) || setitimer(ITIMER_PROF, &timer, NULL)) abort();
}

static void __attribute__((destructor)) stop(void)
{
    struct itimerval off = {0};
    struct timespec cpu;
    if (setitimer(ITIMER_PROF, &off, NULL) || used == LIMIT ||
        clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &cpu) || sigaction(SIGPROF, &saved, NULL)) abort();
    FILE *status = fopen("/proc/self/status", "r");
    long rss = 0;
    if (status) {
        char line[256];
        while (fgets(line, sizeof line, status))
            if (sscanf(line, "VmRSS: %ld kB", &rss) == 1) break;
        fclose(status);
    }
#ifdef NV31_LIBC
    /* Dynamic glibc entry points can resolve to hidden implementations.
       Send only library-relative starts, never a process address. */
    const char *const functions[] = {
        "memcpy", "memmove", "memset", "memchr", "memrchr", "memcmp", "mempcpy",
        "strchr", "strrchr", "strcpy", "stpcpy", "strncpy", "strlen", "strnlen",
        "strcmp", "strncmp", "strcasecmp", "strncasecmp", "strcat", "strstr",
        "strspn", "strcspn", "strpbrk", "rawmemchr", "strchrnul", NULL
    };
    fputs("\nNVLIB31", stderr);
    for (int j = 0; functions[j]; j++) {
        void *p = dlsym(RTLD_DEFAULT, functions[j]);
        Dl_info d;
        if (p && dladdr(p, &d) && strstr(d.dli_fname, "/libc.so.6"))
            fprintf(stderr, " %s=%lx", functions[j], (uintptr_t)p-(uintptr_t)d.dli_fbase);
    }
    fputc('\n', stderr);
#endif
    fprintf(stderr, "\nNVPC31 %ld %ld %d", cpu.tv_sec*1000000000L+cpu.tv_nsec, rss, used);
    for (int i = 0; i < used; ++i) {
        uintptr_t pc = (uintptr_t)(uint32_t)hi[i] << 32 | (uint32_t)lo[i];
        Dl_info origin;
        if (!dladdr((void *)pc, &origin)) fputs(" ?", stderr);
        else if ((uintptr_t)origin.dli_fbase == image) fprintf(stderr, " %lx", pc-image);
        else {
            const char *name = strrchr(origin.dli_fname, '/');
#ifdef NV31_LIBC
            if (!origin.dli_sname && name && !strcmp(name+1, "libc.so.6")) {
                fprintf(stderr, " libc.so.6/@%lx", pc-(uintptr_t)origin.dli_fbase);
                continue;
            }
#endif
            fprintf(stderr, " %s/%s", name ? name+1 : origin.dli_fname,
                    origin.dli_sname ? origin.dli_sname : "?");
        }
    }
    fputc('\n', stderr);
}
