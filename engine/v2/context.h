/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef NOVATEX_CONTEXT_H
#define NOVATEX_CONTEXT_H
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>

#define NV2_ABI 0x00020001u
enum nv2_zone { NV_NEST, NV_SAVE, NV_INPUT, NV_PARAM, NV_HASH, NV_EQTB, NV_TOKEN, NV_PLANS };
struct nv2_region { void *data; size_t bytes; };
struct nv2_context {
    uint64_t generation;
    size_t used, limit;
    uint32_t abi, state;
    struct nv2_region slots[8];
};
struct nv2_request { uint32_t slot, width; size_t count; };
uint64_t nv2_start(struct nv2_context *, uint32_t, size_t);
int32_t nv2_reserve(struct nv2_context *, uint64_t, const struct nv2_request *, size_t);
void *nv2_grow(struct nv2_context *, uint64_t, uint32_t, void *, size_t);
int32_t nv2_reset(struct nv2_context *, uint64_t);

extern uint64_t nv2_lease;
extern struct nv2_context nv2_job;
int nv2_enabled(const char *);
void *nv2_tables(size_t, size_t);
void *nv2_tokens(size_t);
void *nv2_extend(void *, size_t);
extern int nv2_c;
extern int32_t *nv2_names;
void nv2_macro_open(void);
void nv2_history_open(void);
int nv2_fetch(int32_t, int32_t, int32_t *, int32_t *);

#ifdef NV2_AUDIT
void nv2_event(unsigned, int32_t, int32_t, int32_t);
void nv2_file(unsigned, const char *, int);
#define NV2_EVENT(...) nv2_event(__VA_ARGS__)
#define NV2_FILE(...) nv2_file(__VA_ARGS__)
extern unsigned long nv2_counts[16];
#define NV2_COUNT(i) (++nv2_counts[i])
#define NV2_LOG(...) fprintf(stderr, __VA_ARGS__)
#else
#define NV2_EVENT(...) ((void)0)
#define NV2_FILE(...) ((void)0)
#define NV2_COUNT(i) ((void)0)
#define NV2_LOG(...) ((void)0)
#endif
#endif
