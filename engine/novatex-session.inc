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

static int nv_handles(struct nv_open_file *files, int history, const char **names)
{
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

static void nv_pause(int history, long limit_kib, const char **names)
{
    struct nv_open_file files[6];
    struct rusage usage;
    int i, count;
    char request;
    if (lua_active || nest_ptr || cur_list.mode_field != vmode ||
        in_open != 1 || !nv_single_thread())
        nv_stop("unsafe-boundary");
    if (fflush(NULL))
        nv_stop("flush");
    count = nv_handles(files, history, names);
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

static void nv_session_boundary(const char *filename)
{
    static int entered;
    const char *names[] = {"main.tex", "main.aux", "main.log", "main.fls", "main.toc", "main.pdf"};
    const char *setting;
    int history, cjk;
    if (entered || strcmp(filename, "body.tex") != 0)
        return;
    setting = getenv("NOVATEX_SESSION");
    history = setting && !strcmp(setting, "history");
    cjk = setting && !strcmp(setting, "field-cjk");
    if (!cjk && !history && (!setting || strcmp(setting, "1")))
        return;
    entered = 1;
    nv_pause(history, cjk ? 524288 : 262144, names);
}

/* Called at a physical line refill, before input_ln or any Lua line filter.
   The supervisor stages ONLY the prefix. Even libc cannot read ahead into
   the first revision's body. The child resumes this exact refill after the
   writer has installed the current suffix on the same inode. */
static void nv_inline_refill(FILE *stream, int reader)
{
    static int enabled = -1;
    const char *job, *size;
    char *end;
    long boundary;
    struct stat st;
    char paths[4][256];
    const char *suffix[] = {".tex", ".aux", ".log", ".fls"};
    const char *names[4];
    int i, fd;
    if (enabled < 0) {
        const char *setting = getenv("NOVATEX_SESSION");
        enabled = setting && !strcmp(setting, "inline");
    }
    if (!enabled || in_open != 1 || iindex != 1)
        return;
    if (reader > 0 || !stream)
        nv_stop("custom-reader");
    job = getenv("NOVATEX_PREFIX_JOB");
    size = getenv("NOVATEX_PREFIX_BYTES");
    if (!job || !*job || strchr(job, '/') || strlen(job) > 240 || !size)
        nv_stop("prefix-config");
    boundary = strtol(size, &end, 10);
    if (*end || boundary < 1 || boundary > 262144)
        nv_stop("prefix-length");
    for (i = 0; i < 4; i++) {
        snprintf(paths[i], sizeof(paths[i]), "%s%s", job, suffix[i]);
        names[i] = paths[i];
    }
    fd = fileno(stream);
    if (!nv_identity(fd, names[0]) || fstat(fd, &st) || st.st_size != boundary)
        nv_stop("prefix-file");
    if (ftello(stream) < boundary && !feof(stream) && !ferror(stream))
        return;
    if (ftello(stream) != boundary || lseek(fd, 0, SEEK_CUR) != boundary ||
        ferror(stream) || total_pages != 0)
        nv_stop("prefix-position");
    enabled = 0;
    nv_pause(0, 524288, names);
    clearerr(stream);
}
