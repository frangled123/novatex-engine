/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Build tool only. No libraries, environment, user code or bytecode inputs.
   The builder supplies a verified regular source on stdin. */
#include <stdio.h>
#include <stdlib.h>
#include "lua.h"
#include "lauxlib.h"

static int emit(lua_State *L, const void *data, size_t size, void *file)
{
    return fwrite(data, 1, size, file) != size;
}

int main(void)
{
    lua_State *L = luaL_newstate();
    static char input[2*1024*1024];
    size_t n = fread(input, 1, sizeof(input), stdin);
    if (!L || !n || ferror(stdin) || !feof(stdin) ||
        luaL_loadbufferx(L, input, n, "@NV", "t") || lua_dump(L, emit, stdout, 0))
        return EXIT_FAILURE;
    lua_close(L);
    return fflush(stdout) ? EXIT_FAILURE : EXIT_SUCCESS;
}
