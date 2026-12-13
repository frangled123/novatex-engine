// SPDX-License-Identifier: GPL-2.0-or-later
//! One Linux benchmark worker for the reviewed river survey. No snapshot import.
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
const LIMIT: u64 = 128 * 1024 * 1024;
type Result<T> = std::result::Result<T, &'static str>;

fn supported_body(input: &str) -> bool {
    input.replace("nine sandpipers", "seven sandpipers")
        .replace("Afternoon at", "Morning at")
        .replace("eight herons", "five herons") == BODY
}

fn check_project() -> Result<(Vec<u8>, String)> {
    for entry in fs::read_dir(".").map_err(|_| "project")? {
        let entry = entry.map_err(|_| "entry")?;
        let name = entry.file_name();
        if !matches!(name.to_str(), Some("main.tex" | "body.tex" | "main.log" | "main.aux"
                                         | "main.fls" | "main.pdf")) {
            return Err("extra-file");
        }
        let meta = fs::symlink_metadata(entry.path()).map_err(|_| "metadata")?;
        if !meta.is_file() || meta.nlink() != 1 || meta.len() > 8 * 1024 * 1024 {
            return Err("unsafe-file");
        }
    }
    let main = fs::read("main.tex").map_err(|_| "main")?;
    if main != MAIN && main != OPTIONAL {
        return Err("prefix-changed");
    }
    let body = fs::read_to_string("body.tex").map_err(|_| "body")?;
    if !supported_body(&body) {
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

    fn capture(launcher: &Path) -> Result<Self> {
        let mut deps = Self { files: BTreeMap::new(), bytes: 0 };
        deps.include(launcher)?;
        deps.include(&launcher.with_file_name("novatex"))?;
        let recorder = fs::read_to_string("main.fls").map_err(|_| "recorder")?;
        let mut format = false;
        for file in recorder.lines().filter_map(|line| line.strip_prefix("INPUT ")) {
            if matches!(file.strip_prefix("./").unwrap_or(file), "main.tex" | "main.aux" | "body.tex") {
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
    fn start(program: &Path) -> Result<Self> {
        let mut child = Command::new(program)
            .args(["-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
                   "-no-shell-escape", "--nosocket", "-recorder", "main.tex"])
            .env("NOVATEX_SESSION", "1")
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
        "fork", "child-error", "child-memory",
    ];
    REASONS.iter().copied().find(|s| *s == reason).unwrap_or("native-declined")
}

fn auxiliary() -> Result<Vec<u8>> {
    fs::read("main.aux").map_err(|_| "missing-aux")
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
    let initial = check_project()?;
    let deps = Dependencies::capture(&launcher)?;
    let settled = auxiliary()?;
    let mut worker = Worker::start(&launcher)?;
    let (rss, fds) = worker.event("ready")?;
    if check_project()? != initial {
        return Err("input-race");
    }
    deps.validate()?;
    let mut current_aux = auxiliary()?;
    println!("ready {rss} {fds} {} {} {}", deps.files.len(), deps.bytes, high_water_kib()?);
    io::stdout().flush().map_err(|_| "write")?;
    for command in io::stdin().lock().lines() {
        if command.map_err(|_| "command")? != "run" {
            break;
        }
        let revision = check_project()?;
        if revision.0 != initial.0 {
            return Err("prefix-changed");
        }
        if auxiliary()? != current_aux {
            return Err("aux-changed");
        }
        deps.validate()?;
        if Path::new("main.pdf").exists() {
            fs::remove_file("main.pdf").map_err(|_| "stale-pdf")?;
        }
        worker.child.stdin.as_mut().ok_or("stdin")?.write_all(b"R").map_err(|_| "request")?;
        let (rss, faults) = worker.event("done")?;
        if check_project()? != revision || !Path::new("main.pdf").is_file() {
            return Err("stale-output");
        }
        deps.validate()?;
        current_aux = auxiliary()?;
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
