/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included in a transient recorder linked exclusively for deriving tables
   from the reviewed empty bootstrap. Never present in the candidate. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static Pattern *nv_training;

static void nv_train(Pattern *p, size_t offset, size_t size)
{
    int i;
    nv_training = NULL;
    if (offset || size < 1024 * 1024 || size > 8 * 1024 * 1024 ||
        p->codesize < 1 || p->codesize > 4096) return;
    for (i=0; i<p->codesize; i+=sizei(p->code+i))
        if (p->code[i].i.code == ICloseRunTime) return;
    if (i == p->codesize) nv_training = p;
}

static void nv_record(const char *subject, const char *end, const char *limit,
                      const Instruction *program, const Capture *cap, int n, int capacity)
{
    if (!nv_training || program != nv_training->code || end != limit ||
        n < 1 || n > 1024 * 1024) return;
    FILE *out = fopen("tables.bin", "ab");
    uint32_t info[] = {limit-subject, nv_training->codesize, n, capacity};
    if (!out || fwrite(info,sizeof(info),1,out)!=1 ||
        fwrite(subject,limit-subject,1,out)!=1) abort();
    for (int i=0; i<nv_training->codesize; ) {
        const Instruction *p = program+i;
        int width = sizei(p);
        /* key is uninitialized except on a capture or rule. */
        Instruction value;
        value.i.code = p->i.code;
        value.i.aux = p->i.aux;
        value.i.key = (value.i.code == IOpenCapture || value.i.code == IFullCapture ||
                       value.i.code == ICloseCapture) ? p->i.key : 0;
        if (fwrite(&value, sizeof(value), 1, out)!=1 ||
            fwrite(p+1, sizeof(value), width-1, out)!=(size_t)width-1) abort();
        i += width;
    }
    for (int i=0; i<n; ++i) {
        if (!cap[i].s || cap[i].s < subject || cap[i].s > end ||
            cap[i].kind == Cruntime) abort();
        uint32_t pos = (uint32_t)(cap[i].s-subject);
        if (fwrite(&pos,4,1,out)!=1 || fwrite(&cap[i].idx,2,1,out)!=1 ||
            fwrite(&cap[i].kind,1,1,out)!=1 || fwrite(&cap[i].siz,1,1,out)!=1) abort();
    }
    if (fclose(out)) abort();
    nv_training = NULL;
}
