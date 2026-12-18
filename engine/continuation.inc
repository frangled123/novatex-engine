/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Include after the original checkpoint backend. A child of start_input()
   is entered only after the current filename is fully scanned. Never save
   an open child stream or synthesize a return from a callback. */
static int project_opaque;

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
}

static void project_enter(void)
{
    FILE *f;
    struct stat st;
    off_t pos;
    if (cp_control < 0 || cp_depth >= CP_MAX || project_opaque || lua_active ||
        in_open != 1 || input_file_callback_id[1] > 0 || total_pages <= cp_last_page)
        return;
    f = input_file[1];
    if (!f || feof(f) || ferror(f) || !cp_regular(fileno(f), cp_entry))
        return;
    pos = ftello(f);
    if (pos <= cp_last || pos > CP_BYTES || fstat(fileno(f), &st) || pos >= st.st_size)
        return;
    /* Do not consume all six holders on a sequence of short chapters. */
    if (cp_depth > 1 && total_pages < 2 * cp_last_page &&
        pos - cp_last < st.st_size / 4)
        return;
    cp_hold(f, pos);
}
