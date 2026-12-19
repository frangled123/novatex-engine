# SPDX-License-Identifier: GPL-2.0-or-later
"""Early rejection for ordinary, reviewed input. Meaning is checked again in C."""
import re

if __package__:
    from . import continuation
else:
    import continuation

# These are control words, not byte prefixes. Expl3 namespaces and ordinary
# text that can load a native module remain opaque. Never expand input here.
WORD = re.compile(rb"[A-Za-z]+")
OPAQUE = re.compile(rb"\\(?:file_|ior_|iow_|sys_|lua_|cs:w|str_set_convert|pdf_object|"
                    rb"hook_gput|cs_generate|char_set_catcode|sys_rand)|\{(?:luacode|luatexbase|"
                    rb"filecontents)|\.(?:so|dll|dylib)\b", re.I)
EXTRA = set(b"readline day month year setrandomseed luafunction luabytecode luafunctioncall "
            b"luabytecodecall luadef lateluafunction scantextokens begincsname lastnamedcs "
            b"catcodetable initcatcodetable savecatcodetable pdfextension "
            b"pdfmdfivesum pdffilemoddate pdffilesize pdfresettimer pdfcreationdate "
            b"pdfuniformdeviate pdfnormaldeviate pdfsetrandomseed pdfretval "
            b"newread newwrite letcharcode futurelet glet lowercase uppercase "
            b"scantokens superscript".split())
# Redefinitions of literal readers or delimiters invalidate a lexical exemption.
CHANGE = re.compile(rb"\\(?:[egx]?def|let|futurelet|(?:re)?newcommand|providecommand|"
                    rb"(?:re)?newenvironment|(?:Re)?NewDocument(?:Command|Environment)|"
                    rb"RenewDocument(?:Command|Environment))\s*\*?\s*\{?\s*\\?"
                    rb"(?:verb|verbatim|begin|end)(?![a-zA-Z@])")
START, END = b"\\begin{verbatim}", b"\\end{verbatim}"


def unsafe(data):
    """Return a reason or None. Literal handling only at top level on physical lines.

    ^^ translation is performed during token acquisition. Reject it before
    interpreting control names or delimiters, even across a control symbol.
    The sole inline exception starts *after* a direct ordinary verb delimiter.
    TeX must still corroborate this interpretation at the actual reader.
    """
    literal = masked = False
    depth = 0
    for line in data.split(b"\n"):
        line = line.removesuffix(b"\r")
        if literal:
            if END in line:
                if line.strip(b" \t") != END:
                    return "ambiguous-end"
                literal = False
            continue
        if depth == 0 and line.strip(b" \t") == START:
            masked = literal = True
            continue
        pos = 0
        while pos < len(line):
            ch = line[pos]
            if ch == 37:  # unescaped comment in ordinary input
                break
            if line.startswith(b"^^", pos):
                return "superscript"
            if ch != 92:
                if ch == 123:
                    depth += 1
                elif ch == 125:
                    depth -= 1
                if ch in (123, 46) and OPAQUE.match(line, pos):
                    return "opaque"
                pos += 1
                continue
            if OPAQUE.match(line, pos):
                return "namespace"
            if CHANGE.match(line, pos):
                return "literal-definition"
            pos += 1
            if line.startswith(b"^^", pos):
                return "superscript"
            m = WORD.match(line, pos)
            if not m:
                pos += 1  # TeX control symbol, including \% and \\
                continue
            word = m[0]
            pos = m.end()
            if word == b"verb":
                pos += int(line.startswith(b"*", pos))
                delim = line[pos:pos+1]
                if depth or not delim or delim in b" \\%\t^{}" or delim[0] >= 128:
                    return "ambiguous-verb"
                end = line.find(delim, pos+1)
                if end < 0:
                    return "unterminated-verb"
                pos, masked = end+1, True
            elif word.lower() in EXTRA or continuation.EFFECTS.fullmatch(b"\\"+word):
                return "primitive"
    if literal or masked and depth:
        return "ambiguous-literal"
    return None
