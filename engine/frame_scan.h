/* SPDX-License-Identifier: GPL-2.0-or-later */
/* After the writer macros. Advance only on a real r/s step. A delimiter
   overlap may rewind r, in which case we keep the original matching loop. */
static inline halfword ft_match(struct ft_cursor *ticket, halfword owner, halfword pos, int link)
{
    if (ft.scan && ticket->generation) {
        const struct ft_segment *seg = ft_view((unsigned)owner & (FT_SLOTS - 1));
        unsigned at = ticket->at;
        if (seg->generation == ticket->generation && at < seg->body &&
            seg->words[at].number == pos && !lua_active) {
            halfword result = link ? seg->words[at + 1].number : seg->words[at].value;
#ifdef NVCP_AUDIT
            if (result != (link ? token_link(pos) : token_info(pos))) abort();
#endif
            ticket->at += link;
            FT_COUNT(template_hits);
            return result;
        }
        /* ft_enter resets the offset and ft_current rechecks the body. */
        ticket->at = FT_WIDTH;
    }
    if (link) FT_COUNT(template_links);
    else FT_COUNT(template_values);
    return link ? token_link(pos) : token_info(pos);
}

static inline void ft_parameter(halfword first)
{
    struct ft_cursor param = {0, 0};
    if (ft.scan && first > 0 && !lua_active && token_type == macro &&
        (unsigned)input_ptr < FT_DEPTH && cur_chr >= 1 && cur_chr <= 9) {
        const struct ft_segment *caller = ft_view((unsigned)istart & (FT_SLOTS - 1));
        if (caller->generation && caller->generation == ft.inputs[input_ptr].generation &&
            (caller->repeated & (1u << cur_chr)) && token_link(first)) {
            const struct ft_segment *arg = ft_view((unsigned)-first & (FT_SLOTS - 1));
            if (arg->generation && arg->owner == -first) {
                param.generation = arg->generation;
                FT_COUNT(shared);
            } else {
                FT_COUNT(arg_install);
                param.generation = ft_install(cp_reverse, fixmem, (size_t)fix_mem_end + 1,
                                              -first, first, end_match_token);
                if (!param.generation) FT_COUNT(arg_reject);
            }
        }
    }
    begin_token_list(first, parameter);
    if ((unsigned)input_ptr < FT_DEPTH) ft.inputs[input_ptr] = param;
}

/* No side effects on TeX until the last precondition. The opening brace
   of an undelimited argument has been consumed by get_token. Only splice
   an already linked free prefix when the group ends in this input frame.
   Scratch is bounded and no callback or allocation can occur here. */
static inline int ft_group(halfword *arg, halfword *opening)
{
    const struct ft_segment *seg;
    halfword pos, dst, t, depth = 1;
    unsigned start, n;
    if (istate != token_list || (token_type != macro && token_type != parameter) ||
        !iloc || !avail || interrupt || lua_active || tracing_macros_par > 0 ||
        tracing_commands_par > 0 || align_state < 2 || align_state > 0x3fffffff ||
        ((unsigned)temp_token_head < (1u << 20) && cp_reverse[temp_token_head]))
        return 0;
    seg = ft_current();
    start = seg ? ft.inputs[input_ptr].at : 0;
    pos = iloc;
    dst = avail;
    for (n = 0; n < FT_WIDTH; ++n) {
        if (!dst || !pos || ((unsigned)dst < (1u << 20) && cp_reverse[dst]))
            return 0;
        ft.ids[n] = dst;
        dst = token_link(dst);
        if (seg) {
            unsigned i = start + n;
            if (i >= seg->len) return 0;
            t = seg->words[i].value;
#ifdef NVCP_AUDIT
            if (pos != seg->words[i].number || token_info(pos) != t ||
                token_link(pos) != (i + 1 < seg->len ? seg->words[i + 1].number : null)) abort();
#endif
            pos = i + 1 < seg->len ? seg->words[i + 1].number : null;
        } else {
            t = token_info(pos);
            pos = token_link(pos);
            ft.values[n] = t;
            FT_COUNT(group_reads);
        }
        if (t == par_token) return 0;
        if (t >= cs_token_flag) {
            halfword cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top || eq_type(cs) >= outer_call_cmd ||
                eq_type(cs) == tab_mark_cmd || eq_type(cs) == car_ret_cmd) return 0;
        } else {
            int cmd = token_cmd(t);
            if (cmd == tab_mark_cmd || cmd == car_ret_cmd || cmd < left_brace_cmd) return 0;
            if (cmd == left_brace_cmd) depth++;
            if (cmd == right_brace_cmd && --depth == 0) break;
        }
    }
    if (n == FT_WIDTH || !dst || ((unsigned)dst < (1u << 20) && cp_reverse[dst]))
        return 0;
    /* ft.ids[0], interior 1..n, dst (closing), remaining free list.
       TeX would release closing then opening. Preserve the old values
       in both free cells, the scratch head and the next observable ID. */
    *opening = avail;
    *arg = n ? ft.ids[1] : null;
    set_token_link(temp_token_head, avail);
    set_token_info(avail, cur_tok);
    for (unsigned j = 0; j < n; ++j) {
        set_token_info(ft.ids[j + 1], seg ? seg->words[start + j].value : ft.values[j]);
        FT_COUNT(copies);
    }
    set_token_info(dst, t);
    if (n) {
        set_token_link(ft.ids[n], null);
        set_token_link(avail, dst);
    }
    dyn_used += n;
    if (seg) ft.inputs[input_ptr].at += n + 1;
    iloc = pos;
    cur_tok = t;
    cur_cs = 0;
    cur_cmd = right_brace_cmd;
    cur_chr = token_chr(t);
    no_new_control_sequence = true;
    align_state--;
#ifdef NVCP_AUDIT
    ft.scanned += n + 1;
    ft.allocations += n;
    ft.groups++;
    ft.interiors += n;
    if (seg) {
        ft.requests += n + 1;
        ft.hits += n + 1;
    } else ft.list_reads += n + 1;
#endif
    return 1;
}
