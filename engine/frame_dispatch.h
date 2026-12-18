/* SPDX-License-Identifier: GPL-2.0-or-later */
/* One ordinary get_next result. A parameter consumes the placeholder and
   *then* pushes the real frame. Any subsequent miss restarts at that frame,
   never at the already consumed placeholder. */
static inline int ft_take(void)
{
    while (istate == token_list && iloc && (token_type == macro || token_type == parameter) &&
           !interrupt && !lua_active && tracing_macros_par <= 0 && tracing_commands_par <= 0) {
        const struct ft_segment *seg = ft_current();
        unsigned at;
        halfword t, cs = 0, cmd, chr, next;
        if (!seg) break;
        at = ft.inputs[input_ptr].at;
        t = seg->words[at].value;
        if (t >= cs_token_flag) {
            cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top) break;
            cmd = eq_type(cs);
            if (cmd >= outer_call_cmd || cmd == tab_mark_cmd || cmd == car_ret_cmd) break;
            chr = equiv(cs);
        } else {
            cmd = token_cmd(t);
            chr = token_chr(t);
            if (cmd == tab_mark_cmd || (cmd == out_param_cmd &&
                (token_type != macro || chr < 1 || chr > 9 || param_start + chr > param_ptr))) break;
        }
        next = at + 1 < seg->len ? seg->words[at + 1].number : null;
#ifdef NVCP_AUDIT
        if (token_info(iloc) != t || token_link(iloc) != next) abort();
#endif
        iloc = next;
        ft.inputs[input_ptr].at = at + 1;
        FT_COUNT(requests);
        FT_COUNT(hits);
        FT_COUNT(direct);
        cur_cs = cs;
        cur_cmd = cmd;
        cur_chr = chr;
        if (cs) return 1;
        if (cmd == out_param_cmd) {
            FT_COUNT(substitute);
            ft_parameter(param_stack[param_start + chr - 1]);
            continue;
        }
        if (cmd == left_brace_cmd) align_state++;
        else if (cmd == right_brace_cmd) align_state--;
        return 1;
    }
    return 0;
}

static inline void ft_token_value(void)
{
    cur_tok = cur_cs ? cs_token_flag + cur_cs : token_val(cur_cmd, cur_chr);
}

static inline void ft_scan_token(void)
{
    if (ft.dispatch && cp_reverse) {
        no_new_control_sequence = false;
        if (ft_take()) {
            no_new_control_sequence = true;
            ft_token_value();
            FT_COUNT(scan_direct);
            return;
        }
    }
    get_token();
}

/* The caller has more input, so macro_call would not pop any levels.
   Preserve the real reference count and parameter base even on this path. */
static inline int ft_push_simple(void)
{
    halfword owner = cur_chr;
    const struct ft_segment *seg;
    if (!iloc || owner <= 0 || input_ptr >= stack_size ||
        (unsigned)input_ptr + 1 >= FT_DEPTH || interrupt || lua_active) return 0;
    seg = ft_view((unsigned)owner & (FT_SLOTS - 1));
    if (seg->owner != owner || !seg->generation || seg->words[0].number != token_link(owner) ||
        !(seg->body == 1 || (seg->body == 2 && seg->words[0].value == protected_token))) return 0;
#ifdef NVCP_AUDIT
    extern long cp_macros;
    cp_macros++;
    if (token_info(seg->words[seg->body-1].number) != end_match_token ||
        token_link(seg->words[seg->body-1].number) != seg->words[seg->body].number) abort();
#endif
    FT_COUNT(calls);
    FT_COUNT(reuse);
    FT_COUNT(simple);
    begin_token_list(owner, macro);
    iname = cur_cs;
    iloc = seg->words[seg->body].number;
    ft.inputs[input_ptr] = (struct ft_cursor){seg->generation, seg->body};
    return 1;
}

/* Shared by get_x_token and the main control loop. Stop exactly at an
   executable command. The original interrupt/tracing checks and jump table
   still execute once, with current mode and freshly resolved meaning. */
static inline int ft_pipeline(void)
{
    while (ft_take()) {
        FT_COUNT(expansion);
        if (cur_cmd <= max_command_cmd) {
            ft_token_value();
            FT_COUNT(delivered);
            return 1;
        }
        if (cur_cmd >= call_cmd) {
            if (!ft_push_simple()) macro_call();
        } else {
            expand();
        }
    }
    return 0;
}
