/* SPDX-License-Identifier: GPL-2.0-or-later */
/* After the ordinary checkpoint backend, same translation unit. */
int nv_watching;
unsigned char nv_local[sup_max_in_open+1];
static int nv_revoked;
void nv_deny(const char *reason)
{
    if (nv_watching && !nv_revoked) {
        char message[96];
        nv_revoked = 1;
        project_opaque = 1;
        snprintf(message, sizeof(message), "DENY %s", reason);
        cp_send(message);
    }
}

/* The whole private cache namespace is guarded, independently of the
   recorder. Only canonical regular files are eligible inside it. */
int nv_aux_input(const char *name)
{
    const char *dot = strrchr(cp_entry, '.'), *ext;
    const char *cache = getenv("TEXMFVAR");
    if (*name == '/' && cache && *cache == '/' && !strncmp(name, cache, strlen(cache)) &&
        name[strlen(cache)] == '/') {
        char resolved[PATH_MAX];
        struct stat st;
        return realpath(name, resolved) && !strcmp(resolved, name) && !stat(name, &st)
            && S_ISREG(st.st_mode) && st.st_nlink == 1;
    }
    if (!strncmp(name, "./", 2)) name += 2;
    ext = strrchr(name, '.');
    return dot && ext && ext-name == dot-cp_entry && !strncmp(name, cp_entry, ext-name)
        && (!strcmp(ext, ".aux") || !strcmp(ext, ".out") || !strcmp(ext, ".toc"));
}

static void nv_opening(const char *name)
{
    const char *ext, *dot;
    if (!nv_watching) return;
    NV_EVENT(opens);
    if (!name) { nv_deny("unknown-output"); return; }
    if (!strncmp(name, "./", 2)) name += 2;
    ext = strrchr(name, '.');
    dot = strrchr(cp_entry, '.');
    if (!ext || !dot || ext-name != dot-cp_entry || strncmp(name, cp_entry, ext-name) ||
        (strcmp(ext, ".aux") && strcmp(ext, ".out") && strcmp(ext, ".toc") &&
         strcmp(ext, ".log") && strcmp(ext, ".pdf") && strcmp(ext, ".fls")))
        nv_deny("unknown-output");
}

#ifdef NVCP_AUDIT
struct nv_events nv_events;
void nv_report(void)
{
    char message[384];
    struct nv_events e = nv_events;
    snprintf(message, sizeof(message), "EVENTS %lu %lu %lu %lu %lu %lu %lu %lu %lu %lu %lu %lu",
             e.lines, e.physical, e.active_tokens, e.expansions, e.internals, e.extensions,
             e.callbacks, e.registrations, e.opens, e.writes, e.captures, e.lua_chunks);
    cp_send(message);
}
#endif
