/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <stdio.h>
int main(void)
{
#if defined(__aarch64__) || defined(_M_ARM64)
    const char *target = "arm64";
#elif defined(__x86_64__) || defined(_M_X64)
    const char *target = "x64";
#else
    const char *target = "unknown";
#endif
    puts(target);
    return sizeof(void *) == 8 ? 0 : 1;
}
