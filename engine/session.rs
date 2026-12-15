// SPDX-License-Identifier: GPL-2.0-or-later
//! One Linux benchmark worker for a reviewed survey. No snapshot import.
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStderr, Command, Stdio};

mod chapters;

const MAIN: &[u8] = include_bytes!("../benchmarks/session/main.tex");
const OPTIONAL: &[u8] = include_bytes!("../benchmarks/session/optional.tex");
const BODY: &str = include_str!("../benchmarks/session/body.tex");
const HISTORY_MAIN: &[u8] = include_bytes!("../benchmarks/history/main.tex");
const TAIL: &str = include_str!("../benchmarks/history/body.tex");
const RUNOFF: &[u8] = include_bytes!("../benchmarks/history/runoff-main.tex");
const RUNOFF_TAIL: &str = include_str!("../benchmarks/history/runoff-body.tex");
const STATION: &[u8] = include_bytes!("../benchmarks/field/station.tex");
const DATA: &str = include_str!("../benchmarks/field/data.tex");
const LIMIT: u64 = 128 * 1024 * 1024;
type Result<T> = std::result::Result<T, &'static str>;

#[derive(Clone, Copy, PartialEq)]
enum Kind { Basic, History, Cjk, Plot, Chapters }

impl Kind {
    fn field(self) -> bool { matches!(self, Kind::Cjk | Kind::Plot) }

    fn template(self) -> (&'static [u8], &'static str) {
        match self {
            Kind::Cjk => (include_bytes!("../benchmarks/field/cjk.tex"),
                          include_str!("../benchmarks/field/cjk-body.tex")),
            Kind::Plot => (include_bytes!("../benchmarks/field/plot.tex"),
                           include_str!("../benchmarks/field/plot-body.tex")),
            Kind::History => (HISTORY_MAIN, TAIL),
            Kind::Basic => (MAIN, BODY),
            Kind::Chapters => unreachable!("dynamic chapter graph"),
        }
    }
}

// Only the contents of one plain-text line can vary freely. Never allow
// TeX input syntax, line endings, active characters or unreviewed macros.
fn note(body: &str) -> Option<&str> {
    body.split_once("Field note: ")?.1.split_once('\n').map(|v| v.0)
}

fn supported_body(input: &str, kind: Kind) -> bool {
    let template = kind.template().1;
    let normalized = if kind.field() {
        let Some(value) = note(input) else { return false };
        if value.trim().is_empty() || value.chars().count() > 90 ||
            !value.chars().all(|c| c.is_ascii_alphanumeric() || " ,.-".contains(c) ||
                kind == Kind::Cjk && (('\u{4e00}'..='\u{9fff}').contains(&c) || "，。".contains(c))) {
            return false;
        }
        input.replacen(&format!("Field note: {value}\n"),
                       &format!("Field note: {}\n", note(template).unwrap()), 1)
    } else { input.to_owned() };
    normalized.replace("nine sandpipers", "seven sandpipers")
        .replace("Afternoon at", "Morning at")
        .replace("eight herons", "five herons") == template
}

fn reading(data: &str) -> bool {
    let (before, after) = DATA.split_once("47").unwrap();
    data.strip_prefix(before).and_then(|s| s.strip_suffix(after))
        .is_some_and(|s| (1..=3).contains(&s.len()) && s.bytes().all(|b| b.is_ascii_digit()))
}

fn supported_tail(body: &str) -> bool {
    body == TAIL || body == TAIL.replace("seven charts", "eleven charts")
        || body == TAIL.replace(r"\section{Return sheet}",
                               "A delayed sounding required a separate sheet.\n\\clearpage\n\\section{Return sheet}")
}

fn runoff_tail(body: &str) -> bool {
    let head = RUNOFF_TAIL.strip_suffix("12 grams.\n").unwrap();
    let shifted = head.replace(r"\section{Scale reading}", "\\clearpage\n\\section{Scale reading}");
    let tail = body.strip_prefix(head).or_else(|| body.strip_prefix(&shifted));
    matches!(tail.and_then(|v| v.strip_suffix(" grams.\n")),
             Some(n) if (1..=3).contains(&n.len()) && n.bytes().all(|b| b.is_ascii_digit()))
}

fn check_project(kind: Kind) -> Result<(Vec<u8>, String, String)> {
    if kind == Kind::Chapters { return chapters::project(); }
    for entry in fs::read_dir(".").map_err(|_| "project")? {
        let entry = entry.map_err(|_| "entry")?;
        let name = entry.file_name();
        if !(matches!(name.to_str(), Some("main.tex" | "body.tex" | "main.log" | "main.aux"
                                         | "main.fls" | "main.pdf")) || kind == Kind::History && name == "main.toc"
                || kind.field() && (name == "station.tex" || name == "data.tex")) {
            return Err("extra-file");
        }
        let meta = fs::symlink_metadata(entry.path()).map_err(|_| "metadata")?;
        if !meta.is_file() || meta.nlink() != 1 || meta.len() > 8 * 1024 * 1024 {
            return Err("unsafe-file");
        }
    }
    let main = fs::read("main.tex").map_err(|_| "main")?;
    let runoff = kind == Kind::History && main == RUNOFF;
    if !runoff && main != kind.template().0 && !(kind == Kind::Basic && main == OPTIONAL) {
        return Err("prefix-changed");
    }
    let mut data = String::new();
    if kind.field() {
        if fs::read("station.tex").map_err(|_| "missing-station")? != STATION {
            return Err("station-changed");
        }
        data = fs::read_to_string("data.tex").map_err(|_| "missing-data")?;
        if !reading(&data) {
            return Err("unreviewed-data");
        }
    }
    let body = fs::read_to_string("body.tex").map_err(|_| "body")?;
    let accepted = if runoff { runoff_tail(&body) }
        else if kind == Kind::History { supported_tail(&body) }
        else { supported_body(&body, kind) };
    if !accepted {
        return Err("unreviewed-body");
    }
    Ok((main, body, data))
}

struct Dependencies {
    files: BTreeMap<PathBuf, (PathBuf, Vec<u8>)>,
    bytes: u64,
}

impl Dependencies {
    fn include(&mut self, path: &Path) -> Result<()> {
        if self.files.contains_key(path) {
            return Ok(());
        }
        let resolved = path.canonicalize().map_err(|_| "missing-dependency")?;
        let meta = fs::metadata(&resolved).map_err(|_| "unreadable")?;
        if !meta.is_file() || meta.len() > LIMIT - self.bytes {
            return Err("dependency-budget");
        }
        let data = fs::read(&resolved).map_err(|_| "unreadable")?;
        if data.len() as u64 != meta.len() {
            return Err("input-race");
        }
        self.bytes += meta.len();
        self.files.insert(path.to_owned(), (resolved, data));
        Ok(())
    }

    fn capture(launcher: &Path, kind: Kind) -> Result<Self> {
        let mut deps = Self { files: BTreeMap::new(), bytes: 0 };
        deps.include(launcher)?;
        deps.include(&launcher.with_file_name("novatex"))?;
        let recorder = fs::read_to_string("main.fls").map_err(|_| "recorder")?;
        let names = if kind == Kind::Chapters {
            let names = chapters::order()?;
            chapters::validate_seed(&names, &recorder, &auxiliary(false)?.0)?;
            names
        } else { Vec::new() };
        let mut format = false;
        for file in recorder.lines().filter_map(|line| line.strip_prefix("INPUT ")) {
            let local = file.strip_prefix("./").unwrap_or(file);
            if matches!(local, "main.tex" | "main.aux" | "body.tex") || names.iter().any(|n| n == local)
                || kind == Kind::History && local == "main.toc"
                || kind.field() && matches!(local, "station.tex" | "data.tex") {
                continue;
            }
            let path = Path::new(file);
            if !path.is_absolute() {
                return Err("unknown-local-input");
            }
            format |= path.ends_with("lualatex.fmt");
            deps.include(path)?;
        }
        let log = fs::read_to_string("main.log").map_err(|_| "log")?.replace(['\r','\n'], "");
        let mut font = false;
        for part in log.split('<').skip(1) {
            if let Some((name, _)) = part.split_once('>') {
                if [".otf", ".ttf", ".ttc", ".pfb"].iter().any(|ext| name.ends_with(ext)) {
                    deps.include(Path::new(name))?;
                    font = true;
                }
            }
        }
        if !format || !font {
            return Err("incomplete-record");
        }
        Ok(deps)
    }

    fn validate(&self) -> Result<()> {
        for (path, (target, data)) in &self.files {
            if path.canonicalize().as_ref().ok() != Some(target)
                || fs::metadata(path).map_err(|_| "missing")?.len() != data.len() as u64
                || fs::read(path).map_err(|_| "read")? != *data {
                return Err("dependency-changed");
            }
        }
        Ok(())
    }
}

struct Worker {
    child: Child,
    events: BufReader<ChildStderr>,
}

impl Drop for Worker {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let _ = self.child.wait();
    }
}

impl Worker {
    fn start(program: &Path, kind: Kind, main: &[u8]) -> Result<Self> {
        let mode = match kind {
            Kind::History => "history",
            Kind::Cjk => "field-cjk",
            Kind::Chapters if main.starts_with(chapters::CJK.as_bytes()) => "field-cjk",
            _ => "1",
        };
        let mut child = Command::new(program)
            .args(["-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                   "-no-shell-escape", "--nosocket", "-recorder", "main.tex"])
            .env("NOVATEX_SESSION", mode)
            .stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped())
            .spawn().map_err(|_| "launch")?;
        let events = BufReader::new(child.stderr.take().ok_or("stderr")?);
        Ok(Self { child, events })
    }

    fn event(&mut self, expected: &str) -> Result<(u64, u64)> {
        let mut line = String::new();
        loop {
            line.clear();
            if self.events.read_line(&mut line).map_err(|_| "protocol")? == 0 {
                return Err("engine-exit");
            }
            let Some(msg) = line.strip_prefix("NV6 ") else { continue };
            let fields: Vec<_> = msg.split_whitespace().collect();
            match fields.as_slice() {
                [kind, x, y] if *kind == expected => {
                    return Ok((x.parse().map_err(|_| "protocol")?, y.parse().map_err(|_| "protocol")?));
                }
                ["fallback", reason] => return Err(native_reason(reason)),
                _ => return Err("protocol"),
            }
        }
    }
}

fn native_reason(reason: &str) -> &'static str {
    const REASONS: &[&str] = &[
        "proc-fd", "unexpected-handle", "handle-mode", "nonseekable", "missing-handle",
        "unsafe-boundary", "flush", "memory-limit", "thread-count", "descriptor-changed",
        "fork", "child-error", "child-memory", "shipout-history",
    ];
    REASONS.iter().copied().find(|s| *s == reason).unwrap_or("native-declined")
}

fn auxiliary(history: bool) -> Result<(Vec<u8>, Vec<u8>)> {
    let aux = fs::read("main.aux").map_err(|_| "missing-aux")?;
    let toc = if history { fs::read("main.toc").map_err(|_| "missing-toc")? } else { Vec::new() };
    Ok((aux, toc))
}

// Only the reviewed chapter boundary can retain written output. Truncating
// an fd to its old offset does not repair overwritten bytes before that point.
struct Prefix(Vec<(&'static str, Vec<u8>)>);

impl Prefix {
    fn capture(pages: u64, pdf_offset: u64, kind: Kind) -> Result<Self> {
        let trace = fs::read_to_string("main.fls").map_err(|_| "recorder")?;
        let inputs: Vec<_> = trace.lines().filter_map(|line| line.strip_prefix("INPUT "))
            .map(|path| path.strip_prefix("./").unwrap_or(path))
            .filter(|path| !Path::new(path).is_absolute()).collect();
        if kind == Kind::Chapters {
            if inputs != ["main.tex", "main.aux"] { return Err("unexpected-chapter-prefix"); }
        } else if kind.field() {
            if inputs != ["main.tex", "station.tex", "main.aux"] {
                return Err("unexpected-field-prefix");
            }
        } else if inputs != ["main.tex", "main.aux", "main.toc"] || pages != 20 || pdf_offset == 0 {
            return Err("unexpected-history");
        }
        let mut files = Vec::new();
        for name in ["main.pdf", "main.log", "main.fls", "main.aux", "main.toc"] {
            if kind != Kind::History && matches!(name, "main.pdf" | "main.toc") { continue; }
            let bytes = fs::read(name).map_err(|_| "prefix-read")?;
            if name == "main.pdf" && (bytes.len() as u64 != pdf_offset || !bytes.starts_with(b"%PDF-")) {
                return Err("pdf-offset");
            }
            files.push((name, bytes));
        }
        Ok(Self(files))
    }

    fn validate(&self) -> Result<()> {
        for (name, prefix) in &self.0 {
            if !fs::read(name).map_err(|_| "prefix-read")?.starts_with(prefix) {
                return Err("output-prefix-changed");
            }
        }
        Ok(())
    }
}

fn high_water_kib() -> Result<u64> {
    let rss = fs::read_to_string("/proc/self/status").map_err(|_| "proc-status")?
        .lines().find_map(|line| line.strip_prefix("VmHWM:"))
        .and_then(|value| value.split_whitespace().next()?.parse().ok())
        .ok_or("manager-rss")?;
    if rss > 262144 {
        return Err("manager-budget");
    }
    Ok(rss)
}

fn run() -> Result<()> {
    let launcher = PathBuf::from(env::args_os().nth(1).ok_or("launcher")?);
    let kind = match env::args_os().nth(2) {
        None => Kind::Basic,
        Some(arg) if arg == "--history" => Kind::History,
        Some(arg) if arg == "--field-cjk" => Kind::Cjk,
        Some(arg) if arg == "--field-plot" => Kind::Plot,
        Some(arg) if arg == "--chapters" => Kind::Chapters,
        _ => return Err("unknown-mode"),
    };
    let history = kind == Kind::History;
    let initial = check_project(kind)?;
    let deps = Dependencies::capture(&launcher, kind)?;
    let settled = auxiliary(history)?;
    let mut worker = Worker::start(&launcher, kind, &initial.0)?;
    let (pages, pdf_offset) = if history { worker.event("history")? } else { (0, 0) };
    let (rss, fds) = worker.event("ready")?;
    if check_project(kind)? != initial {
        return Err("input-race");
    }
    let prefix = if kind != Kind::Basic { Prefix::capture(pages, pdf_offset, kind)? }
                 else { Prefix(Vec::new()) };
    deps.validate()?;
    let mut current_aux = auxiliary(history)?;
    let evidence = if history { format!(" {pages} {pdf_offset}") } else { String::new() };
    println!("ready {rss} {fds} {} {} {}{evidence}", deps.files.len(), deps.bytes, high_water_kib()?);
    io::stdout().flush().map_err(|_| "write")?;
    for command in io::stdin().lock().lines() {
        if command.map_err(|_| "command")? != "run" {
            break;
        }
        let revision = check_project(kind)?;
        if kind == Kind::Chapters && revision.1 != initial.1 { return Err("index-changed"); }
        if revision.0 != initial.0 {
            return Err("prefix-changed");
        }
        let observed = auxiliary(history)?;
        if observed.1 != current_aux.1 {
            return Err("toc-changed");
        }
        if observed.0 != current_aux.0 {
            return Err("aux-changed");
        }
        deps.validate()?;
        prefix.validate()?;
        if !history && Path::new("main.pdf").exists() {
            fs::remove_file("main.pdf").map_err(|_| "stale-pdf")?;
        }
        worker.child.stdin.as_mut().ok_or("stdin")?.write_all(b"R").map_err(|_| "request")?;
        let (rss, faults) = worker.event("done")?;
        if check_project(kind)? != revision || !Path::new("main.pdf").is_file() {
            return Err("stale-output");
        }
        prefix.validate()?;
        deps.validate()?;
        current_aux = auxiliary(history)?;
        if current_aux != settled {
            return Err("rerun-required");
        }
        println!("done {rss} {faults} {}", high_water_kib()?);
        io::stdout().flush().map_err(|_| "write")?;
    }
    Ok(())
}

fn main() {
    if let Err(reason) = run() {
        println!("fallback {reason}");
        std::process::exit(75);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn runoff_changes_only_reading_and_pagination() {
        assert!(runoff_tail(RUNOFF_TAIL));
        assert!(runoff_tail(&RUNOFF_TAIL.replace(r"\section", "\\clearpage\n\\section")));
        for value in ["", "9999", r"\today", "^^61", "-1"] {
            assert!(!runoff_tail(&RUNOFF_TAIL.replace("12 grams.", &format!("{value} grams."))));
        }
        assert!(!runoff_tail(&RUNOFF_TAIL.replace("{guide}", "{sample}")));
    }

    #[test]
    fn restrict_edits_to_reviewed_fields() {
        for profile in [Kind::Plot, Kind::Cjk] {
            let template = profile.template().1;
            let replace = |s: &str| template.replace(note(template).unwrap(), s);
            assert!(supported_body(&replace("Water level 03.5, east bank."), profile));
            assert_eq!(supported_body(&replace("今天下雨。"), profile), profile == Kind::Cjk);
            for bad in ["", " ", r"\directlua{print(1)}", "%", "a\nb", "^^41", "#", "~", "$"] {
                assert!(!supported_body(&replace(bad), profile));
            }
            assert!(!supported_body(&replace(&"x".repeat(91)), profile));
            assert!(!supported_body(&template.replace("data.tex", "station.tex"), profile));
            assert!(!supported_body(template, Kind::Basic));
        }
    }

    #[test]
    fn outside_readings_never_extend_the_grammar() {
        assert!(reading(&DATA.replace("47", "123")));
        for bad in ["", "-5", "1234", "1%", "1\n", "1.5", r"\relax"] {
            assert!(!reading(&DATA.replace("47", bad)));
        }
        assert!(!reading(&DATA.replace("station", "input")));
    }
}
