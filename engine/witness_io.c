/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Only the private copies of the three Lua 5.3 standard-library objects
   reference these symbols. Never interpose on libc or the user's system. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <locale.h>
#include <errno.h>

extern int nv_watching;
extern void nv_deny(const char *);
extern int nv_aux_input(const char *);
static void stop(const char *why)
{
    if (nv_watching) {
        int error = errno;
        nv_deny(why);
        errno = error;
    }
}

FILE *nv_fopen64(const char *path, const char *mode)
{
    if (nv_watching && ((strcmp(mode, "rb") && strcmp(mode, "r")) || !nv_aux_input(path)))
        stop("lua-file");
    return fopen64(path, mode);
}

#define EFFECT(t, f, params, args, why) \
    t nv_##f params { stop(why); return f args; }
EFFECT(long, random, (void), (), "lua-random")
void nv_srandom(unsigned seed) { stop("lua-random"); srandom(seed); }
EFFECT(time_t, time, (time_t *t), (t), "lua-time")
EFFECT(clock_t, clock, (void), (), "lua-clock")
EFFECT(char *, getenv, (const char *n), (n), "lua-environment")
EFFECT(FILE *, popen, (const char *p, const char *m), (p, m), "lua-pipe")
EFFECT(int, system, (const char *p), (p), "lua-exec")
EFFECT(int, remove, (const char *p), (p), "lua-remove")
EFFECT(int, rename, (const char *p, const char *q), (p, q), "lua-rename")
EFFECT(int, mkstemp64, (char *p), (p), "lua-temporary")
EFFECT(FILE *, tmpfile64, (void), (), "lua-temporary")
EFFECT(char *, setlocale, (int c, const char *s), (c, s), "lua-locale")
