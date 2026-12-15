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

// Only literal, single-line formulas. Never let TeX's ^^ input conversion
// synthesize a control sequence after this check.
fn text(mut body: &str, chinese: bool) -> bool {
    if body.trim().is_empty() || body.len() > 65536 || body.contains("^^") || body.contains("$$") {
        return false;
    }
    while !body.is_empty() {
        let c = body.chars().next().unwrap();
        if c.is_ascii_alphanumeric() || " ,.!?:;-\n".contains(c)
            || chinese && (('\u{4e00}'..='\u{9fff}').contains(&c) || "，。！？、：；（）".contains(c)) {
            body = &body[c.len_utf8()..];
            continue;
        }
        let (source, close) = if let Some(v) = body.strip_prefix('$') { (v, "$") }
            else if let Some(v) = body.strip_prefix(r"\[") { (v, r"\]") }
            else { return false };
        let Some((formula, rest)) = source.split_once(close) else { return false };
        if formula.trim().is_empty() || !formula.bytes().all(|b|
            b.is_ascii_alphanumeric() || b" +-*/=(),.^_".contains(&b)) { return false; }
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
        "\\documentclass{article}\n\\usepackage{amsmath}\n" | CJK) { return Err("article-class"); }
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
    let mut lines = std::str::from_utf8(aux).map_err(|_| "chapter-aux")?.lines();
    if lines.next().map(str::trim_end) != Some(r"\relax") { return Err("chapter-aux"); }
    let count = lines.next().and_then(|s| s.strip_prefix(r"\gdef \@abspage@last{"))
        .and_then(|s| s.strip_suffix('}')).ok_or("chapter-aux")?;
    if count.is_empty() || !count.bytes().all(|c| c.is_ascii_digit()) || lines.next().is_some() {
        return Err("chapter-aux");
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
    fn recorder_and_auxiliary_bytes_are_required() {
        let index = &["grove.tex".to_owned()];
        let trace = "INPUT main.tex\nINPUT main.aux\nINPUT body.tex\nINPUT ./grove.tex\nINPUT main.aux";
        let aux = b"\\relax \n\\gdef \\@abspage@last{1}\n";
        assert!(validate_seed(index, trace, aux).is_ok());
        assert!(validate_seed(index, &trace.replace("grove", "bank"), aux).is_err());
        assert!(validate_seed(index, trace, b"\\relax\n\\input{grove.tex}").is_err());
    }
}
