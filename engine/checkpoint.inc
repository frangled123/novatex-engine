/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Linux/glibc research backend. Exactly one worker executes TeX. Idle parents
   are never published, serialized, or allowed to finish the document. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define CP_MAX 6
#define CP_BYTES (16 * 1024 * 1024)
#define CP_POP 78

struct cp_image {
    int fd, flags;
    off_t pos;
    size_t size;
    char name[256];
    unsigned char *data;
};

static int cp_control = -2, cp_depth, cp_last_page;
static off_t cp_last;
static long cp_lines;
static const char *cp_entry;
#ifdef NVCP_AUDIT
long cp_macros;
static long cp_start, cp_start_line;
static int cp_start_page;
#endif

static void cp_send(const char *s)
{
    size_t len = strlen(s);
    if (send(cp_control, s, len, MSG_NOSIGNAL) != (ssize_t)len)
        _exit(74);
}

static char cp_read(void)
{
    char buf[2];
    ssize_t n;
    do {
        n = recv(cp_control, buf, sizeof(buf), 0);
    } while (n < 0 && errno == EINTR);
    return n == 1 ? buf[0] : 'Q';
}

#ifdef NVCP_AUDIT
static void cp_finish(void)
{
    char msg[256];
    snprintf(msg, sizeof(msg), "EXEC %ld %ld %d %ld %ld %d", cp_start,
             cp_start_line, cp_start_page, cp_macros - cp_start,
             cp_lines - cp_start_line, total_pages - cp_start_page);
    cp_send(msg);
}
#endif

static int cp_single(void)
{
    DIR *d = opendir("/proc/self/task");
    struct dirent *e;
    int n = 0;
    if (!d)
        return 0;
    while ((e = readdir(d)))
        if (*e->d_name != '.')
            n++;
    closedir(d);
    return n == 1;
}

static int cp_enable(void)
{
    const char *arg = getenv("NOVATEX_CHECKPOINT_FD");
    int kind;
    socklen_t len = sizeof(kind);
    char *end;
    long fd;
    cp_entry = getenv("NOVATEX_CHECKPOINT_ENTRY");
    if (!arg || !cp_entry || !*cp_entry || strchr(cp_entry, '/') || strlen(cp_entry) > 240)
        return -1;
    fd = strtol(arg, &end, 10);
    if (*end || fd < 3 || fd > INT_MAX ||
        getsockopt(fd, SOL_SOCKET, SO_TYPE, &kind, &len) || kind != SOCK_SEQPACKET ||
        fcntl(fd, F_SETFD, FD_CLOEXEC))
        return -1;
#ifdef NVCP_AUDIT
    if (atexit(cp_finish))
        return -1;
#endif
    return (int)fd;
}

static int cp_regular(int fd, const char *name)
{
    struct stat a, b;
    return !fstat(fd, &a) && !lstat(name, &b) && a.st_nlink == 1 &&
        S_ISREG(a.st_mode) && S_ISREG(b.st_mode) &&
        a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}

/* Images are taken from the running prefix, never from a completed PDF.
   Reject additional readers, pipes, and duplicate handles. */
static int cp_capture(struct cp_image *files, int input, int *count)
{
    static const char *ext[CP_MAX] = {".log", ".fls", ".aux", ".pdf", ".toc", ".out"};
    const char *dot = strrchr(cp_entry, '.');
    int seen = 0, ok = 1;
    DIR *d;
    struct dirent *e;
    size_t bytes = 0;
    if (!dot || !cp_regular(input, cp_entry) || fflush(NULL) || !cp_single())
        return 0;
    d = opendir("/proc/self/fd");
    if (!d)
        return 0;
    while (ok && (e = readdir(d))) {
        int fd = atoi(e->d_name), i, flags;
        struct stat st;
        struct cp_image *p;
        if (fd < 3 || fd == input || fd == cp_control || fd == dirfd(d))
            continue;
        flags = fcntl(fd, F_GETFL);
        if (*count == CP_MAX || flags < 0 || (flags & O_ACCMODE) == O_RDONLY ||
            (flags & O_APPEND) || fstat(fd, &st) || st.st_size < 0 || st.st_size > CP_BYTES)
            break;
        p = &files[(*count)++];
        for (i = 0; i < CP_MAX; i++) {
            snprintf(p->name, sizeof(p->name), "%.*s%s", (int)(dot - cp_entry), cp_entry, ext[i]);
            if (cp_regular(fd, p->name))
                break;
        }
        if (i == CP_MAX || (seen & (1 << i)))
            break;
        seen |= 1 << i;
        p->flags = flags & O_ACCMODE;
        p->fd = fd;
        p->pos = lseek(fd, 0, SEEK_CUR);
        p->size = st.st_size;
        bytes += p->size;
        if (p->pos < 0 || bytes > CP_BYTES)
            break;
        if (p->size) {
            int copy = open(p->name, O_RDONLY | O_NOFOLLOW);
            p->data = malloc(p->size);
            ok = copy >= 0 && p->data && (read)(copy, p->data, p->size) == (ssize_t)p->size;
            if (copy >= 0)
                close(copy);
        }
    }
    closedir(d);
    return !e && ok && (seen & 7) == 7 && (!total_pages || (seen & 8));
}

static void cp_reopen(struct cp_image *files, int count, FILE *input, off_t pos,
                      const unsigned char *prefix, off_t console)
{
    int i;
    unsigned char buf[4096];
    off_t start = 0;
    /* The old FILE may already contain the edited suffix. Reopen even if
       length, inode, mtime, and the kernel read-ahead offset still agree. */
    if (!freopen(cp_entry, "rb", input) || !cp_regular(fileno(input), cp_entry))
        _exit(74);
    while (start < pos) {
        size_t n = pos - start < (off_t)sizeof(buf) ? (size_t)(pos - start) : sizeof(buf);
        if (fread(buf, 1, n, input) != n || memcmp(prefix + start, buf, n))
            _exit(74);
        start += n;
    }
    if (ftello(input) != pos || ftruncate(1, console) || lseek(1, console, SEEK_SET) != console)
        _exit(74);
    for (i = 0; i < count; i++) {
        struct cp_image *p = &files[i];
        int fd = open(p->name, p->flags | O_NOFOLLOW | O_CREAT, 0600);
        if (fd < 0 || !cp_regular(fd, p->name) || ftruncate(fd, 0) ||
            (p->size && write(fd, p->data, p->size) != (ssize_t)p->size) ||
            lseek(fd, p->pos, SEEK_SET) != p->pos || dup2(fd, p->fd) != p->fd)
            _exit(74);
        if (fd != p->fd)
            close(fd);
    }
}

static void cp_hold(FILE *input, off_t pos)
{
    struct cp_image files[CP_MAX] = {{0}};
    unsigned char *prefix = NULL;
    char msg[256];
    int i, count = 0, replay = 0;
    off_t console;
    if (!cp_capture(files, fileno(input), &count))
        goto done;
    console = lseek(1, 0, SEEK_CUR);
    prefix = malloc((size_t)pos);
    if (console < 0 || !prefix || pread(fileno(input), prefix, pos, 0) != pos)
        goto done;
    snprintf(msg, sizeof(msg), "SAVE %d %ld %d %ld %d", cp_depth + 1,
             (long)pos, total_pages, cp_lines, (int)getpid());
    cp_send(msg);
    if (cp_read() != '+')
        goto done;
    cp_depth++;
    cp_last = pos;
    cp_last_page = total_pages;
    for (;;) {
        int status;
        struct rusage usage;
        pid_t owner = getpid(), pid = fork(), child;
        if (pid < 0)
            _exit(74);
        if (!pid) {
            if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != owner)
                _exit(74);
            if (replay) {
                cp_reopen(files, count, input, pos, prefix, console);
#ifdef NVCP_AUDIT
                cp_start = cp_macros;
                cp_start_line = cp_lines;
                cp_start_page = total_pages;
#endif
            }
            break;
        }
        /* Keep descriptor numbers reserved but drop the parent's writable
           references so the worker's real close events remain observable. */
        if (!replay)
            for (i = 0; i < count; i++)
                if (dup2(0, files[i].fd) != files[i].fd)
                    _exit(74);
        do {
            child = wait4(pid, &status, 0, &usage);
        } while (child < 0 && errno == EINTR);
        if (child != pid)
            _exit(74);
        if (WIFEXITED(status) && WEXITSTATUS(status) == CP_POP)
            cp_send("READY");
        else {
            snprintf(msg, sizeof(msg), "DONE %d %ld %ld", status, usage.ru_maxrss,
                     usage.ru_minflt);
            cp_send(msg);
        }
        switch (cp_read()) {
        case 'R': replay = 1; break;
        case 'P': _exit(CP_POP);
        default: _exit(0);
        }
        if (!cp_single())
            _exit(74);
    }
done:
    free(prefix);
    for (i = 0; i < count; i++)
        free(files[i].data);
}

/* Called before line acquisition, including the process_input_buffer hook.
   The input stack, Lua VM, PDF objects and partially filled buffers are COW. */
static void cp_refill(FILE *f, int reader)
{
    off_t pos;
    struct stat st;
    if (cp_control == -2)
        cp_control = cp_enable();
    if (cp_control < 0)
        return;
    cp_lines++;
    if (cp_depth >= CP_MAX || !f || reader > 0 || in_open != 1 || iindex != 1 ||
        lua_active || feof(f) || ferror(f) || !cp_regular(fileno(f), cp_entry))
        return;
    pos = ftello(f);
    if (pos <= cp_last || pos > CP_BYTES || fstat(fileno(f), &st) || pos >= st.st_size)
        return;
    if (cp_depth && (total_pages == cp_last_page || total_pages < 2 * cp_last_page)
        && pos - cp_last < st.st_size / 4)
        return;
    cp_hold(f, pos);
}
