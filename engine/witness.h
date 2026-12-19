/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Enabled only by the private checkpoint protocol. Failure removes the
   right to save a prefix. Execution continues exactly once in this worker. */
extern int nv_watching;
extern unsigned char nv_local[sup_max_in_open+1];
void nv_deny(const char *);
#ifdef NVCP_AUDIT
struct nv_events {
    unsigned long lines, physical, active_tokens, expansions, internals, extensions;
    unsigned long callbacks, registrations, opens, writes, captures, lua_chunks;
};
extern struct nv_events nv_events;
void nv_report(void);
#define NV_EVENT(field) do { if (nv_watching) nv_events.field++; } while (0)
#else
#define NV_EVENT(field) ((void)0)
#endif
static inline int nv_clock(int cmd, int chr)
{
    return (cmd == assign_int_cmd && chr >= int_base + time_code &&
            chr <= int_base + year_code) ||
        (cmd == last_item_cmd && chr == random_seed_code);
}

static inline int nv_random(int cmd, int chr)
{
    return (cmd == convert_cmd && (chr == uniform_deviate_code || chr == normal_deviate_code)) ||
        (cmd == normal_cmd && chr == set_random_seed_code);
}

/* Meaning after actual token acquisition, including active control sequences.
   Never try to predict TeX's control names from byte offsets at this point. */
static inline void nv_input_token(void)
{
    NV_EVENT(physical);
    if (!cur_cs || !nv_local[in_open]) return;
    if (nv_clock(cur_cmd, cur_chr) || nv_random(cur_cmd, cur_chr)) {
        nv_deny("volatile-input");
    } else if ((cur_cmd == convert_cmd && (cur_chr == lua_code ||
                cur_chr == lua_function_code || cur_chr == lua_bytecode_code)) ||
               cur_cmd == lua_bytecode_call_cmd || cur_cmd == lua_function_call_cmd ||
               cur_cmd == lua_local_call_cmd || cur_cmd == def_lua_call_cmd ||
               (cur_cmd == normal_cmd && (cur_chr == late_lua_code ||
                                          cur_chr == late_lua_call_code))) {
        nv_deny("lua-input");
    } else if ((cur_cmd == def_char_code_cmd && cur_chr == cat_code_base) ||
               (cur_cmd == assign_int_cmd && cur_chr == int_base + cat_code_table_code) ||
               (cur_cmd == assign_toks_cmd && cur_chr == every_job_loc) ||
               cur_cmd == cs_name_cmd || (cur_cmd == input_cmd && cur_chr >= 2) ||
               cur_cmd == in_stream_cmd || cur_cmd == read_to_cs_cmd ||
               cur_cmd == extension_cmd) {
        nv_deny("opaque-input");
    }
}
