/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Include after the original checkpoint backend. A child of start_input()
   is entered only after the current filename is fully scanned. Never save
   an open child stream or synthesize a return from a callback. */
static int project_opaque;
static int project_skip_body;
int project_first;

/* Called at get_next's first transition to the physical input after
   every_job. The first line is already buffered. Bind its entire raw
   prefix and keep it, including any bytes skipped by the input layer. */
void project_bootstrap(void)
{
    FILE *f;
    off_t pos;
    project_first = 0;
    if (cp_control < 0 || cp_depth || project_opaque || lua_active || total_pages ||
        cp_lines || in_open != 1 || iindex != 1 || input_file_callback_id[1] > 0 ||
        line != 1 || istate != new_line || iloc != istart)
        return;
    f = input_file[1];
    if (!f || feof(f) || ferror(f) || !cp_regular(fileno(f), cp_entry))
        return;
    pos = ftello(f);
    if (pos <= 0 || pos > CP_BYTES)
        return;
    cp_hold(f, pos);
}

static void project_line(FILE *file, int reader, int initial)
{
    struct stat s;
    char msg[128];
    if (cp_control < 0)
        return;
    if (reader > 0 || callback_defined(process_input_buffer_callback) > 0) {
        project_opaque = 1;
        return;
    }
    if (!initial || !file || project_opaque)
        return;
    if (fstat(fileno(file), &s) || !S_ISREG(s.st_mode)) {
        project_opaque = 1;
        return;
    }
    /* An independent witness for the recorder. The host maps these back
       to private inputs; a physical file can have only one local name. */
    snprintf(msg, sizeof(msg), "SOURCE %llu %llu", (unsigned long long)s.st_dev,
             (unsigned long long)s.st_ino);
    cp_send(msg);
    if (!cp_depth && !cp_lines && in_open == 1 && cp_regular(fileno(file), cp_entry)) {
        const char *skip = getenv("NOVATEX_NO_DOCUMENT_HOLDERS");
        project_skip_body = skip && !strcmp(skip, "1");
        if (project_initial)
            project_first = 1;
    }
}

static void project_enter(void)
{
    FILE *f;
    struct stat st;
    off_t pos;
    if (cp_control < 0 || project_initial || project_skip_body || cp_depth >= CP_MAX + project_saved ||
        project_opaque || lua_active ||
        in_open != 1 || input_file_callback_id[1] > 0 || total_pages <= cp_last_page)
        return;
    f = input_file[1];
    if (!f || feof(f) || ferror(f) || !cp_regular(fileno(f), cp_entry))
        return;
    pos = ftello(f);
    if (pos <= cp_last || pos > CP_BYTES || fstat(fileno(f), &st) || pos >= st.st_size)
        return;
    /* Do not consume all six holders on a sequence of short chapters. */
    if (cp_depth > 1 + project_saved && total_pages < 2 * cp_last_page &&
        pos - cp_last < st.st_size / 4)
        return;
    cp_hold(f, pos);
}
