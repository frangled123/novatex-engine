/* SPDX-License-Identifier: GPL-2.0-or-later */
/* MinGW's read/write take an unsigned int and return a signed int. Use
   zziplib's designated hooks so its 64-bit callbacks have the exact ABI. */
#ifndef NOVATEX_ZZIP_UCRT_H
#define NOVATEX_ZZIP_UCRT_H
#define _zzip_read novatex_zip_read
#define _zzip_write novatex_zip_write
#include <zzip/types.h>
#include <errno.h>
#include <limits.h>
#include <unistd.h>

static zzip_ssize_t novatex_zip_read(int fd, void *data, zzip_size_t count)
{
    if (count > INT_MAX) {
        errno = EINVAL;
        return -1;
    }
    return read(fd, data, (unsigned int)count);
}

static zzip_ssize_t novatex_zip_write(int fd, const void *data, zzip_size_t count)
{
    if (count > INT_MAX) {
        errno = EINVAL;
        return -1;
    }
    return write(fd, data, (unsigned int)count);
}
#endif
