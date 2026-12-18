/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Every position is a real TeX number. Never retain an address, token value,
   eqtb meaning or cursor across a possible callback or frame change. */
static inline int nv_safe(void)
{
    return !interrupt && !lua_active && tracing_macros_par <= 0 && tracing_commands_par <= 0;
}

static inline int nv_input(void)
{
    return istate == token_list && iloc && (token_type == macro || token_type == parameter)
           && nv_safe();
}

static inline int nv_take(void)
{
    while (nv_input()) {
        NV_INC(attempted);
        smemory_word cell = fixmem[iloc];
        halfword t = cell.hhlh, cs = 0, cmd, chr;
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
        NV_INC(reads);
        NV_ADD(contiguous, cell.hhrh == iloc + 1);
        iloc = cell.hhrh;
        cur_cs = cs;
        cur_cmd = cmd;
        cur_chr = chr;
        if (cs) return 1;
        if (cmd == out_param_cmd) {
            NV_INC(substitutions);
            /* Fallback now belongs to the pushed frame, never the placeholder. */
            begin_token_list(param_stack[param_start + chr - 1], parameter);
            continue;
        }
        if (cmd == left_brace_cmd) align_state++;
        else if (cmd == right_brace_cmd) align_state--;
        return 1;
    }
    return 0;
}

static inline void nv_value(void)
{
    cur_tok = cur_cs ? cs_token_flag + cur_cs : token_val(cur_cmd, cur_chr);
}

static inline void nv_scan_token(void)
{
    no_new_control_sequence = false;
    if (nv_take()) {
        no_new_control_sequence = true;
        nv_value();
        NV_INC(scan_take);
    } else {
        get_token();
    }
}

static inline int nv_expanded(void)
{
    while (nv_take()) {
        if (cur_cmd <= max_command_cmd) {
            nv_value();
            return 1;
        }
        if (cur_cmd >= call_cmd) macro_call();
        else expand();
    }
    return 0;
}

/* A zero delimiter denotes an already consumed opening brace. Otherwise
   accept only a single ordinary delimiter and no groups. Speculate over
   one frame and its unused free prefix, without mutating either. The last
   cell of a group must be a literal right brace. No Lua calls, allocation,
   replacement or output occurs before or during the splice. */
static inline int nv_block(halfword delimiter, halfword *head, halfword *tail, int *words)
{
    int group = !delimiter, depth = group, linear = 1, n;
    halfword pos = iloc, dst = avail, t = 0;
    if (!nv_input() || align_state < 2 || align_state > 0x3fffffff) return 0;
    if (!group && (delimiter >= cs_token_flag ||
        (token_cmd(delimiter) != letter_cmd && token_cmd(delimiter) != other_char_cmd))) return 0;
    for (n = 0; n < 256; ++n) {
        if (!pos) return 0;
        smemory_word cell = fixmem[pos];
        t = cell.hhlh;
        NV_INC(probed);
        if (t == par_token) return 0;
        if (group || t != delimiter) {
            if (!dst) return 0;
            dst = token_link(dst);
        }
        if (!group && t == delimiter) break;
        if (t >= cs_token_flag) {
            halfword cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top || eq_type(cs) >= outer_call_cmd ||
                eq_type(cs) == tab_mark_cmd || eq_type(cs) == car_ret_cmd) return 0;
        } else {
            int cmd = token_cmd(t);
            if (cmd == tab_mark_cmd || cmd == car_ret_cmd || cmd < left_brace_cmd) return 0;
            if (!group && cmd <= right_brace_cmd) return 0;
            if (cmd == left_brace_cmd) depth++;
            if (cmd == right_brace_cmd && --depth == 0) break;
        }
        linear &= cell.hhrh == pos + 1;
        pos = cell.hhrh;
    }
    if (n == 256 || (group && !dst) || interrupt) return 0;

    /* Consume interior values directly into the final argument nodes.
       Their free links already describe the required order. The preflight
       proves when the source also permits unit-stride addressing. */
    halfword source = iloc, first_cell = group ? token_link(avail) : avail;
    halfword target = first_cell, last_cell = null;
    for (int j = 0; j < n; ++j) {
        set_token_info(target, token_info(source));
        last_cell = target;
        target = token_link(target);
        source = linear ? source + 1 : token_link(source);
    }
    NV_CHECK(source == pos && target == dst);
    if (n) set_token_link(last_cell, null);
    set_token_link(temp_token_head, avail);
    if (group) {
        /* Match the two freed brace cells, their old values, scratch link
           and even the next allocation number observed by Lua. */
        set_token_info(avail, cur_tok);
        set_token_info(dst, t);
        set_token_link(avail, dst);
        align_state--;
        NV_INC(groups);
    } else {
        if (!n) set_token_link(temp_token_head, null);
        avail = dst;
        NV_INC(delimited);
    }
    dyn_used += n;
    *head = n ? first_cell : null;
    *tail = last_cell;
    *words = n;
    iloc = token_link(pos);
    cur_tok = t;
    cur_cs = 0;
    cur_cmd = token_cmd(t);
    cur_chr = token_chr(t);
    no_new_control_sequence = true;
    NV_ADD(scanned, n + 1);
    NV_ADD(copies, n);
    NV_ADD(interior, n);
    NV_ADD(linear, linear ? n : 0);
    return 1;
}
