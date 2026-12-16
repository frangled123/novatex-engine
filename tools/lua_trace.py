# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline accounting for one completed luaotfload.main call, in nanoseconds."""

from collections import Counter
from dataclasses import dataclass
import hashlib
import json

# Use the actual recorder, not a fresh lookup on the driver's search path.
PINS = {
    "ltluatex.lua": "198f940a84f322b81d04bfcaa458977330cd34f0ae2efbf0eafeef76a8453027",
    "luaotfload-main.lua": "a288ce8b68e2acbbc18bb67c2f8bdefd6a4dbf692fb68f756f2b4db56c3d0ab2",
    "luaotfload.lua": "33adcff01fe3c655eb7acb476fcb91171e4f6bf394bda3eecac68682634d6128",
    "luaotfload-configuration.lua": "fb81488992c9a23c66c5f4e589cd5ab934d7e748ceb955188bf69dded3f4b56d",
    "luaotfload-init.lua": "c2946e42dbb539ba61c5ea381b4c8f2a351397aa41294992c7899b8df7e6f552",
}
PHASES = ("resolve", "database", "exact", "first", "repeat_failed", "repeat_opened",
          "path_rest", "open", "read", "compile", "binary", "buffer", "match",
          "chunk", "init", "config", "callback", "other")
# These are overlapping views of the above, never additional phases.
VIEWS = ("alt_miss", "alt_hit", "literal", "find", "reread", "unicode1", "unicode2",
         "unicode3", "unicode4", "scripts", "fontloader_compile")
PATH_COUNTS = ("db_calls", "checks", "first", "repeat", "opened", "reopened", "entries", "reentries")
PATH = {"alt", "literal", "find"}
PHASE = {
    "main": "other", "searcher": "resolve", "resolve": "resolve", "require": "resolve",
    "kpse": "resolve", "loadfile": "resolve", "dofile": "resolve", "file": "open",
    "open": "open", "read": "read", "data_read": "read", "data": "buffer", "run": "chunk",
    **{k: k for k in ("compile", "binary", "match", "chunk", "init", "config", "callback")},
}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def parser_size(data):
    # lauxlib.c skipBOM/skipcomment. A leading # line becomes one newline.
    body = data.removeprefix(b"\xef\xbb\xbf")
    return 1 + len(body.partition(b"\n")[2]) if body.startswith(b"#") else len(body)


def inputs(fls, folder):
    """Return ordered relative evidence including every read between verified boundaries."""
    paths = [folder / row[6:] for row in fls.decode().splitlines() if row.startswith("INPUT ")]
    names = [f.name for f in paths]
    start = names.index("ltluatex.lua")
    stop = names.index("expl3.lua", start)
    records = []
    for f in paths[start:stop]:
        if f.suffix not in (".lua", ".luc", ".txt"):
            continue
        data = f.read_bytes()
        h = hashlib.sha256(data).hexdigest()
        if f.name in PINS:
            need(PINS[f.name] == h, "Changed source coordinate")
        size = len(data) if f.suffix == ".txt" else parser_size(data)
        records.append((f.name, len(data), h, size))
    need([r[0] for r in records[:3]] == list(PINS)[:3] and
         set(PINS) <= {r[0] for r in records}, "Startup boundaries")
    return records


@dataclass
class Event:
    parent: int
    kind: str
    name: str
    start: int
    end: int
    value: int
    own: int
    path: tuple = ()


def parse(raw):
    rows = [s.split() for s in raw.splitlines() if s.startswith(b"NV14 ")]
    need(len(rows) >= 3 and rows[-1] == [b"NV14", b"end"], "Missing trace")
    _, begin, count, bad = rows[0]
    need(begin == b"begin" and bad == b"0" and 1 <= int(count) <= 8192, "Failed collector")
    events, stack = {}, []
    for _, key, *fields in rows[1:-1]:
        if key == b"path":
            i, *values = map(int, fields)
            need(i == len(events) and i and not events[i].path and len(values) == 13
                 and min(values) >= 0, "Invalid path counters")
            events[i].path = tuple(values)
            continue
        i = int(key)
        parent, kind, name, start, end, value = fields
        p, a, b, v = map(int, (parent, start, end, value))
        need(i == len(events)+1 and 0 <= a <= b and v >= 0, "Invalid event")
        # Preorder. Once a subtree closes it cannot acquire another child.
        while stack and stack[-1] != p:
            need(events[stack.pop()].end <= a, "Overlapping siblings")
        if i == 1:
            need(not p and not a and b and kind == b"main" and name == b"luaotfload.lua", "Bad root")
        else:
            need(stack and p and kind != b"main", "Disconnected trace")
            parent = events[p]
            need(parent.start <= a and b <= parent.end, "Outside parent")
            parent.own -= b - a
        events[i] = Event(p, kind.decode(), name.decode(), a, b, v, b-a)
        stack.append(i)
    need(len(events) == int(count), "Truncated trace")
    return events


def search(event, ns, counts):
    db, exact, first, repeat, opened, *c = event.path
    calls, checks, n, r, a, b, _, _ = c
    need(calls and a <= n and b <= r and opened <= repeat and
         (not opened or b) and (not repeat or r), "Directory counters")
    rest = event.own - db - exact - first - repeat
    need(rest >= 0, "Overlapping search phases")
    ns.update(database=db, exact=exact, first=first, repeat_failed=repeat-opened,
              repeat_opened=opened, path_rest=rest)
    counts.update(dict(zip(PATH_COUNTS, c)))


def account(raw, records):
    events = parse(raw)
    ns, views, counts = Counter(), Counter(), Counter()
    coverage, files, chunks, matches, lookup, path_counts = [], [], [], [], [], Counter()
    transferred, data = Counter(), []
    seen = set()
    for i, e in events.items():
        k, name = e.kind, e.name
        counts[k] += 1
        need(e.own >= 0 and bool(e.path) == (k in PATH), "Missing or unexpected path detail")
        if k in PATH:
            search(e, ns, path_counts)
            view = ("alt_hit" if e.value else "alt_miss") if k == "alt" else k
            views[view] += e.own
            counts["misses"] += int(k == "alt" and not e.value)
        else:
            need(k in PHASE, "Unknown event")
            ns[PHASE[k]] += e.own
        if k == "require":
            counts["hits"] += e.value
            if not e.value:
                lookup.append(name)
        if k == "run" and e.value:
            need(name == "ffi" and e.value == 1, "Unexpected protected error")
            counts["caught"] += 1
        if k == "searcher":
            counts[f"slot{e.value}"] += 1
        if k == "file":
            need(e.value and events[e.parent].kind in ("searcher", "dofile", "loadfile"), "Bad loader")
            files.append(name)
            coverage.append((i, name))
        if k == "chunk":
            chunks.append(name)
        if k in ("compile", "binary"):
            need(events[e.parent].kind == "file" and events[e.parent].name == name, "Wrong chunk")
            transferred[e.parent] += e.value  # first bytes delivered from the prefix buffer
            if name.startswith("fontloader-") and name[11:15].isdigit():
                views["fontloader_compile"] += e.own
        if k in ("read", "data_read"):
            parent = events[e.parent]
            if k == "read":
                need(parent.kind in ("compile", "binary"), "Unassigned module read")
                transferred[parent.parent] += e.value
            else:
                need(parent.kind == "data", "Unassigned data read")
                transferred[e.parent] += e.value
        if k == "data":
            coverage.append((i, name))
            data.append((name, e.value, e.parent))
            if name in seen:
                views["reread"] += e.end-e.start
                counts["reread_bytes"] += e.value
            seen.add(name)
        if k == "match":
            matches.append((name, e.value, e.parent))
            if name == "UnicodeData.txt":
                counts["unicode"] += 1
                views[f"unicode{counts['unicode']}"] += e.own
            if name == "Scripts.txt":
                views["scripts"] += e.own
    need([e.name for e in events.values() if e.kind == "resolve"] == lookup ==
         [e.name for e in events.values() if e.kind == "run"], "Lost require")
    need(files == chunks == [e.name for e in events.values() if e.kind in ("compile", "binary")]
         and len(set(files)) == len(files), "Module execution differs")
    need(matches == data and counts["unicode"] == 4 and counts["caught"] == 1, "Data consumer mismatch")
    expected = [(n, size) for n, _, _, size in records[3:]]
    need([(n, transferred[i]) for i, n in coverage] == expected, "Recorder order or byte mismatch")
    need(len({(r[0], r[2]) for r in records}) == len({r[0] for r in records}), "Ambiguous path")
    counts["input_bytes"] = sum(r[1] for r in records[3:])
    for i, n in coverage:
        if events[i].kind == "data":
            need(events[i].value == transferred[i], "Buffered length mismatch")
            counts["data_bytes"] += transferred[i]
        else:
            counts["module_bytes"] += transferred[i]
    need(sum(ns.values()) == events[1].end, "Exclusive sum")
    return dict(total=events[1].end, phases=[ns[k] for k in PHASES], views=[views[k] for k in VIEWS],
                counts=dict(counts), paths=[path_counts[k] for k in PATH_COUNTS],
                structure=digest([(e.parent, e.kind, e.name, e.value) for e in events.values()]))
