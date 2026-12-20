#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Relink one private engine with the checked native stream and a bounded string slab."""
import json
from pathlib import Path
import struct
import subprocess
from time import monotonic_ns as clock
import zlib

if __package__:
    from . import build_bulk25 as prior
else:
    import build_bulk25 as prior

native, boot, layout, ROOT = prior.native, prior.boot, prior.previous, prior.ROOT
need, replace = prior.need, prior.replace
FILES = ("tools/build_kernel.py", "engine/string_slab.h")
IMAGE = "f00658295dd8749310ad5a7ae1cc544e15f6c6c2a637da6d6e8dc2a44e6f50b0"


def pool_shape(image):
    """Derive only three size bounds. No second directory or live interning."""
    pos = 0

    def word():
        nonlocal pos
        need(pos + 4 <= len(image), "Truncated pool header")
        value, = struct.unpack_from("<i", image, pos)
        pos += 4
        return value
    need(word() == 0x57325458 and word() > 0, "Bad format")
    length = word()
    need(0 < length <= 256, "Engine length")
    pos += length
    need(word() == 0x57325458, "Bad string pool")
    for _ in range(4):
        word()
    slots, live, used = word()-1, 0, 0
    need(0 < slots <= (len(image)-pos)//4, "Invalid slot count")
    for _ in range(slots):
        n = word()
        need(-1 <= n <= len(image)-pos, "Bad string length")
        if n >= 0:
            used += n+2
            live += 1
            pos += n
    return dict(slots=slots, live=live, bytes=used)


def string_source(code, shape):
    defines = "".join(f"#define NV_POOL_{k.upper()} {n}u\n" for k, n in shape.items())
    code = replace(code, '#include "bulk25.h"', '#include "bulk25.h"\n'+defines+'#include "string_slab.h"')
    code = replace(code, "    undump_int(str_ptr);", """    undump_int(str_ptr);
#ifdef NVCP_AUDIT
    long long started = nv_pool_clock();
    unsigned allocated = 0;
#endif
    int slab = nv_slab_begin((unsigned)str_ptr - 1u);""")
    code = replace(code, "            str_string(j) = xmallocarray(unsigned char, (unsigned) (x + 1));", """
#ifdef NVCP_AUDIT
            allocated++;
#endif
            str_string(j) = slab ? nv_slab_string((unsigned)x)
                                 : xmallocarray(unsigned char, (unsigned) (x + 1));""")
    code = replace(code, "    init_str_ptr = str_ptr;", r"""    if (slab) nv_slab_check();
#ifdef NVCP_AUDIT
    if (nv_bulk25) fprintf(stderr, "\nNVPOOL %d %u %zu %u %lld\n", slab, allocated,
                           nv_strings.used, slab ? 1u : allocated, nv_pool_clock() - started);
#endif
    init_str_ptr = str_ptr;""")
    return replace(code, "        xfree(str_string(s));", "        nv_release_string(&str_string(s));")


def identity(twins, extension=None):
    info = prior.identity(twins)
    inputs = FILES + (extension.FILES if extension else ())
    info["files"].update({k: native.sha(ROOT/k) for k in inputs})
    return info


def verify(twins, out, extension=None):
    record = json.loads((out/"build.json").read_text())
    need(record["inputs"] == identity(twins, extension) and type(record["audit"]) is bool and
         record["erased"] == native.sha(out/"erased") == record["inputs"]["reference"] and
         record["binary"] == native.sha(out/"checkpoint") != record["erased"] and
         record["ledger"] == native.sha(out/"ledger.so") and record["generated"]["tables"] == boot.TABLES and
         record["layout"]["image"] == IMAGE and record["pool"] == dict(slots=24493, live=24108, bytes=508641),
         "Different build or string pool")
    return record


def objects(twins, work, startup, data, audit, shape):
    cwd = twins/"candidate/texk/web2c"
    log = (twins/"candidate/build.log").read_text().splitlines()
    asm = ".section .rodata\n"
    for tag, payload in data.items():
        (work/tag).write_bytes(payload)
        symbol = "nv_blob" if tag == "blob" else "nv_"+tag+"24"
        asm += f'.balign 16\n.globl {symbol}\n.hidden {symbol}\n{symbol}:\n.incbin "{tag}"\n'
    asm += '.section .note.GNU-stack,"",@progbits\n'
    subprocess.run(["gcc", "-c", "-x", "assembler", "-", "-o", "image.o"], input=asm.encode(),
                   cwd=work, check=True)
    parts = [startup, work/"image.o"]
    for unit, digest in prior.UNITS.items():
        path = twins/"source"/boot.prior.arena.prior.DIRECTORY/unit
        need(native.sha(path) == digest, "Unexpected "+unit)
        obj = "libluatex_a-"+path.stem+".o"
        cc = layout.recipe.flags(log, "luatexdir/"+str(Path(unit).parent/obj))
        if audit:
            cc.append("-DNVCP_AUDIT")
        code = prior.arrays(unit, path.read_text())
        if unit == prior.POOL:
            code = string_source(code, shape)
        code = f'#line 1 "../../../source/texk/web2c/luatexdir/{unit}"\n'+code
        subprocess.run([*cc, "-D_GNU_SOURCE", "-I", ROOT/"engine", "-I", path.parent, "-x", "c", "-c",
                        "-", "-o", work/obj], input=code.encode(), cwd=cwd, check=True)
        parts.append(work/obj)
    output = work/"kernel.o"
    subprocess.run(["gcc", "-r", *parts, "-o", output], check=True)
    return output


def build(args, extension=None):
    twins, out = args.twins.resolve(), native.destination(args.output)
    inputs = identity(twins, extension)
    with boot.v.lab.lab(args, out) as (work, setup, trees):
        data, costs = layout.layout(twins, work, trees.arms["B"])
        blob, rules, rows, times = boot.generated(twins, work, trees)
    shape = pool_shape(data["native"])

    def transform(unit, text, audit):
        code = layout.hooks(unit, text, audit)
        if unit == "tex/texfileio.c":
            code = replace(code, '#include "layout.h"', '#include "layout.h"\n#include "bulk25.h"')
            code = replace(code, "!nv_layout_open(", "!nv_select25(")
            code = replace(code, "    nv_layout_close();", "    nv_finish25();")
            code = (f'#define NV_DATA_CRC {zlib.crc32(data["native"])}u\n'
                    f'#define NV_RUN_CRC {zlib.crc32(data["runs"])}u\n'+code)
        return extension.patch(unit, code) if extension else code

    def extra(work, effects):
        start = getattr(extension, "startup", layout.startup)
        startup = start(twins, work, effects, rules, rows, args.audit)
        return objects(twins, work, startup, dict(data, blob=blob), args.audit, shape)

    start = clock()
    report = boot.prior.link(twins, out, args.audit, inputs, transform, extra)
    report.update(layout=costs, generated=times, pool=shape, link_ns=clock()-start)
    (out/"build.json").write_text(json.dumps(report))
    verify(twins, out, extension)
    print("Kernel", report["binary"], shape)


if __name__ == "__main__":
    parser = boot.v.lab.arguments()
    parser.add_argument("--audit", action="store_true")
    build(parser.parse_args())
