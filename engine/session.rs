// SPDX-License-Identifier: GPL-2.0-or-later
//! One Linux benchmark worker for a reviewed survey. No snapshot import.
use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStderr, Command, Stdio};

const MAIN: &[u8] = include_bytes!("../benchmarks/session/main.tex");
const OPTIONAL: &[u8] = include_bytes!("../benchmarks/session/optional.tex");
const BODY: &str = include_str!("../benchmarks/session/body.tex");
const HISTORY_MAIN: &[u8] = include_bytes!("../benchmarks/history/main.tex");
const TAIL: &str = include_str!("../benchmarks/history/body.tex");
const LIMIT: u64 = 128 * 1024 * 1024;
type Result<T> = std::result::Result<T, &'static str>;

fn supported_body(input: &str) -> bool {
    input.replace("nine sandpipers", "seven sandpipers")
        .replace("Afternoon at", "Morning at")
        .replace("eight herons", "five herons") == BODY
}

fn supported_tail(body: &str) -> bool {
    body == TAIL || body == TAIL.replace("seven charts", "eleven charts")
        || body == TAIL.replace(r"\section{Return sheet}",
                               "A delayed sounding required a separate sheet.\n\\clearpage\n\\section{Return sheet}")
}

fn check_project(history: bool) -> Result<(Vec<u8>, String)> {
    for entry in fs::read_dir(".").map_err(|_| "project")? {
        let entry = entry.map_err(|_| "entry")?;
        let name = entry.file_name();
        if !(matches!(name.to_str(), Some("main.tex" | "body.tex" | "main.log" | "main.aux"
                                         | "main.fls" | "main.pdf")) || history && name == "main.toc") {
            return Err("extra-file");
        }
        let meta = fs::symlink_metadata(entry.path()).map_err(|_| "metadata")?;
        if !meta.is_file() || meta.nlink() != 1 || meta.len() > 8 * 1024 * 1024 {
            return Err("unsafe-file");
        }
    }
    let main = fs::read("main.tex").map_err(|_| "main")?;
    if history && main != HISTORY_MAIN || !history && main != MAIN && main != OPTIONAL {
        return Err("prefix-changed");
    }
    let body = fs::read_to_string("body.tex").map_err(|_| "body")?;
    let accepted = if history { supported_tail(&body) } else { supported_body(&body) };
    if !accepted {
        return Err("unreviewed-body");
    }
    Ok((main, body))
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

    fn capture(launcher: &Path, history: bool) -> Result<Self> {
        let mut deps = Self { files: BTreeMap::new(), bytes: 0 };
        deps.include(launcher)?;
        deps.include(&launcher.with_file_name("novatex"))?;
        let recorder = fs::read_to_string("main.fls").map_err(|_| "recorder")?;
        let mut format = false;
        for file in recorder.lines().filter_map(|line| line.strip_prefix("INPUT ")) {
            let local = file.strip_prefix("./").unwrap_or(file);
            if matches!(local, "main.tex" | "main.aux" | "body.tex") || history && local == "main.toc" {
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
    fn start(program: &Path, history: bool) -> Result<Self> {
        let mut child = Command::new(program)
            .args(["-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                   "-no-shell-escape", "--nosocket", "-recorder", "main.tex"])
            .env("NOVATEX_SESSION", if history { "history" } else { "1" })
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
    fn capture(pages: u64, pdf_offset: u64) -> Result<Self> {
        let trace = fs::read_to_string("main.fls").map_err(|_| "recorder")?;
        let inputs: Vec<_> = trace.lines().filter_map(|line| line.strip_prefix("INPUT "))
            .map(|path| path.strip_prefix("./").unwrap_or(path))
            .filter(|path| !Path::new(path).is_absolute()).collect();
        if inputs != ["main.tex", "main.aux", "main.toc"] || pages != 20 || pdf_offset == 0 {
            return Err("unexpected-history");
        }
        let mut files = Vec::new();
        for name in ["main.pdf", "main.log", "main.fls", "main.aux", "main.toc"] {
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
    let history = env::args_os().nth(2).as_deref() == Some(std::ffi::OsStr::new("--history"));
    let initial = check_project(history)?;
    let deps = Dependencies::capture(&launcher, history)?;
    let settled = auxiliary(history)?;
    let mut worker = Worker::start(&launcher, history)?;
    let (pages, pdf_offset) = if history { worker.event("history")? } else { (0, 0) };
    let (rss, fds) = worker.event("ready")?;
    if check_project(history)? != initial {
        return Err("input-race");
    }
    let prefix = if history { Prefix::capture(pages, pdf_offset)? } else { Prefix(Vec::new()) };
    deps.validate()?;
    let mut current_aux = auxiliary(history)?;
    let evidence = if history { format!(" {pages} {pdf_offset}") } else { String::new() };
    println!("ready {rss} {fds} {} {} {}{evidence}", deps.files.len(), deps.bytes, high_water_kib()?);
    io::stdout().flush().map_err(|_| "write")?;
    for command in io::stdin().lock().lines() {
        if command.map_err(|_| "command")? != "run" {
            break;
        }
        let revision = check_project(history)?;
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
        if check_project(history)? != revision || !Path::new("main.pdf").is_file() {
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
