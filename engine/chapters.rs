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

fn text(body: &str) -> bool {
    !body.trim().is_empty() && body.len() <= 65536 &&
        body.bytes().all(|b| b.is_ascii_alphanumeric() || b" ,.!?:;-\n".contains(&b))
}

fn read(name: &str) -> Result<String> {
    let meta = fs::symlink_metadata(name).map_err(|_| "chapter-missing")?;
    if !meta.is_file() || meta.nlink() != 1 || meta.len() > 65536 { return Err("chapter-file"); }
    fs::read_to_string(name).map_err(|_| "chapter-read")
}

pub fn project() -> Result<(Vec<u8>, String, String)> {
    let main = read("main.tex")?;
    let mut lines = main.lines().filter(|s| !s.is_empty());
    if lines.next() != Some(r"\documentclass{article}") { return Err("article-class"); }
    let mut first = lines.next();
    if first == Some(r"\usepackage{amsmath}") { first = lines.next(); }
    if first != Some(r"\begin{document}") ||
        !lines.eq([r"\input{body.tex}", r"\end{document}"]) { return Err("article-prefix"); }
    let index = read("body.tex")?;
    let order = names(&index)?;
    let mut files: BTreeSet<&str> = order.iter().copied().collect();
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
    // NUL cannot occur in any accepted chapter. Bind both bytes and file boundaries.
    let mut content = String::new();
    for name in order {
        let value = read(name)?;
        if !text(&value) { return Err("chapter-grammar"); }
        content.push_str(&value);
        content.push('\0');
    }
    Ok((main.into_bytes(), index, content))
}

pub fn validate_seed(index: &str, recorder: &str, aux: &[u8]) -> Result<()> {
    let mut order = vec!["main.tex", "main.aux", "body.tex"];
    order.extend(names(index)?);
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
        assert!(text("Ten swifts crossed at noon.\n\nA second line."));
        for body in [r"\input{evil}", "^^5c", "%", "~", "a{b}", "a\rb", ""] {
            assert!(!text(body));
        }
        assert_eq!(names("\\input{glade-9.tex}\n\\newpage\n\\input{delta.tex}").unwrap(),
                   ["glade-9.tex", "delta.tex"]);
        for item in ["body.tex", "a/../b.tex", "main.tex", "X.tex", "b.lua", ".tex"] {
            assert!(names(&format!("\\input{{{item}}}")).is_err());
        }
    }

    #[test]
    fn recorder_and_auxiliary_bytes_are_required() {
        let index = r"\input{grove.tex}";
        let trace = "INPUT main.tex\nINPUT main.aux\nINPUT body.tex\nINPUT ./grove.tex\nINPUT main.aux";
        let aux = b"\\relax \n\\gdef \\@abspage@last{1}\n";
        assert!(validate_seed(index, trace, aux).is_ok());
        assert!(validate_seed(index, &trace.replace("grove", "bank"), aux).is_err());
        assert!(validate_seed(index, trace, b"\\relax\n\\input{grove.tex}").is_err());
    }
}
