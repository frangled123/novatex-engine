/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef NV_BOOT_H
#define NV_BOOT_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { NV_PATTERN=1, NV_MODULE=2 };
int nv_allowed(int part);
void nv_boot_finish(void);
extern const unsigned char nv_blob[];
#ifdef NVCP_AUDIT
extern unsigned long nv_patterns_used, nv_caps, nv_modules_used, nv_compiled, nv_declined;
#define NV_NOTE(x) do { x; } while (0)
#else
#define NV_NOTE(x) ((void)0)
#endif
#endif
