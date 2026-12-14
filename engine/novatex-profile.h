/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef NOVATEX_PROFILE_H
#define NOVATEX_PROFILE_H

enum nv_area {
    NV_INIT, NV_FORMAT, NV_CONTROL, NV_INPUT, NV_FONT, NV_MACRO,
    NV_LUACALL, NV_LUAFUNCTION, NV_CALLBACK, NV_LINE, NV_SHIP, NV_BACKEND,
    NV_TOKENS, NV_AREAS
};

extern int nv_profiling, nv_document_seen;
void nv_enter(enum nv_area area);
void nv_leave(enum nv_area area);
void nv_document(void);
void nv_paragraph(void);
void nv_report(void);

#define NV_ENTER(id) do { if (nv_profiling) nv_enter(id); } while (0)
#define NV_LEAVE(id) do { if (nv_profiling) nv_leave(id); } while (0)

#endif
