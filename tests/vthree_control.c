/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Test the production primitives with a fragmented allocator and forced OOM. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>

typedef int halfword;
typedef struct { int hhlh, hhrh; } smemory_word;
static smemory_word *fixmem;
enum { null, param_size = 2 };
enum { left_brace_cmd = 1, right_brace_cmd, tab_mark_cmd = 4, out_param_cmd,
       right_brace_limit = 300, match_token = 1300, end_match_token = 1400,
       protected_token, cs_token_flag = 2000 };
#define token_cmd(t) ((t)/100)
#define token_chr(t) ((t)%100)
enum { token_list = 21, macro, parameter, car_ret_cmd = out_param_cmd,
       max_command_cmd = 100, call_cmd = 140, outer_call_cmd = 150, eqtb_top = 20,
       par_token = 2006 };
static int istate = token_list, iloc, istart, token_type, interrupt, guarded, meaning;
static int cur_tok, cur_cmd, cur_cs, cur_chr, no_new_control_sequence, param_start;
static int param_ptr = 1, align_state, slow;
#define eq_type(cs) meaning
#define equiv(cs) (meaning+9)
#define nv_safe() (!interrupt && !guarded)
static void begin_token_list(int p, int kind) { iloc = p; token_type = kind; }
static void get_token(void) { assert(!no_new_control_sequence); ++slow; no_new_control_sequence = true; }
static void macro_call(void) { abort(); }
static void expand(void) { assert(cur_tok == 934 && cur_cmd == 102); meaning = 12; }
static int avail, dyn_used, fix_mem_end, fix_mem_max, param_stack[param_size];
static int ini_version, ready_already, nv_live, nv_fused;
#define token_link(i) fixmem[i].hhrh
#define token_info(i) fixmem[i].hhlh
#define set_token_link(i,n) (token_link(i) = (n))
#define set_token_info(i,n) (token_info(i) = (n))
#define NV_CHECK(expr) assert(expr)

static int nv_exact(smemory_word *mem, size_t n, int p, int last, int count)
{
    for (; count; --count) {
        if (p <= 0 || (size_t)p >= n || (count == 1 && p != last)) return 0;
        p = mem[p].hhrh;
    }
    return !p;
}

static int failures;
static void *allocate(void *p, size_t n)
{
    if (!failures) return realloc(p, n);
    --failures;
    return NULL;
}
static halfword get_avail(void);
#define realloc allocate
#define V31_OWNER
#include "v3store.h"
#undef realloc

static void v31_match(void) { assert(cur_tok == 934 && cur_cmd == call_cmd); meaning = 102; }

static void execution(void)
{
    v31_shapes = calloc(V31_BUCKETS, sizeof(*v31_shapes));
    assert(v31_shapes);
    fix_mem_end = 20;
    fix_mem_max = 100;
    avail = dyn_used = 0;
    istart = 1;
    token_type = macro;
    int values[] = {end_match_token, 1100, 1101, 1102, 1103, 2001, 2001, 2001,
                    501, 104, 204, 405};
    for (int i = 0; i < 12; ++i) {
        token_link(i+1) = i+2;
        token_info(i+2) = values[i];
    }
    token_link(13) = 0;
    assert(!v31_plan(1) && v31_plan(1));
    int tail = 14, words = 0, matched = 0;
    iloc = 3;
    v31_scan(&tail, &words, 1102, &matched);
    assert(cur_tok == 1102 && iloc == 6 && no_new_control_sequence && !slow);
    assert(words == 2 && matched == 2 && token_info(tail) == 1101 && !token_link(tail));
    assert(v31_dispatch() && cur_tok == 1103);
    cur_tok = 934;
    meaning = call_cmd;
    assert(v31_dispatch() && cur_tok == 2001 && cur_cmd == 12 && cur_chr == 21);
    assert(iloc == 10 && !align_state);
    param_stack[0] = 15;
    token_info(15) = 1108;
    token_link(15) = 0;
    assert(v31_dispatch() && cur_tok == 1108 && !iloc && token_type == parameter);
    assert(!v31_dispatch());
    token_type = macro;
    iloc = 11;
    assert(v31_dispatch() && align_state == 1);
    assert(v31_dispatch() && !align_state && iloc == 13);
    assert(!v31_dispatch() && iloc == 13);
    iloc = 7;
    meaning = car_ret_cmd;
    assert(!v31_dispatch() && iloc == 7);
    meaning = outer_call_cmd;
    assert(!v31_dispatch() && iloc == 7);
    meaning = 12;
    interrupt = 1;
    v31_scan(NULL, &words, 0, NULL);
    assert(slow == 1 && iloc == 7 && no_new_control_sequence);
    interrupt = 0;
    param_stack[0] = 0;
    iloc = 10;
    assert(!v31_dispatch() && !iloc && token_type == parameter);
    v31_close_plans();
}

static halfword get_avail(void)
{
    assert(!avail && fix_mem_end == fix_mem_max);
    fix_mem_max += 3;
    fixmem = v31_grow(fix_mem_max + 1u);
    assert(fixmem);
    ++dyn_used;
    return ++fix_mem_end;
}

static void plans(void)
{
    v31_shapes = calloc(V31_BUCKETS, sizeof(*v31_shapes));
    assert(v31_shapes);
    const int words[] = {protected_token, 1100, match_token, 1101, end_match_token,
                         1102, 1103, 501, 2010, 105, 210, 403};
    for (int i = 0; i < 12; ++i) {
        token_link(i+1) = i+2;
        token_info(i+2) = words[i];
    }
    token_link(13) = 0;
    assert(!v31_plan(1));
    const struct v31_shape *s = v31_plan(1);
    assert(s && v31_plan(1) == s && s->arity == 1 && s->prefix == 1 && s->delimited == 1);
    assert(s->pattern == 3 && s->end == 6 && s->used == 5);
    assert(s->op[0].kind == V31_TEXT && s->op[0].length == 2);
    assert(s->op[1].kind == V31_SLOT && s->op[2].kind == V31_CS);
    assert(s->op[3].kind == V31_GROUP && s->op[4].kind == V31_OTHER);
    /* Same head AND first ID after free. A link-only guard would be wrong. */
    v31_forget(1);
    token_info(2) = end_match_token;
    assert(!v31_plan(1) && v31_plan(1)->end == 2);
    token_link(1) = 3;
    assert(!v31_plan(1) && v31_plan(1)->end == 6);
    token_link(1+V31_BUCKETS) = 2;
    assert(!v31_plan(1+V31_BUCKETS) && !v31_plan(1));
    v31_forget(1);
    token_link(1) = 7;
    token_link(13) = 7;
    assert(!v31_plan(1) && !v31_plan(1) && !v31_plan(1));
    assert(v31_bucket(1)->state == V31_REJECTED);
    v31_forget(1);
    assert(!v31_bucket(1)->ref);
    v31_close_plans();
}

int main(void)
{
    fix_mem_end = fix_mem_max = 9;
    fixmem = calloc(10, sizeof(*fixmem));
    v31_slots = calloc(param_size, sizeof(*v31_slots));
    assert(fixmem && v31_slots);
    avail = 3;
    token_link(3) = 7;
    token_link(7) = 2;
    int tail = 1;
    const int ids[] = {3, 7, 2, 10, 11, 12, 13, 14};
    for (int i = 0; i < 8; ++i) {
        tail = v31_append(tail, 20+i);
        assert(tail == ids[i] && !token_link(tail) && dyn_used == i+1);
    }
    assert(v31_capacity == 19 && fix_mem_max == 15);
    v31_install(0, 3, (struct v31_extent){14, 8});
    v31_install(1, 0, (struct v31_extent){0, 0});
    assert(!param_stack[1] && !v31_slots[1].count);
    failures = 2;
    assert(!v31_grow(32) && !failures && v31_capacity == 19);
    failures = 1;
    fixmem = v31_grow(32);
    assert(fixmem && v31_capacity == 32 && !failures);
    avail = 9;
    v31_pop(0);
    assert(!dyn_used && !v31_slots[0].count);
    for (int i = 0; i < 8; ++i) {
        assert(avail == ids[i] && token_info(avail) == 20+i);
        avail = token_link(avail);
    }
    assert(avail == 9);
    free(fixmem);
    free(v31_slots);
    fixmem = calloc(V31_BUCKETS+2, sizeof(*fixmem));
    assert(fixmem);
    plans();
    execution();
    free(fixmem);
    return 0;
}
