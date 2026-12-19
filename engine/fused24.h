/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included once in expand.c. Never retain a pointer across a frame
   transition. No alternate storage or mutation hooks for macro bodies. */
static int nv_fused;
#ifdef NVCP_AUDIT
static unsigned long nv_simple24, nv_args24, nv_words24, nv_slow24, nv_taken24, nv_adjacent24;
static void nv_totals24(void)
{
    fprintf(stderr, "\nNVFUSED %lu %lu %lu %lu %lu %lu\n", nv_simple24, nv_args24,
            nv_words24, nv_slow24, nv_taken24, nv_adjacent24);
}
#define NV_FUSE(x) do { x; } while (0)
#else
#define NV_FUSE(x) ((void)0)
#endif

void nv_start24(void)
{
    const char *s = getenv("NOVATEX_FUSED");
    if (!s || !strcmp(s, "0")) return;
    if (strcmp(s,"1") || ini_version || ready_already || nv_live) {
        fputs("NovaTeX fused fallback unsupported-mode-or-arena\n", stderr);
        return;
    }
#ifdef NVCP_AUDIT
    if (atexit(nv_totals24)) {
        fputs("NovaTeX fused fallback audit\n", stderr);
        return;
    }
#endif
    nv_fused = 1;
}

/* Decode a complete immediate signature and its arguments without changing
   the input, the free list or the scanner. Only literal ungrouped ordinary
   characters in a single real input frame qualify. The slow path owns every
   delimiter, incomplete frame, control sequence, whitespace or error. */
static inline int nv_immediate(void)
{
    if (!nv_safe() || !cur_cs || cur_cmd < call_cmd || cur_cmd >= outer_call_cmd ||
        !cur_chr || eq_type(cur_cs) != cur_cmd || equiv(cur_cs) != cur_chr) return 0;
    halfword ref = cur_chr, next = token_link(ref);
    if (!next) return 0;
    if (token_info(next) == protected_token) next = token_link(next);
    int n = 0;
    halfword pos = iloc, free_node = avail, values[9];
    while (next && token_info(next) != end_match_token) {
        if (token_info(next) < match_token || token_info(next) >= end_match_token ||
            n == 9 || !nv_input() || !pos || !free_node) return 0;
        smemory_word word = fixmem[pos];
        halfword t = word.hhlh;
        if (t < right_brace_limit || t >= cs_token_flag ||
            (token_cmd(t) != letter_cmd && token_cmd(t) != other_char_cmd)) return 0;
        values[n++] = t;
        pos = word.hhrh;
        next = token_link(next);
        free_node = token_link(free_node);
    }
    if (!next || interrupt || param_ptr+n > param_size) return 0;
    halfword name = cur_cs, saved = warning_index;
    int status = scanner_status;
    warning_index = name;
    if (n) {
        scanner_status = matching;
        long_state = cur_cmd;
        for (int j = 0; j < n; j++) {
            halfword q;
            fast_get_avail(q);
            set_token_link(temp_token_head, q);
            set_token_info(q, values[j]);
            pstack[j] = q;
        }
        NV_CHECK(avail == free_node);
        iloc = pos;
        cur_cs = null;
        cur_tok = values[n-1];
        cur_cmd = token_cmd(cur_tok);
        cur_chr = token_chr(cur_tok);
        no_new_control_sequence = true;
        NV_FUSE(nv_args24++; nv_words24 += n);
    } else NV_FUSE(nv_simple24++);
    /* Preserve the exact stack pop, refcount and argument reclamation order. */
    while (istate == token_list && iloc == null && token_type != v_template) end_token_list();
    begin_token_list(ref, macro);
    iname = name;
    iloc = token_link(next);
    if (n) {
        if (max_param_stack < param_ptr+n) max_param_stack = param_ptr+n;
        for (int j = 0; j < n; j++) param_stack[param_ptr+j] = pstack[j];
        param_ptr += n;
    }
    scanner_status = status;
    warning_index = saved;
    return 1;
}

/* No look-ahead past an expansion. nv_take follows live links and resolves
   every control sequence against the current equivalents. */
static inline int nv_chain24(void)
{
    while (nv_input()) {
        NV_FUSE(nv_adjacent24 += token_link(iloc) == iloc + 1);
        if (!nv_take()) break;
        NV_FUSE(nv_taken24++);
        if (cur_cmd <= max_command_cmd) {
            nv_value();
            return 1;
        }
        if (cur_cmd < call_cmd) expand();
        else if (!nv_immediate()) macro_call();
        else {
#ifdef NVCP_AUDIT
            extern long cp_macros;
            cp_macros++;
#endif
        }
    }
    return 0;
}
