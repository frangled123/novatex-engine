/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int halfword;
static halfword values[50], links[50];
#define token_info(i) values[i]
#define token_link(i) links[i]
#include "../engine/novatex-tokens.inc"

static void fetch(int depth, int at, int in_lua)
{
    int value = -1, following = -1;
    nv_fetch(depth, 42, at, in_lua, &value, &following);
    assert(value == values[at] && following == links[at]);
}

static void learn(void)
{
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 1, 0);
    fetch(2, 2, 0);
    assert(nv_frames[2].complete);
}

int main(void)
{
    unsigned long long served;
    int i;
    values[1] = 30;
    values[2] = 100;
    links[1] = 2;
    learn();
    assert(nv_enabled && nv_linked == 2 && !nv_served);
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 1, 0);
    nv_tokens_begin(3, 42, 1, 0);
    fetch(3, 1, 0);
    fetch(3, 2, 0);
    fetch(2, 2, 0);
    assert(nv_served == 2);
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 1, 0);
    values[2] = 101;
    fetch(2, 2, 0);
    assert(nv_changed == 1 && nv_served == 3);
    learn();
    nv_tokens_begin(2, 42, 1, 0);
    links[1] = 3;
    fetch(2, 1, 0);
    fetch(2, 3, 0);
    assert(nv_changed == 2 && nv_served == 3);
    links[1] = 2;
    learn();
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 1, 1);
    fetch(2, 2, 0);
    assert(nv_changed == 3 && nv_served == 3);
    /* A partial scan must never become a reusable definition. */
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 1, 0);
    learn();
    assert(nv_served == 3);
    nv_tokens_begin(2, 42, 1, 0);
    fetch(2, 2, 0);
    assert(nv_changed == 4);
    served = nv_served;
    for (i = 1; i <= 33; i++)
        links[i] = i < 33 ? i + 1 : 0;
    nv_tokens_begin(2, 42, 1, 0);
    for (i = 1; i <= 33; i++)
        fetch(2, i, 0);
    assert(!nv_frames[2].complete);
    nv_tokens_begin(nv_depth_limit, 42, 1, 0);
    fetch(nv_depth_limit, 1, 0);
    assert(served == nv_served);
    return 0;
}
