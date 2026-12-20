/* SPDX-License-Identifier: GPL-2.0-or-later */
/* The scratch array lives for one argument. No definition, delimiter,
   eqtb entry, meaning or free-list cursor survives a frame transition. */
static int nv_arguments27, nv_once27;
#ifdef NVCP_AUDIT
static unsigned long nv_bound27[3], nv_copied27, nv_refused27, nv_retry27, nv_direct27;
#define NV_COUNT27(x) do { x; } while (0)
static void nv_totals27(void)
{
    fprintf(stderr, "\nNVARG %lu %lu %lu %lu %lu %lu %lu\n",
            nv_bound27[0],nv_bound27[1],nv_bound27[2],nv_copied27,nv_refused27,nv_retry27,nv_direct27);
}
#else
#define NV_COUNT27(x) ((void)0)
#endif

/* Called after arena and fused setup. "once" is a controlled intervention:
   it changes only whether F tries an immediate macro twice on rejection. */
void nv_arg_start27(int fused)
{
    const char *s = getenv("NOVATEX_ARGUMENTS");
    int on = s && !strcmp(s, "1"), once = s && !strcmp(s, "once");
    if (s && strcmp(s, "0") && ((!on && !once) || nv_live || ini_version ||
                                ready_already || once != !!fused)) {
        fputs("NovaTeX arguments fallback mode-or-context\n", stderr);
        return;
    }
#ifdef NVCP_AUDIT
    if ((on || fused) && atexit(nv_totals27)) {
        fputs("NovaTeX arguments fallback audit\n", stderr);
        return;
    }
#endif
    nv_arguments27 = on;
    nv_once27 = once;
}

/* The caller has consumed a match token, with matching scanner state and
   an empty temp_token_head. Either finish a whole argument in one physical
   input frame, or return with every TeX variable exactly as it was. */
static int nv_argument27(halfword *pattern, halfword *head)
{
    enum { limit = 48 };
    struct { halfword dst, value; } packet[limit];
    halfword r = *pattern, src = iloc, dst = avail, left = null, separator = null;
    halfword t, cs, cmd, chr;
    int depth = 0, count = 0;
    if (!nv_input() || !r || align_state < 2 || align_state > 0x3fffffff) return 0;
    halfword match = token_info(r);
    if (match < match_token || match > end_match_token) {
        if (match >= cs_token_flag ||
            (token_cmd(match) != letter_cmd && token_cmd(match) != other_char_cmd)) return 0;
        r = token_link(r);
        if (!r || token_info(r) < match_token || token_info(r) > end_match_token) return 0;
        separator = match;
    }
    for (;;) {
        if (!src) return 0;
        smemory_word cell = fixmem[src];
        src = cell.hhrh;
        t = cell.hhlh;
        if (t == par_token || (!separator && !depth && t == space_token)) return 0;
        cs = null;
        if (t >= cs_token_flag) {
            cs = t - cs_token_flag;
            if (cs <= 0 || cs > eqtb_top) return 0;
            cmd = eq_type(cs);
            chr = equiv(cs);
            if (cmd >= outer_call_cmd || cmd == tab_mark_cmd || cmd == car_ret_cmd) return 0;
        } else {
            cmd = token_cmd(t);
            chr = token_chr(t);
            if (cmd < left_brace_cmd || cmd == tab_mark_cmd || cmd == out_param_cmd) return 0;
            if (separator && t == separator) break;
            if (cmd == left_brace_cmd) {
                if (separator) return 0;
                if (++depth == 1) {
                    if (!dst) return 0;
                    left = dst;
                    dst = token_link(dst);
                    continue;
                }
            } else if (cmd == right_brace_cmd) {
                if (!depth) return 0;
                if (!--depth) break;
            }
        }
        if (!dst || count == limit) return 0;
        packet[count].dst = dst;
        packet[count++].value = t;
        dst = token_link(dst);
        if (!depth && !separator) break;
    }
    if (interrupt || (left && !dst)) return 0;

    /* Preserve both freed brace cells and the scratch link. Interior links
       already have the allocation order a series of get_avail calls gives. */
    for (int j = 0; j < count; ++j)
        set_token_info(packet[j].dst, packet[j].value);
    *head = count ? packet[0].dst : null;
    if (count) set_token_link(packet[count-1].dst, null);
    if (left) {
        set_token_info(left, token_info(iloc));
        set_token_info(dst, t);
        set_token_link(left, dst);
        set_token_link(temp_token_head, left);
    } else {
        set_token_link(temp_token_head, *head);
        avail = dst;
    }
    dyn_used += count;
    *pattern = r;
    iloc = src;
    cur_tok = t;
    cur_cmd = cmd;
    cur_chr = chr;
    cur_cs = cs;
    no_new_control_sequence = true;
    NV_COUNT27(nv_bound27[left ? 1 : separator ? 2 : 0]++; nv_copied27 += count);
    return 1;
}
