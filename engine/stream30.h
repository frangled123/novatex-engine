/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included in expand.c. One instruction, valid only until the next input
   transition. No pointers into fixmem or meanings survive a TeX or Lua call. */
static int nv_stream30;
#ifdef NVCP_AUDIT
#define NV30_FIELDS(X) X(read) X(substitute) X(execute) X(call) X(expand) \
    X(scan) X(group) X(delimited) X(runs) X(resume) X(boundary) X(guard) X(special)
#define NV30_MEMBER(k) unsigned long k;
static struct { NV30_FIELDS(NV30_MEMBER) } nv30_counts;
#define NV30(k, n) (nv30_counts.k += (n))
static void nv30_report(void)
{
    fputs("\nNVSTREAM", stderr);
#define NV30_PRINT(k) fprintf(stderr, " " #k "=%lu", nv30_counts.k);
    NV30_FIELDS(NV30_PRINT)
    fputc('\n', stderr);
}
#else
#define NV30(k, n) ((void)0)
#endif

void nv_start30(void)
{
    const char *s = getenv("NOVATEX_STREAM");
    if (!s || !strcmp(s, "0")) return;
    if (strcmp(s, "1") || ini_version || ready_already || nv_live || nv_fused ||
        getenv("NOVATEX_CHECKPOINT_FD")) {
        fputs("NovaTeX stream fallback unsupported-mode-or-owner\n", stderr);
        return;
    }
#ifdef NVCP_AUDIT
    if (atexit(nv30_report)) {
        fputs("NovaTeX stream fallback audit\n", stderr);
        return;
    }
#endif
    nv_stream30 = 1;
}

struct nv30_word { halfword value, next, cs, cmd, chr; };

static inline int nv30_ready(void)
{
    if (istate != token_list || !iloc || (token_type != macro && token_type != parameter)) {
        NV30(boundary, 1);
        return 0;
    }
    if (!nv_safe()) {
        NV30(guard, 1);
        return 0;
    }
    return 1;
}

static inline int nv30_decode(halfword pos, struct nv30_word *w)
{
    smemory_word cell = fixmem[pos];
    halfword t = cell.hhlh;
    w->value = t;
    w->next = cell.hhrh;
    if (t >= cs_token_flag) {
        w->cs = t - cs_token_flag;
        if (w->cs <= 0 || w->cs > eqtb_top) return 0;
        w->cmd = eq_type(w->cs);
        if (w->cmd >= outer_call_cmd) return 0;
        w->chr = equiv(w->cs);
    } else {
        w->cs = 0;
        w->cmd = token_cmd(t);
        w->chr = token_chr(t);
        /* car_ret_cmd and out_param_cmd have the same numeric code.
           A literal placeholder is distinct from a control sequence. */
        if (w->cmd == out_param_cmd)
            return token_type == macro && w->chr >= 1 && w->chr <= 9 &&
                   param_start + w->chr <= param_ptr;
    }
    return w->cmd != tab_mark_cmd && w->cmd != car_ret_cmd;
}

static inline void nv30_publish(const struct nv30_word *w)
{
    iloc = w->next;
    cur_cs = w->cs;
    cur_cmd = w->cmd;
    cur_chr = w->chr;
}

/* A null match counter denotes group interior. A null tail forbids
   coalescing, including when the caller just needs an executable command.
   Consume at most one real frame before publishing the cursor. */
static inline int nv30_next(halfword *value, halfword *tail, halfword stop, halfword *matched)
{
    while (nv30_ready()) {
        struct nv30_word w, previous;
        halfword pos = iloc, first = avail, dst = first, last = null, count = 0;
        int decoded;
        for (;;) {
            decoded = pos && !interrupt && nv30_decode(pos, &w);
            if (!decoded || !tail || !dst || w.value == stop || w.value == par_token ||
                w.value < right_brace_limit || (!w.cs && w.cmd == out_param_cmd)) break;
            /* Source and free list are disjoint. Keep the existing free
               links as the final argument links. No call or allocation. */
            set_token_info(dst, w.value);
            last = dst;
            dst = token_link(dst);
            pos = w.next;
            previous = w;
            ++count;
        }
        if (count) {
            set_token_link(*tail, first);
            set_token_link(last, null);
            *tail = last;
            avail = dst;
            dyn_used += count;
            if (matched) {
                *matched += count;
                NV30(delimited, count);
            } else NV30(group, count);
            NV30(read, count);
            NV30(runs, 1);
            /* Preserve the preceding get_token result even if the next
               operation pops a frame, errors or grows the input stack. */
            nv30_publish(&previous);
            cur_tok = previous.value;
        }
        if (!decoded) {
            NV30(resume, count != 0);
            if (pos && !interrupt) NV30(special, 1);
            else if (pos) NV30(guard, 1);
            else NV30(boundary, 1);
            return 0;
        }
        nv30_publish(&w);
        NV30(read, 1);
        if (!w.cs && w.cmd == out_param_cmd) {
            /* Only the placeholder was consumed. Even an empty argument
               belongs to the pushed frame. Do not replay the old frame. */
            NV30(substitute, 1);
            begin_token_list(param_stack[param_start + w.chr - 1], parameter);
            continue;
        }
        if (!w.cs && w.cmd == left_brace_cmd) ++align_state;
        if (!w.cs && w.cmd == right_brace_cmd) --align_state;
        *value = w.value;
        return 1;
    }
    return 0;
}

static inline void nv30_scan(halfword *tail, halfword stop, halfword *matched)
{
    halfword value;
    no_new_control_sequence = false;
    if (nv30_next(&value, tail, stop, matched)) {
        cur_tok = value;
        no_new_control_sequence = true;
        NV30(scan, 1);
    } else get_token();
}
