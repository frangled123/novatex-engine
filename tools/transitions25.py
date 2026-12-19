#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise transitions in a real nested input and re-run effect controls."""
if __package__:
    from . import verify25 as verify
else:
    import verify25 as verify

guards = verify.old.prior.verify.delivery.controls
need, study = verify.need, verify.study25


def sequence():
    main = guards.OPEN+b"Start.\\par\n\\input{outer}\n\nEnd "+b"A."+guards.END
    for letter, body in zip(b"ABCDEF", (b"Oak.", b"Oak.", br"\count255=\time Oak.",
                                       br"\count255=\time Oak.", b"Pine.", b"Pine.")):
        yield {"control.tex": main.replace(b"End A", b"End "+bytes([letter])),
               "outer.tex": b"\\input{leaf}\n", "leaf.tex": body+b"\n"}


def transitions(args):
    directory = args.checkpoint.resolve()
    info = verify.build.verify(args.twins.resolve(), directory)
    need(info["audit"], "Use audit build")
    out = verify.build.native.destination(args.output)
    data = dict(binary=info["binary"])
    with verify.v.lab.lab(args, out) as (work, setup, trees):
        rows = guards.exercise(work, setup, trees, directory, "alternating", list(sequence()), verify.ENGINE)
        timeline = []
        for i, r in enumerate(rows):
            samples = r["samples"]
            if i in (2, 3):
                need(all(s.get("reason") == "dynamic" and not s["resume"] and not s.get("saved")
                         for s in samples), "Saved volatile input")
            if i == 4:
                need(not samples[0]["resume"], "Resurrected an obsolete parent")
            if i in (1, 5):
                need(samples[0]["resume"] and not samples[0]["boundary"].get("initial"),
                     "No body on safe tail")
            timeline.append([r["revision"], r["evidence"], [[s["choice"], s["resume"], s.get("reason"),
                                                            s["extension"]] for s in samples]])
        data.update(transitions=timeline)
        study.save(out/"events.json", data)
        for project, edits in guards.g.corpus.risks():
            key = project["id"]
            if key not in ("shadow", "appears", "timestamp", "writes", "lua-read"):
                continue
            if key in ("shadow", "appears"):
                edits = [*edits, edits[0]]
            results = guards.exercise(work, setup, trees, directory, key, edits, verify.ENGINE)
            data[key] = [[r["revision"], r["evidence"],
                          [[s["choice"], s["resume"], s.get("reason")] for s in r["samples"]]] for r in results]
            study.save(out/"events.json", data)
        need(set(data) == {"binary", "transitions", "shadow", "appears", "timestamp", "writes", "lua-read"},
             "Missing risk")
    print("Validated", list(data))


if __name__ == "__main__":
    transitions(verify.old.arguments().parse_args())
