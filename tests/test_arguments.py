# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the compiled binder, including rejection with an untouched list."""
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

from tools import argument_trials as study, verify_arguments as a


PROBE = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int halfword;
typedef struct {int hhlh, hhrh;} smemory_word;
enum { null, left_brace_cmd, right_brace_cmd, tab_mark_cmd, car_ret_cmd,
       out_param_cmd=4, letter_cmd=11, other_char_cmd=12, outer_call_cmd=150,
       space_token=1032, match_token=1300, end_match_token=1400, cs_token_flag=2000,
       par_token=2005, eqtb_top=10, temp_token_head=200, true=1 };
static smemory_word fixmem[256];
static int nv_live, ini_version, ready_already, interrupt, align_state=1000;
static int iloc, avail, dyn_used, cur_tok, cur_chr, cur_cs, cur_cmd, no_new_control_sequence;
static int meaning;
#define nv_input() (iloc && !interrupt)
#define token_info(j) fixmem[j].hhlh
#define token_link(j) fixmem[j].hhrh
#define set_token_info(j,k) (token_info(j)=(k))
#define set_token_link(j,k) (token_link(j)=(k))
#define token_cmd(t) ((t)/100)
#define token_chr(t) ((t)%100)
#define eq_type(j) meaning
#define equiv(j) (10+(j))
#include "arguments.h"

static int bind(int n, int close, int stop, int token) {
    memset(fixmem,0,sizeof(fixmem));
    iloc=1; avail=100; dyn_used=0;
    token_info(1)=112;
    for(int i=2;i<n+2;i++) token_info(i)=token;
    token_info(n+2)=close;
    for(int i=1;i<n+2;i++) token_link(i)=i+1;
    for(int i=100;i<stop;i++) token_link(i)=i+1;
    halfword pattern=220, head=0;
    token_info(pattern)=end_match_token;
    smemory_word before[256];
    memcpy(before,fixmem,sizeof(before));
    int ok=nv_argument27(&pattern,&head);
    if(!ok) {
        assert(!memcmp(before,fixmem,sizeof(before)));
        assert(iloc==1 && avail==100 && !dyn_used && !head && pattern==220);
    } else {
        assert(!iloc && dyn_used==n && avail==100 && pattern==220);
        assert(token_link(temp_token_head)==100 && token_link(100)==101+n);
        assert(token_info(100)==112 && token_info(n+101)==close);
        assert(head==(n?101:0) && align_state==1000 && cur_tok==close);
        for(int j=0;j<n;j++) {
            assert(token_info(head)==token);
            head=token_link(head);
        }
        assert(!head);
    }
    return ok;
}
int main(void) {
    for(int n=0;n<=48;n++) {
        assert(bind(n,212,160,1102));
        assert(!bind(n,212,100+n,1102));
        assert(!bind(n,1102,160,1102));
    }
    assert(!bind(49,212,160,1102));
    assert(!bind(1,212,160,par_token));
    assert(!bind(1,212,160,401));
    assert(!bind(1,212,160,301));
    meaning=12;
    assert(bind(1,212,160,2001));
    meaning=outer_call_cmd;
    assert(!bind(1,212,160,2001));
    interrupt=1;
    assert(!bind(1,212,160,1102));
    return 0;
}
"""


class Arguments(unittest.TestCase):
    def test_complete_histories_and_modes(self):
        f = a.trials.f
        source = f.study.source
        cases = f.read(f.DATA/"round25/audit25.json", "audit", False)["cases"]
        for key, subjects in study.SETS.items():
            data = source.read(f.DATA/"round27"/(key+".json"), study.PINS[key])
            info = a.trials.header(key, study.DIRECT, study.BINARY)
            a.trials.check(data, key, cases, info, subjects)
            data["switches"]["once"] = data["switches"]["fused"]
            with self.assertRaises(ValueError):
                a.trials.check(data, key, cases, info, subjects)

    def test_delivery_controls_and_retry_intervention(self):
        source = a.trials.f.study.source
        folder = source.DATA/"round27"
        audit = source.read(folder/"audit.json", "d840e9563b7c2686d58e2cd407c438b26df0b3217e50546430d808973bfdce6d")
        plain = source.read(folder/"ordinary.json", "2834ec91911964497908d485e803e106b411d263d4402072e0cf7c610c07c4e5")
        self.assertTrue(audit["complete"] and plain["complete"])
        self.assertEqual(audit["stock"], plain["stock"])
        self.assertNotEqual(audit["binary"], plain["binary"])
        self.assertEqual(audit["faults"], plain["faults"])
        self.assertEqual(len(audit["faults"]), 3)
        self.assertEqual(len(audit["tests"]), 8)
        for key, case in audit["tests"].items():
            control = plain["tests"][key]
            self.assertEqual(case["marks"], control["marks"])
            self.assertEqual(case["modes"].keys(), control["modes"].keys())
            for mode, rows in case["modes"].items():
                self.assertEqual(len(rows), case["passes"])
                self.assertEqual(control["modes"][mode], [None]*control["passes"])
                for single, group, sep, copied, refused, retry, direct in rows:
                    if mode == "packet":
                        self.assertTrue(single and group and copied >= single and refused)
                        self.assertFalse(retry or direct)
                    else:
                        self.assertEqual((retry > 0, direct > 0), (mode == "fused", mode == "once"))
                        self.assertFalse(single or group or sep or copied or refused)

    @unittest.skipUnless(platform.system() == "Linux" and shutil.which("gcc"), "Linux C control")
    def test_real_scanner_atomicity(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp)/"probe"
            subprocess.run(["gcc", "-std=c11", "-O2", "-I", a.build.ROOT/"engine", "-x", "c",
                            "-", "-o", binary], input=PROBE.encode(), check=True)
            subprocess.run([binary], cwd=tmp, check=True)
