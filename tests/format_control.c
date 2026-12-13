/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Exercise the same decoder as the engine, including unaligned destinations. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../engine/novatex-format.inc"

int main(void)
{
    unsigned char buffer[281], original[sizeof(buffer)];
    int width, count, i;
    nv_format_start();
    if (!nv_format_enabled)
        return 1;
    for (i = 0; i < (int)sizeof(buffer); ++i)
        original[i] = (unsigned char)(i * 29 + i / 5);
    for (width = 1; width <= 16; ++width) {
        for (count = 0; count <= 17; ++count) {
            int expected = (width == 4 || width == 8) && count != 0;
            memcpy(buffer, original, sizeof(buffer));
            if (nv_format_swap((char *)buffer + 1, count, width) != expected)
                return 2;
            for (i = 0; i < (int)sizeof(buffer); ++i) {
                int index = i;
                if (expected && i > 0 && i <= width * count)
                    index += width - 1 - 2 * ((i - 1) % width);
                if (buffer[i] != original[index])
                    return 3;
            }
            if (expected)
                nv_format_swap((char *)buffer + 1, count, width);
            if (memcmp(buffer, original, sizeof(buffer)))
                return 4;
        }
    }
    nv_format_end();
    return nv_format_enabled != 0;
}
