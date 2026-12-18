# SPDX-License-Identifier: GPL-2.0-or-later
"""Original multi-file trajectories. Recreate a small lossless chart in memory."""
import struct
import zlib


def chart(phase):
    def chunk(name, data):
        return struct.pack(">I", len(data))+name+data+struct.pack(">I", zlib.crc32(name+data))
    scan = b"".join(b"\0"+bytes(45 if y >= (x//8*7+phase) % 32 else 238 for x in range(80))
                    for y in range(32))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", struct.pack(">IIBBBBB", 80, 32, 8, 0, 0, 0, 0))
            +chunk(b"IDAT", zlib.compress(scan))+chunk(b"IEND", b""))


def field():
    body = br"""\documentclass{article}
\usepackage{amsmath,graphicx,hyperref}
\usepackage{local/unit}
\begin{document}
\tableofcontents
See section~\ref{last}, page~\pageref{last} and the log~\cite{log}.
\clearpage
"""
    files = {"local/unit.sty": br"\ProvidesPackage{local/unit}\newcommand{\unit}{meters}",
             "fig/levels.png": chart(3),
             "refs/sources.bbl": br"""\begin{thebibliography}{1}
\bibitem{log} Crew journal. Coastal press, 2025.
\end{thebibliography}"""}
    for i in range(1, 9):
        name = "chapters/site%d.tex" % i
        body += ("\\input{"+name+"}\n").encode()
        files[name] = (r"\section{Station "+str(i)+"}\n"
                       r"The morning crew read the blue scale in \unit."
                       "\n" r"\begin{align*}a &= b+c \\ d &= a/2 \end{align*}" "\n").encode()
        if i == 6:
            files[name] += br"\includegraphics[width=4cm]{fig/levels.png}" + b"\n"
        if i == 8:
            files[name] += br"\label{last}\input{chapters/records/last}" + b"\n"
            files["chapters/records/last.tex"] = b"The mark was still visible at low tide.\n"
        files[name] += b"\\clearpage\n"
    files["survey.tex"] = body+b"\\input{refs/sources.bbl}\n\\end{document}\n"
    changes = [("first", files)]
    for label, name, old, new in (
            ("tail", "chapters/records/last.tex", b"low tide", b"high tide"),
            ("image", "fig/levels.png", chart(3), chart(14)),
            ("references", "refs/sources.bbl", b"Coastal press", b"Estuary press"),
            ("middle", "chapters/site4.tex", b"blue", b"green"),
            ("early", "chapters/site1.tex", b"crew", b"team"),
            ("package", "local/unit.sty", b"meters", b"feet"),
            ("preamble", "survey.tex", b"{article}", b"[11pt]{article}")):
        assert files[name].count(old) == 1
        files = files | {name: files[name].replace(old, new)}
        changes.append((label, files))
    return "field", "nested", "survey.tex", changes
