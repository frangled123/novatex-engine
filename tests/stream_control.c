/* SPDX-License-Identifier: GPL-2.0-or-later */
/* A tiny numbered arena for the production decoder. Deliberately use a
   non-contiguous free list, and share the command code for #1 and \cr. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
typedef int halfword;
typedef struct {int hhlh, hhrh;} smemory_word;
enum { null, left_brace_cmd, right_brace_cmd, tab_mark_cmd = 4, car_ret_cmd = 5,
       out_param_cmd = 5, token_list, macro, parameter, outer_call_cmd = 150,
       cs_token_flag = 2000, eqtb_top = 10, par_token = 2005, right_brace_limit = 300 };
static smemory_word fixmem[2050];
static int nv_live, nv_fused, ini_version, ready_already, interrupt, guarded, meaning;
static int istate = token_list, token_type, iloc, avail, dyn_used, align_state, param_start;
static int cur_tok, cur_cmd, cur_cs, cur_chr, no_new_control_sequence, param_ptr = 1;
static int param_stack[1], slow, pushes;
#define token_info(j) fixmem[j].hhlh
#define token_link(j) fixmem[j].hhrh
#define set_token_info(j,k) (token_info(j)=(k))
#define set_token_link(j,k) (token_link(j)=(k))
#define token_cmd(t) ((t)/100)
#define token_chr(t) ((t)%100)
#define eq_type(j) meaning
#define equiv(j) (meaning+20)
#define nv_safe() (!interrupt && !guarded)
static void begin_token_list(int p, int kind) {
    assert(cur_cmd == out_param_cmd && !cur_cs && cur_chr == 1);
    pushes++;
    token_type = kind;
    iloc = p;
}
static void get_token(void) {
    assert(!no_new_control_sequence);
    slow++;
    no_new_control_sequence = true;
}
#include "stream30.h"

static void reset(int size, int capacity, int end) {
    memset(fixmem, 0, sizeof(fixmem));
    iloc = 1;
    token_type = macro;
    avail = capacity ? 1000 : 0;
    slow = pushes = dyn_used = guarded = interrupt = 0;
    align_state = 1000;
    for (int i = 1; i <= size; i++)
        fixmem[i] = (smemory_word){1100 + i % 90, i+1};
    if (end) token_info(size+1) = end;
    else token_link(size) = 0;
    for (int i = 0; i < capacity; i++)
        token_link(1000+i*2) = i+1 < capacity ? 1002+i*2 : 0;
}

int main(void) {
    for (int n = 1; n <= 300; ++n) {
        for (int free_count = 0; free_count <= n+1; free_count++) {
            reset(n, free_count, 1234);
            int p = 900, m = 2;
            nv30_scan(&p, 1234, &m);
            int k = free_count < n ? free_count : n;
            assert(!slow && dyn_used == k && m == 2+k && no_new_control_sequence);
            assert(cur_tok == token_info(k+1) && iloc == token_link(k+1));
            assert(avail == (free_count > k ? 1000+2*k : 0));
            int j = 900;
            for (int i = 0; i < k; ++i) {
                j = token_link(j);
                assert(j == 1000+2*i && token_info(j) == token_info(i+1));
            }
            assert(p == j && !token_link(p));
        }
    }
    for (int i = 0; i < 3; ++i) {
        int p = 900;
        reset(257, 270, i == 0 ? 0 : i == 1 ? 2001 : 405);
        meaning = outer_call_cmd;
        nv30_scan(&p, par_token, NULL);
        assert(slow && iloc == (i ? 258 : 0) && dyn_used == 257 && !token_link(p));
        assert(cur_tok == token_info(257) && avail == 1514);
    }
    int p = 900, value;
    reset(2, 8, 501);
    param_stack[0] = 700;
    fixmem[700] = (smemory_word){1166, 701};
    token_info(701) = 213;
    nv30_scan(&p, par_token, NULL);
    assert(pushes == 1 && !slow && !iloc && cur_tok == 213 && align_state == 999);
    assert(dyn_used == 3 && token_info(p) == 1166 && !token_link(p));
    reset(0, 5, 501);
    param_stack[0] = 0;
    nv30_scan(NULL, 0, NULL);
    assert(pushes == 1 && slow && !iloc && token_type == parameter);
    reset(0, 5, 2001);
    meaning = car_ret_cmd;
    assert(!nv30_next(&value, NULL, 0, NULL) && iloc == 1 && !pushes);
    for (int i = 0; i < 2; i++) {
        iloc = 1;
        meaning = 11+i;
        assert(nv30_next(&value, NULL, 0, NULL));
        assert(value == 2001 && cur_cs == 1 && cur_cmd == meaning && cur_chr == meaning+20);
    }
    for (int i = 0; i < 3; ++i) {
        reset(5, 7, par_token);
        interrupt = !i;
        guarded = i == 1;
        if (i == 2) token_type = 0;
        nv30_scan(&p, par_token, NULL);
        assert(slow && avail == 1000 && !dyn_used && iloc == 1);
    }
    return 0;
}
