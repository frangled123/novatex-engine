/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Single-thread diagnostic for the pinned Lua VM. No debug hook, Lua call,
   registry entry or replacement loader. Use only with the reviewed sources. */
extern int nv14_enabled, nv14_active;
void nv14_enter(const char *, const char *, const void *);
void nv14_leave(const char *, unsigned long);
void nv14_lua(const void *, const char *, int);
void nv14_tail(const void *, const void *);
void nv14_return(const void *);
void nv14_open(const void *);
void nv14_read(const void *);
void nv14_data(const void *, unsigned long);
void nv14_match(const void *, unsigned long);
void nv14_path(int);
void nv14_dir(const char *);
void nv14_scanned(int, unsigned long);

#define NV14_IN(kind, name) do { if (nv14_active) nv14_enter(kind, name, 0); } while (0)
#define NV14_OUT(kind, bytes) do { if (nv14_active) nv14_leave(kind, bytes); } while (0)

#ifdef NV14_COLLECTOR
#include <errno.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define NV14_LIMIT 8192
struct nv14_search {
    unsigned long long db, exact, first, repeat, repeated_open;
    unsigned long db_calls, checks, attempts[2], opened[2], entries[2];
};

struct nv14_event {
    const char *kind;
    const void *frame;
    unsigned long long start, end;
    unsigned long value;
    int parent;
    struct nv14_search path;
    char name[96];
};

int nv14_enabled = -1, nv14_active;
static int nv14_top, nv14_count, nv14_bad;
static struct nv14_event nv14_events[NV14_LIMIT + 1];

static unsigned long long nv14_now(void)
{
    int saved = errno;
    struct timespec stamp = {0, 0};
    if (clock_gettime(CLOCK_MONOTONIC, &stamp)) nv14_bad = 1;
    errno = saved;
    return (unsigned long long)stamp.tv_sec * 1000000000ULL + stamp.tv_nsec;
}

/* Aggregate directory work in its enclosing search. Do not emit a timed
   event for every candidate, nor cache any result for Kpathsea. */
static int nv14_phase, nv14_repeat;
static unsigned long long nv14_start;
static char nv14_previous[4096];

void nv14_path(int phase)
{
    struct nv14_search *p = &nv14_events[nv14_top].path;
    if (phase == 3) {
        p->checks++;
    } else if (phase == 4) {
        nv14_previous[0] = 0;
    } else if (phase) {
        if (nv14_phase) nv14_bad = 1;
        nv14_phase = phase;
        nv14_start = nv14_now();
    } else {
        unsigned long long ns = nv14_now() - nv14_start;
        if (nv14_phase == 1) {
            p->db_calls++;
            p->db += ns;
        } else if (nv14_phase == 2) p->exact += ns;
        else nv14_bad = 1;
        nv14_phase = 0;
    }
}

void nv14_dir(const char *dir)
{
    if (nv14_phase || strlen(dir) >= sizeof(nv14_previous)) {
        nv14_bad = 1;
        return;
    }
    nv14_repeat = !strcmp(dir, nv14_previous);
    if (!nv14_repeat) strcpy(nv14_previous, dir);
    nv14_phase = 5;
    nv14_start = nv14_now();
}

void nv14_scanned(int opened, unsigned long entries)
{
    struct nv14_search *p = &nv14_events[nv14_top].path;
    unsigned long long ns = nv14_now() - nv14_start;
    if (nv14_phase != 5) nv14_bad = 1;
    nv14_phase = 0;
    if (nv14_repeat) p->repeat += ns;
    else p->first += ns;
    if (nv14_repeat && opened) p->repeated_open += ns;
    p->attempts[nv14_repeat]++;
    p->opened[nv14_repeat] += opened;
    p->entries[nv14_repeat] += entries;
}

static const char *nv14_leaf(const char *path)
{
    const char *p = path ? strrchr(path, '/') : NULL;
    return p ? p + 1 : (path && *path ? path : "-");
}

void nv14_enter(const char *kind, const char *name, const void *frame)
{
    struct nv14_event *e;
    if (nv14_count >= NV14_LIMIT) {
        nv14_bad = 1;
        nv14_active = 0;
        return;
    }
    e = &nv14_events[++nv14_count];
    e->start = nv14_now();
    e->parent = nv14_top;
    e->kind = kind;
    e->frame = frame;
    name = nv14_leaf(name);
    if (strlen(name) >= sizeof(e->name) || strpbrk(name, "\r\n\t ")) nv14_bad = 1;
    else strcpy(e->name, name);
    nv14_top = nv14_count;
}

void nv14_leave(const char *kind, unsigned long value)
{
    struct nv14_event *e = &nv14_events[nv14_top];
    if (!nv14_top || (kind && strcmp(kind, e->kind))) {
        nv14_bad = 1;
        return;
    }
    e->end = nv14_now();
    e->value = value;
    nv14_top = e->parent;
}

/* The optional ffi loader raises a protected error. Restore only the
   diagnostic stack, never the VM. Reject other nonlocal exits. */
static void nv14_unwind(int checkpoint)
{
    struct nv14_event *e = &nv14_events[nv14_top];
    if (nv14_top && !strcmp(e->kind, "run") && !strcmp(e->name, "ffi") && e->parent == checkpoint)
        nv14_leave("run", 1);
    else
        nv14_bad = 1;
}

/* Name the input of a read-all operation without retaining a Lua object.
   A match is attributed only to the most recent identical string address
   and length. Verify the byte count against file evidence independently. */
static uintptr_t nv14_file, nv14_string;
static int nv14_opened, nv14_read_id;
static unsigned long nv14_size;

void nv14_open(const void *file)
{
    nv14_file = (uintptr_t)file;
    nv14_opened = nv14_top;
}

void nv14_read(const void *file)
{
    const char *name = (uintptr_t)file == nv14_file ? nv14_events[nv14_opened].name : "-";
    nv14_enter("data", name, NULL);
}

void nv14_data(const void *subject, unsigned long size)
{
    nv14_string = (uintptr_t)subject;
    nv14_size = size;
    nv14_read_id = nv14_top;
    nv14_leave("data", size);
}

void nv14_match(const void *subject, unsigned long size)
{
    int direct = nv14_string == (uintptr_t)subject && nv14_size == size;
    nv14_enter("match", direct ? nv14_events[nv14_read_id].name : "-", NULL);
    if (direct) nv14_string = 0;
}

/* Source coordinates are checked against the installed files by the driver. */
void nv14_lua(const void *frame, const char *source, int line)
{
    const char *name;
    if (nv14_enabled < 0) {
        const char *v = getenv("NOVATEX_LUA_TRACE");
        nv14_enabled = v && !strcmp(v, "1");
    }
    if (!nv14_enabled || !source) return;
    if (!nv14_active && line != 297) return;
    if (line && line != 297 && line != 274 && line != 215 &&
        line != 1093 && line != 998 && line != 572 && line != 528 && line != 619 &&
        line != 662 && line != 730) return;
    name = nv14_leaf(source[0] == '@' ? source + 1 : source);
    if (!nv14_active) {
        if (!strcmp(name, "luaotfload.lua")) {
            nv14_active = 1;
            nv14_enter("main", name, frame);
        }
    } else if (!line && source[0] == '@') {
        nv14_enter("chunk", name, frame);
    } else if ((line == 1093 || line == 998) && !strcmp(name, "luaotfload-configuration.lua")) {
        nv14_enter("config", name, frame);
    } else if ((line == 572 || line == 528 || line == 619 || line == 662 || line == 730)
               && !strcmp(name, "ltluatex.lua")) {
        nv14_enter("callback", name, frame);
    } else if ((line == 274 && !strcmp(name, "luaotfload.lua")) ||
               (line == 215 && !strcmp(name, "luaotfload-init.lua"))) {
        nv14_enter("init", name, frame);
    }
}

void nv14_tail(const void *new_frame, const void *old_frame)
{
    struct nv14_event *e = &nv14_events[nv14_top];
    if (e->frame == new_frame) e->frame = old_frame;
}

void nv14_return(const void *frame)
{
    while (nv14_top && nv14_events[nv14_top].frame == frame) nv14_leave(NULL, 0);
    if (!nv14_top) {
        int i, saved = errno;
        unsigned long long origin = nv14_events[1].start;
        nv14_active = nv14_enabled = 0;
        fprintf(stderr, "\nNV14 begin %d %d\n", nv14_count, nv14_bad || nv14_phase);
        for (i = 1; i <= nv14_count; ++i) {
            struct nv14_event *e = &nv14_events[i];
            struct nv14_search *p = &e->path;
            fprintf(stderr, "NV14 %d %d %s %s %llu %llu %lu\n", i, e->parent, e->kind,
                    e->name, e->start - origin, e->end - origin, e->value);
            if (p->db_calls || p->checks || p->attempts[0])
                fprintf(stderr, "NV14 path %d %llu %llu %llu %llu %llu %lu %lu %lu %lu %lu %lu %lu %lu\n",
                        i, p->db, p->exact, p->first, p->repeat, p->repeated_open, p->db_calls, p->checks,
                        p->attempts[0], p->attempts[1], p->opened[0], p->opened[1],
                        p->entries[0], p->entries[1]);
        }
        fprintf(stderr, "NV14 end\n");
        errno = saved;
    }
}
#endif
