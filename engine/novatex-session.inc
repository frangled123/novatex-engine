/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental Linux backend for the reviewed sessions in this tree.
   The supervisor freezes the inputs. No snapshots leave this process. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

struct nv_open_file {
    int fd, writable;
    off_t offset;
    const char *path;
};

static void nv_stop(const char *why)
{
    fprintf(stderr, "\nNV6 fallback %s\n", why);
    fflush(stderr);
    _exit(75);
}

static int nv_single_thread(void)
{
    int count = 0;
    struct dirent *item;
    DIR *dir = opendir("/proc/self/task");
    if (!dir)
        return 0;
    while ((item = readdir(dir)))
        if (item->d_name[0] != '.')
            count++;
    closedir(dir);
    return count == 1;
}

static int nv_identity(int fd, const char *path)
{
    struct stat s, t;
    return !fstat(fd, &s) && !lstat(path, &t) && S_ISREG(s.st_mode) &&
           S_ISREG(t.st_mode) && s.st_nlink == 1 && s.st_dev == t.st_dev && s.st_ino == t.st_ino;
}

static int nv_handles(struct nv_open_file *files, int history)
{
    const char *names[] = {"main.tex", "main.aux", "main.log", "main.fls", "main.toc", "main.pdf"};
    const int expected = history ? 6 : 4;
    int count = 0, seen = 0;
    DIR *dir = opendir("/proc/self/fd");
    struct dirent *item;
    if (!dir)
        nv_stop("proc-fd");
    while ((item = readdir(dir))) {
        int i, flags, fd = atoi(item->d_name);
        if (fd < 3 || fd == dirfd(dir))
            continue;
        for (i = 0; i < expected; i++)
            if (nv_identity(fd, names[i]))
                break;
        if (i == expected || (seen & (1 << i)))
            nv_stop("unexpected-handle");
        seen |= 1 << i;
        flags = fcntl(fd, F_GETFL);
        if (flags < 0 || (i == 0) != ((flags & O_ACCMODE) == O_RDONLY))
            nv_stop("handle-mode");
        files[count].fd = fd;
        files[count].writable = (i != 0);
        files[count].path = names[i];
        files[count].offset = lseek(fd, 0, SEEK_CUR);
        if (files[count].offset < 0)
            nv_stop("nonseekable");
        count++;
    }
    closedir(dir);
    if (seen != (1 << expected) - 1)
        nv_stop("missing-handle");
    return count;
}

static void nv_session_boundary(const char *filename)
{
    static int entered;
    struct nv_open_file files[6];
    struct rusage usage;
    int i, count, history;
    long limit_kib = 262144;
    const char *setting;
    char request;
    if (entered || strcmp(filename, "body.tex") != 0)
        return;
    setting = getenv("NOVATEX_SESSION");
    history = setting && !strcmp(setting, "history");
    if (setting && !strcmp(setting, "field-cjk"))
        limit_kib = 524288; /* Explicit four-file CJK experiment only. */
    else if (!history && (!setting || strcmp(setting, "1")))
        return;
    entered = 1;
    if (lua_active || nest_ptr || cur_list.mode_field != vmode ||
        in_open != 1 || !nv_single_thread())
        nv_stop("unsafe-boundary");
    if (fflush(NULL))
        nv_stop("flush");
    count = nv_handles(files, history);
    if (history) {
        /* The history fixture reaches this file only after 20 real shipouts.
           Keep TeX's unflushed PDF buffer in the parent alongside its C state. */
        if (total_pages != 20)
            nv_stop("shipout-history");
        for (i = 0; i < count; i++)
            if (!strcmp(files[i].path, "main.pdf"))
                fprintf(stderr, "\nNV6 history %d %ld\n", total_pages, (long)files[i].offset);
    }
    if (getrusage(RUSAGE_SELF, &usage) || usage.ru_maxrss > limit_kib)
        nv_stop("memory-limit");
    fprintf(stderr, "\nNV6 ready %ld %d\n", usage.ru_maxrss, count);
    fflush(stderr);
    while ((read)(STDIN_FILENO, &request, 1) == 1 && request == 'R') {
        pid_t pid, completed;
        int code;
        /* fork shares open file descriptions. Rewind the kernel offsets while
           preserving the parent's stdio buffers and untouched input stack. */
        if (!nv_single_thread())
            nv_stop("thread-count");
        for (i = 0; i < count; i++) {
            const struct nv_open_file *f = &files[i];
            if (!nv_identity(f->fd, f->path) ||
                (f->writable && ftruncate(f->fd, f->offset)) ||
                lseek(f->fd, f->offset, SEEK_SET) != f->offset)
                nv_stop("descriptor-changed");
        }
        pid = fork();
        if (pid < 0)
            nv_stop("fork");
        if (pid == 0)
            return;
        do {
            completed = wait4(pid, &code, 0, &usage);
        } while (completed < 0 && errno == EINTR);
        if (completed != pid || !WIFEXITED(code) || WEXITSTATUS(code) != 0)
            nv_stop("child-error");
        if (usage.ru_maxrss > limit_kib)
            nv_stop("child-memory");
        fprintf(stderr, "\nNV6 done %ld %ld\n", usage.ru_maxrss, usage.ru_minflt);
        fflush(stderr);
    }
    /* A session parent never completes the document or publishes output. */
    _exit(0);
}
