/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included after ptexlib.h in every translation unit accessing token cells.
   Read macros are const so an unconverted direct assignment is a build error. */
#include <stddef.h>
#include <stdint.h>
_Static_assert(sizeof(smemory_word) == 8 && offsetof(smemory_word, hhlh) == 0 &&
               offsetof(smemory_word, hhrh) == 4 && sizeof(halfword) == 4, "token ABI");
extern uint64_t *cp_reverse;
void cp_span_begin(void *, const smemory_word *, size_t, int32_t, int32_t);
void cp_span_write(void *, size_t);
int32_t cp_span_fetch(void *, int32_t, int32_t, smemory_word *);

static inline smemory_word *cp_edit(unsigned pos)
{
    if (cp_reverse && pos < (1u << 20) && cp_reverse[pos])
        cp_span_write(cp_reverse, pos);
    return &fixmem[pos];
}

#undef token_info
#undef token_link
#undef set_token_info
#undef set_token_link
#undef free_avail
#undef fast_get_avail
#undef set_token_ref_count
#undef add_token_ref
#undef store_new_token
#undef fast_store_new_token

#define token_info(a) (((const smemory_word *)fixmem)[(a)].hhlh)
#define token_link(a) (((const smemory_word *)fixmem)[(a)].hhrh)
#define cp_value(a) (cp_edit(a)->hhlh)
#define cp_link(a) (cp_edit(a)->hhrh)
#define set_token_info(a,b) (cp_value(a) = (b))
#define set_token_link(a,b) (cp_link(a) = (b))
#define set_token_ref_count(a,b) set_token_info(a,b)
#define add_token_ref(a) (cp_value(a)++)
#define free_avail(A) do { cp_link(A) = avail; avail = (A); decr(dyn_used); } while (0)
#define fast_get_avail(A) do { \
    (A) = avail; \
    if ((A) == null) { (A) = get_avail(); } \
    else { avail = token_link(A); cp_link(A) = null; incr(dyn_used); } \
} while (0)
#define store_new_token(a) do { \
    q = get_avail(); cp_link(p) = q; cp_value(q) = (a); p = q; \
} while (0)
#define fast_store_new_token(a) do { \
    fast_get_avail(q); cp_link(p) = q; cp_value(q) = (a); p = q; \
} while (0)
