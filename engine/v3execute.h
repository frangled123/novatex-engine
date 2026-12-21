/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Run in expand.c. Publish the canonical cursor before any transition;
   only the consuming loop can hold a short, local run descriptor. */
#ifdef NVCP_AUDIT
#define V31_RUN(X) X(read) X(planned) X(decoded) X(folded) X(slot_reads) X(scanned) \
    X(grouped) X(delimited) X(emitted) X(called) X(expanded) X(resumed) X(boundary) \
    X(unsafe) X(special) X(align) X(outer) X(changed) X(chain) X(longest)
#define V31_FIELD(k) uint64_t k;
static struct { V31_RUN(V31_FIELD) } v31_e;
#undef V31_FIELD
#define V31E(k,n) (v31_e.k += (n))
static void v31_close_run(void)
{
    if (v31_level != 3) return;
    fputs("\nNVRUN", stderr);
#define V31_PRINT(k) fprintf(stderr, " " #k "=%llu", (unsigned long long)v31_e.k);
    V31_RUN(V31_PRINT)
#undef V31_PRINT
    fputc('\n', stderr);
}
#else
#define V31E(k,n) ((void)0)
#define v31_close_run() ((void)0)
#endif

/* A collision or a partial body only loses the hint. A parameter frame is
   a distinct input, even when its first ID immediately follows the macro. */
static inline struct v31_op v31_instruction(void)
{
    if (token_type == macro) {
        const struct v31_shape *s = v31_bucket(istart);
        if (s->ref == istart && s->state == V31_READY && s->first == token_link(istart)) {
            for (int j = 0; j < s->used; ++j)
                if (s->op[j].start == iloc) return s->op[j];
        }
    }
    return (struct v31_op){0};
}

/* Don't cache eqtb meanings. A control sequence can have the same command
   code as a literal substitution. Only the latter starts a parameter frame. */
static inline int v31_take(halfword *value, int *more)
{
    for (;;) {
        if (istate != token_list || !iloc || (token_type != macro && token_type != parameter)) {
            V31E(boundary, 1);
            return 0;
        }
        if (!nv_safe()) {
            V31E(unsafe, 1);
            return 0;
        }
        struct v31_op op = v31_instruction();
        smemory_word cell = fixmem[iloc];
        halfword t = cell.hhlh, cs = null, cmd, chr;
        int kind = op.kind;
        if (!kind) kind = v31_class(t);
        else if (kind != v31_class(t)) {
            V31E(changed, 1);
            v31_forget(istart);
            return 0;
        }
        if (kind == V31_CS) {
            cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top) {
                V31E(special, 1);
                return 0;
            }
            cmd = eq_type(cs);
            if (cmd >= outer_call_cmd) {
                V31E(outer, 1);
                return 0;
            }
            if (cmd == tab_mark_cmd || cmd == car_ret_cmd) {
                V31E(align, 1);
                return 0;
            }
            chr = equiv(cs);
        } else {
            cmd = token_cmd(t);
            chr = token_chr(t);
            if (cmd == tab_mark_cmd) {
                V31E(align, 1);
                return 0;
            }
            if (kind == V31_OTHER || (kind == V31_SLOT &&
                (token_type != macro || chr < 1 || chr > 9 || param_start + chr > param_ptr))) {
                V31E(special, 1);
                return 0;
            }
        }
        V31E(read, 1);
        if (op.kind) V31E(planned, 1);
        else V31E(decoded, 1);
        iloc = cell.hhrh;
        cur_cs = cs;
        cur_cmd = cmd;
        cur_chr = chr;
        if (kind == V31_SLOT) {
            V31E(slot_reads, 1);
            begin_token_list(param_stack[param_start + chr - 1], parameter);
            continue;
        }
        if (kind == V31_GROUP) {
            if (cmd == left_brace_cmd) ++align_state;
            else --align_state;
        }
        if (more) *more = kind == V31_TEXT && op.length > 1 && iloc == op.start+1 ? op.length-1 : 0;
        *value = t;
        return 1;
    }
}

/* Consume complete ordinary prefixes in one traversal. Never cross a
   delimiter candidate, paragraph, group boundary or partially matched suffix.
   Even a stopped prefix has the same observable last token as get_token. */
static inline void v31_scan(halfword *tail, int *words, halfword stop, halfword *matched)
{
    halfword t;
    int more;
    no_new_control_sequence = false;
    while (v31_take(&t, &more)) {
        cur_tok = t;
        no_new_control_sequence = true;
        if (!tail || t == par_token || t == stop || t < right_brace_limit) {
            V31E(scanned, 1);
            return;
        }
        for (;;) {
            *tail = v31_append(*tail, t);
            ++*words;
            if (matched) {
                ++*matched;
                V31E(delimited, 1);
            } else V31E(grouped, 1);
            if (!more || !iloc || interrupt) break;
            smemory_word cell = fixmem[iloc];
            if (cell.hhlh == stop || v31_class(cell.hhlh) != V31_TEXT) break;
            --more;
            if (cell.hhrh != iloc+1) more = 0;
            iloc = cell.hhrh;
            cur_cs = null;
            cur_cmd = token_cmd(cell.hhlh);
            cur_chr = token_chr(cell.hhlh);
            cur_tok = t = cell.hhlh;
            V31E(read, 1);
            V31E(planned, 1);
            V31E(folded, 1);
        }
        no_new_control_sequence = false;
    }
    get_token();
}

static void v31_match(void);

/* A single loop across decoded macros, nested substitution and expansion.
   Leave cur_tok alone until a command is actually ready for dispatch. */
static inline int v31_dispatch(void)
{
    halfword t;
#ifdef NVCP_AUDIT
    uint64_t length = 0;
#endif
    while (v31_take(&t, NULL)) {
#ifdef NVCP_AUDIT
        if (!length++) V31E(chain, 1);
        if (length > v31_e.longest) v31_e.longest = length;
#endif
        if (cur_cmd <= max_command_cmd) {
            cur_tok = t;
            V31E(emitted, 1);
            return 1;
        }
        if (cur_cmd >= call_cmd) {
            V31E(called, 1);
            if (nv_safe()) v31_match();
            else macro_call();
        } else {
            V31E(expanded, 1);
            expand();
        }
    }
    return 0;
}
