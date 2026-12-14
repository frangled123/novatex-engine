/* SPDX-License-Identifier: GPL-2.0-or-later */
/* A first traversal records only tokens which the original scanner actually reads.
   Original indices remain authoritative for every observation and error context. */
enum { nv_depth_limit = 128, nv_capacity = 32 };
enum nv_state { nv_idle, nv_record, nv_read };
struct nv_cell {
    halfword index, value, following;
};
struct nv_frame {
    halfword owner, first;
    unsigned length, cursor;
    enum nv_state state;
    int complete;
    struct nv_cell body[nv_capacity];
};

static struct nv_frame nv_frames[nv_depth_limit];
static int nv_checked, nv_enabled;
static unsigned long long nv_served, nv_completed, nv_linked, nv_changed;

static void nv_tokens_report(void)
{
    fprintf(stderr, "\nNOVATEX_TOKENS_V1 %llu %llu %llu %llu\n",
            nv_served, nv_completed, nv_linked, nv_changed);
}

void nv_tokens_begin(int depth, halfword owner, halfword first, int in_lua)
{
    struct nv_frame *f;
    if (!nv_checked) {
        const char *setting = getenv("NOVATEX_TOKENS");
        nv_checked = 1;
        if (setting && !strcmp(setting, "1")) {
            if (!atexit(nv_tokens_report))
                nv_enabled = 1;
            else
                fprintf(stderr, "\nNovaTeX tokens off: no exit handler\n");
        } else if (setting && strcmp(setting, "0")) {
            fprintf(stderr, "\nNovaTeX tokens off: unknown setting\n");
        }
    }
    if (!nv_enabled || (unsigned)depth >= nv_depth_limit)
        return;
    f = &nv_frames[depth];
    f->cursor = 0;
    if (in_lua || !owner || !first) {
        f->complete = 0;
        f->state = nv_idle;
    } else if (f->complete && f->owner == owner && f->first == first) {
        f->state = nv_read;
    } else {
        f->state = nv_record;
        f->complete = 0;
        f->owner = owner;
        f->first = first;
        f->length = 0;
    }
}

static void nv_fetch(int depth, halfword owner, halfword index, int in_lua,
                     halfword *value, halfword *following)
{
    /* Never dereference a cached pointer or look ahead into unread material. */
    halfword live_value = token_info(index);
    halfword live_link = token_link(index);
    if ((unsigned)depth < nv_depth_limit) {
        struct nv_frame *f = &nv_frames[depth];
        if (f->state != nv_idle && (in_lua || f->owner != owner)) {
            f->state = nv_idle;
            f->complete = 0;
            ++nv_changed;
        }
        if (f->state == nv_read) {
            if (f->cursor < f->length) {
                const struct nv_cell *cell = &f->body[f->cursor];
                if (cell->index == index && cell->value == live_value &&
                    cell->following == live_link) {
                    *value = cell->value;
                    *following = cell->following;
                    ++f->cursor;
                    ++nv_served;
                    return;
                }
            }
            /* Reused addresses and even a changed link with identical payload
               invalidate the remainder of this call, starting with this token. */
            ++nv_changed;
            f->state = nv_idle;
            f->complete = 0;
        } else if (f->state == nv_record) {
            halfword expected = f->length ? f->body[f->length - 1].following : f->first;
            if (index != expected || f->length == nv_capacity) {
                f->state = nv_idle;
            } else {
                struct nv_cell *cell = &f->body[f->length++];
                cell->index = index;
                cell->value = live_value;
                cell->following = live_link;
                if (!live_link) {
                    f->state = nv_idle;
                    f->complete = 1;
                    ++nv_completed;
                }
            }
        }
    }
    ++nv_linked;
    *value = live_value;
    *following = live_link;
}
