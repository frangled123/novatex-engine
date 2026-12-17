# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed input histories shared by diagnosis and the serial installed-CLI comparison."""

if __package__:
    from . import bench_prefix as bp
else:
    import bench_prefix as bp

CASES = ("shuttle", "loom", "echo", "grid", "session", "holdout", "canopy")
EDITS = ("main", "middle", "external")
BASELINE = "9a316130351e57f0598a690945f774f71df9a48f97bd6cb1bed1a69eec818228"


def revision(case, early, middle, tail):
    root = bp.bench.ROOT / "benchmarks" / case
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*.tex"))}
    if case == "loom":
        target = "lab/raw/check.tex"
        replacements = (
            ("main.tex", r"\(490\)", fr"\({490-early}\)"),
            ("main.tex", "500-490", f"500-{490-early}"),
            ("main.tex", "=0.020", f"={(10+early)/500:.3f}"),
            (target, r"\(301.0\)", fr"\({301+tail/10:.1f}\)"),
            (target, "301.0-300=1.0", f"{301+tail/10:.1f}-300={1+tail/10:.1f}"),
        )
    else:
        target = "records/return.tex"
        replacements = (
            ("main.tex", r"\(480\)", fr"\({480+6*early}\)"),
            ("main.tex", "{480}{120}=4.00", f"{{{480+6*early}}}{{120}}={4+early/20:.2f}"),
            ("records/gate.tex", r"\(17\)", fr"\({17+3*middle}\)"),
            ("records/gate.tex", "+17}{15}=3.00", f"+{17+3*middle}}}{{15}}={3+middle/5:.2f}"),
            (target, r"\(126\)", fr"\({126+tail}\)"),
            (target, "{126}{10}=12.6", f"{{{126+tail}}}{{10}}={12.6+tail/10:.1f}"),
        )
    for name, old, new in replacements:
        files = bp.change(files, name, old, new)
    return files


def expand(files):
    """Insert an actual survey log, with no additional page break or label."""
    path = "records/notes.tex"
    records = [fr"\par 第 {i} 班实际载客 \({25+i%17}\) 人，离岸比计划晚 \({i%4}\) 分钟。"
               for i in range(1, 41)]
    return {**files, path: files[path] + ("\n" + "\n".join(records) + "\n").encode()}


def history(case, runs=30, short=False):
    if case not in ("shuttle", "loom"):
        yield from bp.history(case, runs)
        return
    first = revision(case, 0, 0, 0)
    yield "first", first
    yield "unchanged", first
    for i in range(1, (1 if short else runs)+1):
        yield "main", revision(case, i, i-1, i-1)
        if case == "shuttle":
            yield "middle", revision(case, i, i, i-1)
        yield "external", revision(case, i, i, i)
    yield "undo", first
    if case == "shuttle":
        yield "grow", expand(first)
        yield "shrink", first
    begin = r"\begin{document}"
    yield "preamble", bp.change(first, "main.tex", begin, r"\setlength{\parindent}{3em}" + "\n" + begin)
    yield "restore", first


def plan(case, runs=30, short=False):
    return bp.bench.measurements.digest([(label, bp.daily.bench_edits.identify(files)["revision"])
                                         for label, files in history(case, runs, short)])
