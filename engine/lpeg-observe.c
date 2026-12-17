/* SPDX-License-Identifier: GPL-2.0-or-later
   Two independent diagnostics for the pinned Linux x86-64 build. */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#ifdef NV17_SAMPLE
#include <signal.h>
#include <sys/time.h>
#include <ucontext.h>

extern char __executable_start[], etext[];
static volatile sig_atomic_t n, pc[65536];

static void sample(int sig, siginfo_t *info, void *context)
{
    (void)sig;
    (void)info;
    uintptr_t ip = ((ucontext_t *)context)->uc_mcontext.gregs[REG_RIP];
    if (n < 65536) {
        pc[n] = ip >= (uintptr_t)__executable_start && ip < (uintptr_t)etext
              ? (sig_atomic_t)(ip - (uintptr_t)__executable_start) : 0;
        ++n;
    }
}

static void __attribute__((constructor)) start(void)
{
    struct sigaction act = {0}, previous;
    struct itimerval timer = {{0, 1000}, {0, 1000}}, old;
    act.sa_flags = SA_SIGINFO | SA_RESTART;
    act.sa_sigaction = sample;
    sigemptyset(&act.sa_mask);
    if (sigaction(SIGPROF, &act, &previous) || previous.sa_handler != SIG_DFL ||
        setitimer(ITIMER_PROF, &timer, &old) || old.it_value.tv_sec || old.it_value.tv_usec)
        abort();
}

static void __attribute__((destructor)) stop(void)
{
    struct itimerval off = {0};
    struct timespec cpu;
    if (setitimer(ITIMER_PROF, &off, NULL) || n == 65536 ||
        clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &cpu)) abort();
    fprintf(stderr, "\nNV17 pc %ld %d", cpu.tv_sec * 1000000000L + cpu.tv_nsec, n);
    for (int i = 0; i < n; ++i) fprintf(stderr, " %x", pc[i]);
    fputc('\n', stderr);
}
#else
/* Include only in the census copy of lpeg.c. No clocks or per-byte counters. */
static unsigned long compiled, matches, failures, calls, dynamic, captures, eligible_patterns;
static unsigned long has_eligible;
static struct tally {
    unsigned long sites, bytes, stops, bins[6];
} spans[2];

static int classify(const unsigned char *set)
{
    unsigned missing = 0;
    for (int i = 0; i < 32; ++i)
        missing += __builtin_popcount(255u ^ set[i]);
    int eligible = (missing == 1);
    ++spans[eligible].sites;
    has_eligible |= eligible;
    return eligible;
}

static inline void count_span(int eligible, size_t length, int stopped)
{
    struct tally *item = &spans[eligible];
    item->bytes += length;
    item->stops += stopped;
    ++item->bins[length == 0 ? 0 : length < 8 ? 1 : length < 32 ? 2 :
                 length < 256 ? 3 : length < 4096 ? 4 : 5];
}

static void __attribute__((destructor)) report(void)
{
    fprintf(stderr, "\nNV17 counts %lu %lu %lu %lu %lu %lu %lu",
            compiled, eligible_patterns, matches, failures, captures, calls, dynamic);
    for (int k = 0; k < 2; ++k) {
        struct tally *s = &spans[k];
        fprintf(stderr, " %lu %lu %lu", s->sites, s->bytes, s->stops);
        for (int i = 0; i < 6; ++i) fprintf(stderr, " %lu", s->bins[i]);
    }
    fputc('\n', stderr);
}
#endif
