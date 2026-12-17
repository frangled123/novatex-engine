// SPDX-License-Identifier: GPL-2.0-or-later
//! Closed grammar for trusted, flat article projects. No TeX source rewriting.
use super::{fs, Path, Result};
use std::collections::BTreeSet;
use std::os::unix::fs::MetadataExt;

pub fn names(index: &str) -> Result<Vec<&str>> {
    let mut names = Vec::new();
    for line in index.lines() {
        if line == r"\newpage" { continue; }
        let name = line.strip_prefix(r"\input{").and_then(|s| s.strip_suffix('}'))
            .ok_or("index-grammar")?;
        let stem = name.strip_suffix(".tex").ok_or("chapter-name")?;
        if stem.is_empty() || stem.len() > 48 || matches!(stem, "main" | "body")
            || !stem.as_bytes()[0].is_ascii_lowercase()
            || !stem.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
            || names.contains(&name) || names.len() >= 32 {
            return Err("chapter-name");
        }
        names.push(name);
    }
    if names.is_empty() { return Err("empty-index"); }
    Ok(names)
}

pub const CJK: &str = "\\documentclass[UTF8,fontset=fandol]{ctexart}\n\
                        \\usepackage{amsmath,unicode-math}\n\\setmathfont{XITSMath-Regular.otf}\n";

fn label(key: &str) -> bool {
    !key.is_empty() && key.len() <= 40 && key.as_bytes()[0].is_ascii_lowercase()
        && key.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b":-".contains(&b))
}

fn formula(mut s: &str) -> bool {
    if s.trim().is_empty() { return false; }
    let mut level = 0;
    while !s.is_empty() {
        if let Some(cmd) = s.strip_prefix('\\') {
            let n = cmd.bytes().take_while(u8::is_ascii_alphabetic).count();
            if !matches!(&cmd[..n], "frac" | "sqrt" | "sum" | "alpha" | "beta" | "gamma"
                | "pi" | "cdot" | "leq" | "geq" | "infty") { return false; }
            s = &cmd[n..];
            continue;
        }
        match s.as_bytes()[0] {
            b'{' if level < 12 => level += 1,
            b'}' if level > 0 => level -= 1,
            b if b.is_ascii_alphanumeric() || b" +-*/=(),.^_".contains(&b) => (),
            _ => return false,
        }
        s = &s[1..];
    }
    level == 0
}

// Only closed, single-line formulas. Never let TeX's ^^ input conversion
// synthesize a control sequence after this check.
fn text(mut body: &str, chinese: bool) -> bool {
    if body.trim().is_empty() || body.len() > 65536 || body.contains("^^") || body.contains("$$") {
        return false;
    }
    while !body.is_empty() {
        if let Some(next) = body.strip_prefix("\r\n").or_else(||
                body.strip_prefix(r"\refstepcounter{equation}")) {
            body = next;
            continue;
        }
        if let Some(next) = [r"\label{", r"\pageref{", r"\ref{"].iter()
                .find_map(|s| body.strip_prefix(s)) {
            let Some((key, rest)) = next.split_once('}') else { return false };
            if !label(key) { return false; }
            body = rest;
            continue;
        }
        let c = body.chars().next().unwrap();
        if c.is_ascii_alphanumeric() || " ,.!?:;-\n".contains(c)
            || chinese && (('\u{4e00}'..='\u{9fff}').contains(&c) || "，。！？、：；（）".contains(c)) {
            body = &body[c.len_utf8()..];
            continue;
        }
        let (source, close) = if let Some(v) = body.strip_prefix('$') { (v, "$") }
            else if let Some(v) = body.strip_prefix(r"\[") { (v, r"\]") }
            else { return false };
        let Some((expr, rest)) = source.split_once(close) else { return false };
        if !formula(expr) { return false; }
        body = rest;
    }
    true
}

fn read(name: &str) -> Result<String> {
    let meta = fs::symlink_metadata(name).map_err(|_| "chapter-missing")?;
    if !meta.is_file() || meta.nlink() != 1 || meta.len() > 65536 { return Err("chapter-file"); }
    fs::read_to_string(name).map_err(|_| "chapter-read")
}

#[derive(Default)]
struct Tree {
    order: Vec<String>,
    indexes: String,
    leaves: String,
}

impl Tree {
    fn walk(&mut self, index: &str, chinese: bool, depth: usize) -> Result<()> {
        if depth > 8 { return Err("chapter-depth"); }
        self.indexes.push_str(index);
        self.indexes.push('\0');
        for name in names(index)? {
            if self.order.len() == 32 || self.order.iter().any(|n| n == name) {
                return Err("chapter-repeat-or-limit");
            }
            self.order.push(name.to_owned());
            let source = read(name)?;
            if text(&source, chinese) {
                self.leaves.push_str(&source);
                self.leaves.push('\0');
            } else {
                self.indexes.push_str(name);
                self.indexes.push('\0');
                self.walk(&source, chinese, depth + 1)?;
            }
        }
        Ok(())
    }
}

pub fn order() -> Result<Vec<String>> {
    let mut tree = Tree::default();
    tree.walk(&read("body.tex")?, read("main.tex")?.starts_with(CJK), 1)?;
    Ok(tree.order)
}

pub fn project() -> Result<(Vec<u8>, String, String)> {
    let main = read("main.tex")?;
    let Some(header) = main.strip_suffix("\\begin{document}\n\\input{body.tex}\n\\end{document}\n")
        else { return Err("article-prefix") };
    if !matches!(header, "\\documentclass{article}\n" |
        "\\documentclass{article}\n\\usepackage{amsmath}\n" |
        "\\documentclass{article}\n\\usepackage{amsmath,amssymb}\n" | CJK) {
        return Err("article-class");
    }
    let mut tree = Tree::default();
    tree.walk(&read("body.tex")?, header == CJK, 1)?;
    let mut files: BTreeSet<&str> = tree.order.iter().map(String::as_str).collect();
    files.extend(["main.tex", "body.tex", "main.log", "main.fls", "main.aux", "main.pdf"]);
    for entry in fs::read_dir(".").map_err(|_| "project")? {
        let entry = entry.map_err(|_| "entry")?;
        let name = entry.file_name();
        if !files.contains(name.to_str().ok_or("chapter-name")?) { return Err("extra-file"); }
        let meta = fs::symlink_metadata(entry.path()).map_err(|_| "metadata")?;
        if !meta.is_file() || meta.nlink() != 1 || meta.len() > 8 * 1024 * 1024 {
            return Err("unsafe-file");
        }
    }
    Ok((main.into_bytes(), tree.indexes, tree.leaves))
}

pub fn validate_seed(names: &[String], recorder: &str, aux: &[u8]) -> Result<()> {
    let mut order = vec!["main.tex", "main.aux", "body.tex"];
    order.extend(names.iter().map(String::as_str));
    order.push("main.aux");
    let actual = recorder.lines().filter_map(|s| s.strip_prefix("INPUT "))
        .map(|s| s.strip_prefix("./").unwrap_or(s)).filter(|s| !Path::new(s).is_absolute());
    if !actual.eq(order) { return Err("chapter-order"); }
    if !aux.ends_with(b"\n") { return Err("chapter-aux"); }
    let mut lines = std::str::from_utf8(aux).map_err(|_| "chapter-aux")?.lines();
    if lines.next().map(|s| s.trim_end_matches(' ')) != Some(r"\relax") { return Err("chapter-aux"); }
    let count = lines.next_back().and_then(|s| s.strip_prefix(r"\gdef \@abspage@last{"))
        .and_then(|s| s.strip_suffix('}')).ok_or("chapter-aux")?;
    if count.is_empty() || !count.bytes().all(|c| c.is_ascii_digit()) {
        return Err("chapter-aux");
    }
    let mut keys = BTreeSet::new();
    for line in lines {
        let (key, rest) = line.strip_prefix(r"\newlabel{").and_then(|s| s.strip_suffix("}{}}"))
            .and_then(|s| s.split_once("}{{")).ok_or("chapter-aux")?;
        let (number, rest) = rest.split_once("}{").ok_or("chapter-aux")?;
        let (page, anchor) = rest.split_once("}{}{").ok_or("chapter-aux")?;
        if !label(key) || !keys.insert(key) || page.is_empty()
            || (!anchor.is_empty() && (number.is_empty() || anchor.strip_prefix("equation.") != Some(number)))
            || !number.bytes().chain(page.bytes()).all(|b| b.is_ascii_digit()) {
            return Err("chapter-aux");
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn arbitrary_names_and_prose_only() {
        assert!(text("Ten swifts crossed at noon.\n\nA second line.", false));
        assert!(text(r"两边 $x^2$ 相等。\[2a+b=c\]", true));
        assert!(!text("两边", false));
        for body in [r"\input{evil}", "^^5c", "$^^5c$", r"$\time$", "$x", "%", "~", "a{b}", "a\rb", ""] {
            assert!(!text(body, true));
        }
        assert_eq!(names("\\input{glade-9.tex}\n\\newpage\n\\input{delta.tex}").unwrap(),
                   ["glade-9.tex", "delta.tex"]);
        for item in ["body.tex", "a/../b.tex", "main.tex", "X.tex", "b.lua", ".tex"] {
            assert!(names(&format!("\\input{{{item}}}")).is_err());
        }
    }

    #[test]
    fn matching_line_endings_and_commands() {
        assert_eq!(names("\\input{ridge.tex}\r\n").unwrap(), ["ridge.tex"]);
        assert!(names("\\input{ridge.tex}\r").is_err());
        assert!(text("A\r\nB $\\frac{\\alpha}{x_1}$", false));
        assert!(text(r"\refstepcounter{equation}\label{eq:dry} See \ref{eq:dry}.", false));
        for body in [r"\ref{Bad}", r"$\fract{x}$", r"$\sqrt{\time}$", r"$a}$", r"$\frac{a$"] {
            assert!(!text(body, true));
        }
    }

    #[test]
    fn recorder_and_auxiliary_bytes_are_required() {
        let index = &["grove.tex".to_owned()];
        let trace = "INPUT main.tex\nINPUT main.aux\nINPUT body.tex\nINPUT ./grove.tex\nINPUT main.aux";
        let aux = b"\\relax \n\\gdef \\@abspage@last{1}\n";
        assert!(validate_seed(index, trace, aux).is_ok());
        let with_label = "\\relax \r\n\\newlabel{first}{{1}{3}{}{}{}}\r\n\\gdef \\@abspage@last{3}\r\n";
        assert!(validate_seed(index, trace, with_label.as_bytes()).is_ok());
        for (anchor, ok) in [("equation.1", true), ("equation.2", false), ("equation.", false)] {
            let changed = with_label.replace("{}{}{}", &format!("{{}}{{{anchor}}}{{}}"));
            assert_eq!(validate_seed(index, trace, changed.as_bytes()).is_ok(), ok);
        }
        for bad in [with_label.replace("first", r"\time"), with_label.trim_end().to_owned(),
                    with_label.replace("{3}", "{-1}"), with_label.replace(" \r", "\t\r")] {
            assert!(validate_seed(index, trace, bad.as_bytes()).is_err());
        }
        assert!(validate_seed(index, &trace.replace("grove", "bank"), aux).is_err());
        assert!(validate_seed(index, trace, b"\\relax\n\\input{grove.tex}").is_err());
    }
}
