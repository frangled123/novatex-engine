# SPDX-License-Identifier: GPL-2.0-or-later
"""Four distinct source states. The extended audit also keeps every earlier step."""
from hashlib import sha256

if __package__:
    from . import verify_continuation as review
else:
    import verify_continuation as review


# source, sha256, and cumulative replacements on a renamed local copy
HELD = {
    "caption": ("docs", "latex/bxorigcapt/bxorigcapt.tex",
                "2dc1e6978de43101684615ea818094180a9b721ad81ba37ca7178dc7584af5df",
                (("the target language.", "the selected language."),
                 ("tailored for the Esperanto language.", "written for Esperanto."),
                 ("no public commands.", "no public commands of its own."))),
    "technical": ("ams", "technote.tex",
                  "b6d7a71a0df4ecf0bb0a503e5442bcf9dd0715ee5999bc835bad5c31f79efddf",
                  (("undesirable hyphenations", "unwanted hyphenations"),
                   ("a very preliminary trial", "an early trial"),
                   ("miscellaneous remarks", "observations"))),
}

EXTRA = {
    "estuary": (("Lower crossing", "East crossing"), ("low water", "ebb tide")),
    "small": (("``quoted text", "``two words"), ("other symbols.", "further symbols.")),
    "annotations": (("Go to first page", "Return to page one"), (r"{abc}\label{sec2}", r"{Map}\label{sec2}")),
    "metadata": ((r"{abc}\label{sec3}", r"{Pier}\label{sec3}"), ("Go to first page", "Return to page one")),
    "bulletin": (("复核", "确认"), ("校准记录", "复测记录")),
    "long": (("the second scale", "the lower scale"), ("closing station", "final station")),
    "ams-sub": (("First an equation.", "Start with an equation."), ("Prime equation numbers", "Tagged equations")),
    "encoding": (("Fjord", "Fjord at noon."), (r"\begin{document}", "\\begin{document}\nNotes.\\par")),
}


def extend(entry, steps, changes):
    files = steps[-1][1]
    for index, (old, new) in enumerate(changes):
        if old == new or files[entry].count(old.encode()) != 1:
            raise ValueError("Missing edit anchor in "+entry)
        files = files | {entry: files[entry].replace(old.encode(), new.encode())}
        steps.append(("revision-"+str(index+1), files))
    return steps


def versions(args):
    old = review.audit
    original = [old.corpus.notebook(), *old.controls.trajectories(args), *old.corpus.frozen(args.docs),
                *old.corpus.supplement(args.docs, args.ams), review.project_corpus.field()]
    for key, group, entry, history in original:
        selected = [(label, files) for label, files in history if label not in ("undo", "redo", "unchanged")]
        if key in EXTRA:
            extend(entry, selected, EXTRA[key])
            history = [*history, *selected[2:]]
        yield key, group, entry, selected[:4], history
    for key, (origin, path, digest, changes) in HELD.items():
        source = (getattr(args, origin)/path).read_bytes()
        if sha256(source).hexdigest() != digest:
            raise ValueError("Unexpected holdout version "+key)
        entry = "review-"+key+".tex"
        steps = extend(entry, [("first", {entry: source})], changes)
        yield key, "new", entry, steps, steps
