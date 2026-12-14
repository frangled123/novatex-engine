/* SPDX-License-Identifier: GPL-2.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int halfword;
static int kinds[300], links[300];
#define null 0
#define type(p) kinds[p]
#define vlink(p) links[p]
#include "../engine/novatex-nodes.inc"

int main(void)
{
    struct nv_view outer, inner;
    int i;
    nv_nodes_init();
    assert(nv_enabled);
    for (i = 1; i <= 280; ++i) {
        kinds[i] = 3;
        links[i] = i == 280 ? 0 : i + 1;
    }
    nv_build(&outer, 1);
    for (i = 1; i <= 280; ++i) {
        assert(nv_kind(&outer, i) == 3);
        assert(nv_next(&outer, i) == links[i]);
    }
    assert(nv_served == 256 && nv_linked == 24 && nv_invalid == 0);
    nv_build(&outer, 1);
    assert(nv_kind(&outer, 1) == 3);
    links[1] = 34;
    assert(nv_next(&outer, 1) == 34);
    assert(nv_next(&outer, 34) == 35 && nv_invalid == 1 && nv_served == 256);
    nv_build(&outer, 1);
    assert(nv_next(&outer, 1) == 34);
    nv_build(&inner, 34);
    kinds[34] = 2;
    assert(nv_kind(&inner, 34) == 2 && nv_invalid == 2);
    assert(nv_kind(&outer, 34) == 2 && nv_invalid == 3);
    nv_build(&outer, 1);
    assert(nv_next(&outer, 2) == 3 && nv_invalid == 4);
    nv_build(&outer, 1);
    assert(nv_next(&outer, 1) == 34 && nv_kind(&outer, 34) == 2);
    assert(nv_next(&outer, 34) == 35 && nv_served == 259);
    return 0;
}
