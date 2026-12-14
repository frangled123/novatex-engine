# SPDX-License-Identifier: GPL-2.0-or-later
"""Observe a live LuaHBTeX child on Windows, including its non-system DLLs."""

import ctypes
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import threading

if __package__:
    from . import build_twins as native, check_platform, measurements
else:
    import build_twins as native
    import check_platform
    import measurements


def check_identity(expected, host, machine, wow, requested, actual, modules, binary_dir):
    # UNKNOWN in the WOW field alone is not proof of native execution.
    arch = check_platform.pe_arch(actual)
    if (arch != expected or machine != expected or not requested.samefile(actual)
            or (host == expected and wow != 0)):
        raise RuntimeError(f"Unexpected engine process {arch} {host} {machine} {wow:#x}")
    libraries = {}
    for module in modules:
        if module.suffix.lower() != ".dll":
            continue
        if module.parent != binary_dir or check_platform.pe_arch(module) != expected:
            raise RuntimeError(f"Foreign engine DLL {module.name}")
        libraries[module.name] = native.sha(module)
    return dict(host=host, machine=machine, wow=wow, image=actual.name,
                pe=arch, sha256=native.sha(actual), libraries=libraries,
                mode="native" if host == expected else "emulated")


def inspect(child, image, arch, binary_dir=None):
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = w.HANDLE(int(child._handle))

    def call(name, *args):
        if not getattr(kernel, name)(handle, *args):
            raise ctypes.WinError(ctypes.get_last_error())

    buf = ctypes.create_unicode_buffer(32768)
    length = w.DWORD(len(buf))
    call("QueryFullProcessImageNameW", 0, buf, ctypes.byref(length))
    actual = Path(buf.value).resolve()
    wow, host = w.WORD(), w.WORD()
    call("IsWow64Process2", ctypes.byref(wow), ctypes.byref(host))
    # Windows 11 ProcessMachineTypeInfo. Older Server images need only
    # IsWow64Process2 plus the live image on an x64 host.
    if host.value == 0xAA64:
        info = (w.WORD * 4)()
        call("GetProcessInformation", 9, info, ctypes.sizeof(info))
        machine = check_platform.PE_ARCH[info[0]]
    else:
        machine = check_platform.PE_ARCH[wow.value or host.value]
    if binary_dir is None:
        # Recheck the direct process for every timed TeX pass. DLL enumeration
        # happens only with the loader fully initialized at the Lua barrier.
        if (not image.samefile(actual) or machine != arch or check_platform.pe_arch(actual) != arch
                or (check_platform.PE_ARCH[host.value] == arch and wow.value != 0)):
            raise RuntimeError("Wrong live TeX process")
        return dict(pid=child.pid, image=actual.name, machine=machine, wow=wow.value)
    handles = (w.HMODULE * 1024)()
    size = w.DWORD()
    call("K32EnumProcessModulesEx", handles, ctypes.sizeof(handles), ctypes.byref(size), 3)
    if not 0 < size.value <= ctypes.sizeof(handles):
        raise RuntimeError("Incomplete module list")
    system = Path(os.environ["SystemRoot"]).resolve()
    modules = []
    for module in handles[:size.value // ctypes.sizeof(w.HMODULE)]:
        call("K32GetModuleFileNameExW", w.HMODULE(module), buf, len(buf))
        path = Path(buf.value).resolve()
        if not path.is_relative_to(system):
            modules.append(path)
    return check_identity(arch, check_platform.PE_ARCH[host.value], machine, wow.value,
                          image.resolve(), actual, modules, binary_dir.resolve())


@contextmanager
def verify_passes(engines):
    """Opt-in, scoped verification for direct PE commands only."""
    counts = {image: 0 for image in engines}

    def verify(child, path, sample):
        if path not in engines:
            raise RuntimeError("Unexpected timed child")
        sample["process"] = inspect(child, path, engines[path])
        counts[path] += 1

    token = measurements.WINDOWS_OBSERVER.set(verify)
    try:
        yield
        if not all(counts.values()):
            raise RuntimeError("Missing engine process evidence")
        print("Live TeX passes", [(p.name, engines[p], n) for p, n in counts.items()], flush=True)
    finally:
        measurements.WINDOWS_OBSERVER.reset(token)


PROBE = 'io.write("NovaTeX ready\\n")\nio.flush()\nassert(io.read(4) == "done")\n'


def observe(image, arch, root, binary_dir, environment):
    """Hold a real interpreter in Lua, rather than inspecting a short-lived launcher."""
    script = root / "machine.lua"
    script.write_text(PROBE, newline="\n")
    with subprocess.Popen([image, "--luaonly", script.name], cwd=root, env=environment,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as child:
        guard = threading.Timer(45, child.kill)
        guard.start()
        try:
            line = child.stdout.readline()
            if line.strip() != "NovaTeX ready":
                raise RuntimeError(f"Interpreter probe failed {line!r} status {child.poll()}")
            evidence = inspect(child, image, arch, binary_dir)
            # Windows text pipes may translate LF to CRLF, while Lua opens
            # standard input in binary mode. The acknowledgement has no EOL.
            output, _ = child.communicate("done", timeout=10)
            if child.returncode:
                raise RuntimeError(f"Interpreter probe failed {child.returncode} {output[-400:]}")
        finally:
            guard.cancel()
            if child.poll() is None:
                child.kill()
    print("Engine process", image.name, evidence["mode"], evidence["machine"],
          "host", evidence["host"], "WOW", evidence["wow"], evidence["sha256"],
          "DLLs", sorted(evidence["libraries"]), flush=True)
    return evidence
