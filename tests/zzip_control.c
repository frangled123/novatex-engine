/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Exercise the actual plugin table linked from the just-built archive. */
#include <zzip/plugin.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    const struct zzip_plugin_io *io = &zzip_get_default_io()->fd;
    const zzip_size_t too_large = (zzip_size_t)INT_MAX + 1;
    char data[4] = {0};
    int fd = io->open("zzip.tmp", O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0 || io->write(fd, "test", 4) != 4 || io->seeks(fd, 0, SEEK_SET) != 0)
        return 1;
    if (io->read(fd, data, 4) != 4 || memcmp(data, "test", 4) != 0)
        return 2;
    /* Even a broken adapter must not transfer data for the size controls. */
    if (io->close(fd))
        return 3;
    fd = io->open("zzip.tmp", O_RDONLY);
    if (fd < 0 || io->seeks(fd, 0, SEEK_END) != 4)
        return 3;
    errno = 0;
    if (io->read(fd, data, too_large) != -1 || errno != EINVAL)
        return 4;
    errno = 0;
    if (io->write(fd, data, too_large) != -1 || errno != EINVAL)
        return 5;
    if (io->filesize(fd) != 4 || io->close(fd) || remove("zzip.tmp"))
        return 6;
    puts("zziplib callbacks verified: read, seek, write and oversized requests");
    return 0;
}
