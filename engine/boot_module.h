/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included by the original file loader, after BOM and input mode selection. */
#include "boot.h"
#include "boot_modules.h"
#include <sys/stat.h>
#include <unistd.h>

struct nv_chunk {
    const unsigned char *data;
    size_t length;
    const char *name;
    size_t size;
    unsigned char header[1+sizeof(size_t)];
    int step;
};

/* Lua 5.3 DumpHeader, root upvalue count, actual source name, then prototype.
   Nested sources inherit the root. Keep every line, local and upvalue name. */
static const char *nv_read_chunk(lua_State *L, void *opaque, size_t *n)
{
    struct nv_chunk *c = opaque;
    switch (c->step++) {
    case 0: *n = 34; return (const char *)c->data;
    case 1: *n = c->size+1 < 255 ? 1 : sizeof(c->header); return (const char *)c->header;
    case 2: *n = c->size; return c->name;
    case 3: *n = c->length-38; return (const char *)c->data+38;
    default: *n = 0; return NULL;
    }
}

static int nv_load(lua_State *L, LoadF *file, const char *name, const char *mode)
{
    struct stat st;
    _Static_assert(LUA_VERSION_NUM == 503 && sizeof(size_t)==8 &&
                   sizeof(lua_Integer)==8 && sizeof(lua_Number)==8, "Changed Lua ABI");
    if (!nv_allowed(NV_MODULE) || !name || name[0]!='@' || file->n!=1 ||
        (mode && strcmp(mode,"bt") && strcmp(mode,"t")) ||
        fstat(fileno(file->f),&st) || !S_ISREG(st.st_mode) || ftello(file->f)!=1)
        return lua_load(L,getF,file,name,mode);
    for (size_t i=0; i<sizeof(nv_modules)/sizeof(nv_modules[0]); ++i) {
        const struct nv_module *m = &nv_modules[i];
        if (m->size != st.st_size) continue;
        /* Keep the original descriptor, search order, recorder and error
           path. A failed comparison does not consume the input stream. */
        const unsigned char *source = nv_blob+m->source;
        if (source[0] != (unsigned char)file->buff[0]) continue;
        unsigned char bytes[16384];
        size_t pos = 0;
        while (pos < m->size) {
            size_t n = m->size-pos < sizeof(bytes) ? m->size-pos : sizeof(bytes);
            if (pread(fileno(file->f),bytes,n,pos) != (ssize_t)n ||
                memcmp(bytes,source+pos,n)) break;
            pos += n;
        }
        struct stat last;
        if (pos != m->size || fstat(fileno(file->f),&last) ||
            st.st_size != last.st_size ||
            st.st_ctim.tv_sec != last.st_ctim.tv_sec || st.st_ctim.tv_nsec != last.st_ctim.tv_nsec) {
            NV_NOTE(++nv_declined);
            continue;
        }
        struct nv_chunk data = {nv_blob+m->chunk, m->length, name, strlen(name), {0}, 0};
        size_t length = data.size+1;
        data.header[0] = length < 255 ? (unsigned char)length : 255;
        memcpy(data.header+1,&length,sizeof(length));
        NV_NOTE(++nv_modules_used; nv_compiled += m->size);
        return lua_load(L,nv_read_chunk,&data,name,"b");
    }
    return lua_load(L,getF,file,name,mode);
}
