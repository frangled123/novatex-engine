# SPDX-License-Identifier: GPL-2.0-or-later
"""PDF evidence independent of object numbers, compression and document metadata."""

import hashlib
from io import BytesIO
from itertools import zip_longest
import json
import re
import sys
import zlib

try:
    import pymupdf
    import pypdf
    from pypdf.generic import ArrayObject, BooleanObject, DictionaryObject, NullObject
except ImportError:
    print("Missing PDF dependency. Run python3 -m pip install -r requirements-pdf.txt", file=sys.stderr)
    raise SystemExit(2)


VERSIONS = {"PyMuPDF": pymupdf.VersionBind, "MuPDF": pymupdf.VersionFitz, "pypdf": pypdf.__version__}
PAGE_FIELDS = ("size_pt", "text", "positions", "pixels", "fonts", "font_resources", "font_runs",
               "mapping", "geometry", "links", "label")
DOCUMENT_FIELDS = ("bookmarks", "structure")


def digest(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def font_name(name):
    return re.sub(r"^[A-Z]{6}\+", "", name)


def font_resources(page, used):
    """Discard xrefs, resource aliases, duplicate subsets and unused page resources."""
    resources = {(font_name(base), kind, extension, encoding)
                 for _, extension, kind, base, _, encoding in page.get_fonts()
                 if font_name(base) in used}
    return [dict(font=name, subtype=kind, format=ext, encoding=encoding)
            for name, kind, ext, encoding in sorted(resources)]


def glyph_trace(page):
    """Use characters actually painted or mapped, including invisible text and ligatures."""
    glyphs = []
    for span in page.get_texttrace():
        font = font_name(span["font"])
        for code, gid, origin, box in span["chars"]:
            glyphs.append({"font": font, "flags": span["flags"], "size_pt": span["size"],
                           "char": chr(code), "code": f"U+{code:04X}", "gid": gid,
                           "origin_pt": list(origin), "bbox_pt": list(box)})
    return glyphs


def page_number(reader, ref):
    index = reader.get_page_number(ref)
    if index is None:
        raise RuntimeError("PDF destination refers to a missing page")
    return index + 1


def _boolean(action, key, default):
    if key not in action:
        return default
    flag = action[key]
    if not isinstance(flag, BooleanObject):
        raise RuntimeError("Invalid PDF action flag")
    return flag.value


def remote_target(action):
    """Describe the file and its own destination without opening external resources."""
    spec = action["/F"]
    if isinstance(spec, DictionaryObject):
        if (not {"/UF", "/F"}.intersection(spec) or
                set(spec) - {"/Type", "/F", "/UF", "/FS", "/DOS", "/Mac", "/Unix", "/Desc",
                             "/AFRelationship", "/Subtype"}):
            raise RuntimeError("Unsupported remote file specification")
        spec = {str(k): spec[k] for k in sorted(spec) if k != "/Type"}
    else:
        spec = {"/F": spec}
    if not all(isinstance(value, str) for value in spec.values()):
        raise RuntimeError("Unsupported remote file name")
    dest = action["/D"]
    if isinstance(dest, str):
        target = {"name": str(dest)}
    elif (isinstance(dest, ArrayObject) and len(dest) >= 2 and isinstance(dest[0], int)
          and dest[0] >= 0 and isinstance(dest[1], str)):
        # Unlike a local destination the page here is a zero-based number.
        target = {"page": int(dest[0])+1, "mode": str(dest[1]),
                  "args": [None if isinstance(x, NullObject) else float(x) for x in dest[2:]]}
    else:
        raise RuntimeError("Invalid remote PDF destination")
    return {"remote": spec, "destination": target, "new_window": _boolean(action, "/NewWindow", None)}


def target(reader, node, named):
    """Resolve explicit and named GoTo actions to the same physical destination."""
    if "/Dest" in node:
        dest = node["/Dest"]
    elif "/A" in node:
        action = node["/A"]
        kind = action["/S"]
        if kind == "/GoToR":
            return remote_target(action)
        if kind == "/URI":
            result = {"uri": str(action["/URI"])}
            if _boolean(action, "/IsMap", False):
                result["is_map"] = True
            return result
        if kind == "/Named":
            return {"action": str(action["/N"])}
        if kind != "/GoTo":
            raise RuntimeError(f"Unsupported PDF action {kind}")
        dest = action["/D"]
    else:
        return None
    if isinstance(dest, str):
        if dest not in named:
            return {"unresolved": str(dest)}
        dest = named[dest].dest_array
    # Keep the viewing mode and operands, including null (retain current zoom).
    return {"page": page_number(reader, dest[0]), "mode": str(dest[1]),
            "args": [None if isinstance(x, NullObject) else float(x) for x in dest[2:]]}


def links(reader, page, named):
    found = []
    if "/Annots" in page:
        for ref in page["/Annots"]:
            annot = ref.get_object()
            if annot.get("/Subtype") == "/Link":
                x0, y0, x1, y1 = map(float, annot["/Rect"])
                rect = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
                found.append({"rect_pdf_pt": rect, "target": target(reader, annot, named)})
    return sorted(found, key=lambda link: (link["rect_pdf_pt"], json.dumps(link["target"])))


def outline(reader, named):
    """Follow the actual ordered hierarchy, including bookmarks with no action."""
    result = []
    seen = set()

    def children(parent, level):
        if "/First" not in parent:
            return
        item = parent["/First"]
        while item:
            if id(item) in seen:
                raise RuntimeError("Cyclic PDF outline")
            seen.add(id(item))
            result.append({"level": level, "title": str(item["/Title"]),
                           "target": target(reader, item, named)})
            children(item, level + 1)
            item = item["/Next"] if "/Next" in item else None

    if "/Outlines" in reader.root_object:
        children(reader.root_object["/Outlines"], 1)
    return result


def structure(reader):
    """Compare ordered roles, replacement text and page associations, never raw MCIDs."""
    result = []

    def visit(item, level, page):
        item = item.get_object()
        if isinstance(item, ArrayObject):
            for child in item:
                visit(child, level, page)
        elif isinstance(item, DictionaryObject):
            if "/Pg" in item:
                page = page_number(reader, item["/Pg"])
            if "/S" in item:
                element = {"level": level, "page": page, "role": str(item["/S"])}
                for key in ("/Alt", "/ActualText", "/Lang"):
                    if key in item:
                        element[key[1:]] = str(item[key])
                result.append(element)
                level += 1
            if "/K" in item:
                visit(item["/K"], level, page)

    if "/StructTreeRoot" in reader.root_object:
        visit(reader.root_object["/StructTreeRoot"], 0, None)
    return result


def inspect_pdf(data, pages, evidence):
    """Enrich Poppler's page records. Full glyph lists live only for the current pair."""
    try:
        reader = pypdf.PdfReader(BytesIO(data))
        named = reader.named_destinations
        labels = reader.page_labels
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if len(doc) != len(pages) or len(reader.pages) != len(pages):
                raise RuntimeError("PDF readers disagree on page count")
            for i, page in enumerate(pages):
                source = doc[i]
                glyphs = glyph_trace(source)
                used = {g["font"] for g in glyphs}
                # A subset can assign different local glyph numbers to the same shapes.
                # Record the GID for diagnosis only. Poppler checks the actual ink.
                page.update(
                    fonts=sorted(used), font_resources=font_resources(source, used),
                    font_runs=digest([[g["font"], g["flags"]] for g in glyphs]),
                    mapping=digest([g["char"] for g in glyphs]),
                    geometry=digest([[g["size_pt"], g["origin_pt"], g["bbox_pt"]] for g in glyphs]),
                    links=links(reader, reader.pages[i], named), label=labels[i],
                )
                if evidence is not None:
                    evidence[i]["glyphs"] = glyphs
        return {"bookmarks": outline(reader, named), "structure": structure(reader)}
    except (pypdf.errors.PyPdfError, pymupdf.FileDataError, KeyError, ValueError,
            TypeError, IndexError, RecursionError) as exc:
        raise RuntimeError(f"Cannot inspect PDF semantics ({type(exc).__name__})") from exc


def clear_empty_info(copy):
    """Incrementally remove empty document properties from a disposable extraction copy."""
    with pymupdf.open(copy) as doc:
        kind, ref = doc.xref_get_key(-1, "Info")
        if kind != "xref" or not doc.can_save_incrementally():
            return False
        info = int(ref.split()[0])
        changed = False
        for key in ("Title", "Subject", "Author", "Keywords", "Creator", "Producer"):
            if doc.xref_get_key(info, key) == ("string", ""):
                doc.xref_set_key(info, key, "null")
                changed = True
        if changed:
            doc.saveIncr()
        return changed


def first_pair(left, right):
    return next((pair for pair in zip_longest(left, right) if pair[0] != pair[1]), None)


def first_pixel(left, right):
    """Find the first changed RGB sample in scan order at the comparison DPI."""
    a, b = (zlib.decompress(row["ppm"]) for row in (left, right))
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", a)
    if not header or not b.startswith(header[0]):
        return None  # The raster dimensions differ. See the page-size diagnostic.
    start = header.end()
    if len(a) != len(b) or len(a) - start != int(header[1]) * int(header[2]) * 3:
        raise RuntimeError("Incomplete RGB raster")
    for offset in range(start, len(a), 4096):
        block = a[offset:offset + 4096]
        other = b[offset:offset + 4096]
        if block != other:
            byte = offset + next(i for i, (x, y) in enumerate(zip(block, other)) if x != y)
            pixel = (byte - start) // 3
            y, x = divmod(pixel, int(header[1]))
            pos = start + 3 * pixel
            return {"xy_px": [x, y], "reference_rgb": list(a[pos:pos + 3]),
                    "candidate_rgb": list(b[pos:pos + 3])}


def glyph_at_pixel(page, pixel):
    """Provide nearby symbol evidence even when only the ink changed."""
    x, y = pixel["xy_px"]
    scale = 72 / page["dpi"]
    for glyph in page["glyphs"]:
        x0, y0, x1, y1 = glyph["bbox_pt"]
        if x0 <= (x + 1) * scale and x1 >= x * scale and y0 <= (y + 1) * scale and y1 >= y * scale:
            return glyph


def page_difference(left, right, a, b):
    if left["size_pt"] != right["size_pt"]:
        return "size_pt", left["size_pt"], right["size_pt"]
    for x, y in zip_longest(a["glyphs"], b["glyphs"]):
        if x is None or y is None:
            return "glyph", x, y
        for field in ("char", "font", "flags", "origin_pt", "size_pt", "bbox_pt"):
            if x[field] != y[field]:
                return field, x, y
    if pair := first_pair(left["font_resources"], right["font_resources"]):
        return "font resource", *pair
    if pair := first_pair(left["links"], right["links"]):
        return "link", *pair
    if left["label"] != right["label"]:
        return "label", left["label"], right["label"]
    if pair := first_pair(a["words"], b["words"]):
        return "word", *[{"text": w[0], "bbox_pt": list(map(float, w[1:]))} if w else None
                         for w in pair]
    return "pixels", None, None


def locate(reference, candidate, left, right):
    """Locate the first divergent page, and the first divergent item in reading order."""
    findings = []
    for field in DOCUMENT_FIELDS:
        # A later outline item or tag can refer to an earlier physical page.
        for pair in zip_longest(reference[field], candidate[field]):
            if pair[0] == pair[1]:
                continue
            pages = [(v.get("target") or v).get("page") for v in pair if v]
            findings.append({"kind": field, "page": min(filter(None, pages), default=None),
                             "reference": pair[0], "candidate": pair[1]})
    for i, (x, y) in enumerate(zip_longest(reference["pages"], candidate["pages"])):
        if x is None or y is None:
            findings.append({"kind": "page count", "page": i + 1,
                             "reference": len(reference["pages"]), "candidate": len(candidate["pages"])})
            break
        if any(x[key] != y[key] for key in PAGE_FIELDS):
            kind, before, after = page_difference(x, y, left[i], right[i])
            finding = {"kind": kind, "page": i + 1, "reference": before, "candidate": after}
            if x["pixels"] != y["pixels"]:
                finding["pixel"] = first_pixel(left[i], right[i])
                if kind == "pixels" and finding["pixel"]:
                    finding["reference"] = glyph_at_pixel(left[i], finding["pixel"])
                    finding["candidate"] = glyph_at_pixel(right[i], finding["pixel"])
            findings.append(finding)
            break
    return min(findings, key=lambda f: f["page"] or float("inf"), default=None)
