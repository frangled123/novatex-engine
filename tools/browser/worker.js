// SPDX-License-Identifier: GPL-2.0-or-later
// One trusted fixture. A fresh engine instance owns its MEMFS and memory.
"use strict";

const files = new Map();
let latexFormat;
let formatKey;
let expectedFormat;
let boundArgs;
let program;
let sequence = 0;
const used = new WeakSet();

async function digest(bytes) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(hash, byte => byte.toString(16).padStart(2, "0")).join("");
}

async function prepare(manifest, reuseModule, binding) {
  if (files.size) throw new Error("A Worker belongs to one project");
  const start = performance.now();
  const cache = await caches.open("novatex-" + new URL(".", location.href).pathname);
  let hits = 0, downloaded = 0, repaired = 0, residentBytes = 0;
  for (const [name, sha] of Object.entries(manifest)) {
    const url = new URL(name, location.href);
    const stored = await cache.match(url);
    let data = stored && await stored.arrayBuffer();
    if (stored && await digest(data) === sha) {
      hits++;
    } else {
      if (stored) repaired++;
      const response = await fetch(url, {cache: "no-store"});
      if (!response.ok) throw new Error("Resource unavailable " + name);
      data = await response.arrayBuffer();
      if (await digest(data) !== sha) throw new Error("Resource changed " + name);
      await cache.put(url, new Response(data));
      downloaded += data.byteLength;
    }
    files.set(name, new Uint8Array(data));
    residentBytes += data.byteLength;
  }
  const resourcesReady = performance.now();
  if (binding) {
    // The manifest contains only public distribution files. No project input
    // is present while the engine dumps a format.
    if (["main.tex", "station.tex", "lualatex.fmt"].some(name => files.has(name))) {
      throw new Error("Project data in format inputs");
    }
    boundArgs = JSON.stringify(binding[1]);
    const identity = [binding, navigator.userAgent, Object.entries(manifest).sort()];
    formatKey = await digest(new TextEncoder().encode(JSON.stringify(identity)));
  }
  const url = URL.createObjectURL(new Blob([files.get("engine.js")], {type: "text/javascript"}));
  try {
    importScripts(url);
  } finally {
    URL.revokeObjectURL(url);
  }
  // Only immutable code lives across runs. No Module or private source is
  // posted to another Worker, saved in Cache Storage or written to the host.
  const before = performance.now();
  if (reuseModule) program = await WebAssembly.compile(files.get("engine.wasm"));
  return {hits, downloaded, repaired, formatKey, prepare_ms: performance.now() - start,
          resource_bytes: residentBytes, resource_ms: resourcesReady - start, import_ms: before - resourcesReady,
          module_ms: program ? performance.now() - before : null,
          compilations: program ? 1 : 0};
}

async function run(request) {
  const start = performance.now();
  const surveyMiB = request.surveyMiB ?? 512;
  if (![192, 320, 512].includes(surveyMiB)) throw new Error("Unexpected survey limit");
  const memoryBytes = (request.survey ? surveyMiB : request.article ? 192 : 64) * 1024 * 1024;
  const pages = memoryBytes / 65536;
  const memory = new WebAssembly.Memory({initial: pages, maximum: pages});
  const allocated = performance.now();
  let refused = false;
  try {
    memory.grow(1);
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    refused = true;
  }
  if (!refused || memory.buffer.byteLength !== memoryBytes) throw new Error("Memory bound failed");
  const messages = [];
  function output(line) {
    messages.push(line);
    if (request.kind === "cancel" && line.includes("NV13-CANCEL")) {
      postMessage({running: true});
    }
  }
  let instantiated = 0;
  const moduleOptions = program ? {
    instantiateWasm(imports, receive) {
      const instance = new WebAssembly.Instance(program, imports);
      instantiated++;
      receive(instance, program);
      return instance.exports;
    }
  } : {wasmBinary: files.get("engine.wasm")};
  const engine = await createNovaTeX({
    thisProgram: "/bin/luahbtex",
    noInitialRun: true,
    ...moduleOptions,
    wasmMemory: memory,
    preRun: [module => {
      // Constructors can read environ before the first call to main.
      Object.assign(module.ENV, {TEXMFCNF: "/project", PWD: "/project", SOURCE_DATE_EPOCH: "1735689600",
                                 FORCE_SOURCE_DATE: "1", TZ: "UTC"});
    }],
    print: output,
    printErr: output,
  });
  const initialized = performance.now();
  if (engine.HEAPU8.buffer !== memory.buffer) throw new Error("Engine ignored the memory budget");
  const fs = engine.FS;
  if (instantiated !== Number(!!program)) throw new Error("Missed module instantiation");
  for (const state of [memory, memory.buffer, engine, fs]) {
    if (used.has(state)) throw new Error("Mutable state reused");
    used.add(state);
  }
  // Kpathsea resolves argv[0] with lstat before reading texmf.cnf.
  fs.mkdirTree("/bin");
  // Emscripten 3.1.6 checks write access on a newly created node.
  fs.writeFile("/bin/luahbtex", files.get("engine.wasm"), {mode: 0o700, canOwn: true});
  fs.chmod("/bin/luahbtex", 0o555);
  if ((fs.stat("/bin/luahbtex").mode & 0o777) !== 0o555) throw new Error("Wrong executable mode");
  fs.mkdir("/project");
  fs.chdir("/project");
  for (const [name, bytes] of files) {
    if (!name.startsWith("engine.")) fs.writeFile(name, bytes);
  }
  const resourcesStaged = performance.now();
  if (request.source !== undefined) fs.writeFile("main.tex", request.source);
  if (request.station !== undefined) fs.writeFile("station.tex", request.station);
  if (request.article && request.kind !== "format") {
    if (!latexFormat) throw new Error("No local format");
    fs.writeFile("lualatex.fmt", latexFormat);
  }
  const names = fs.readdir(".").filter(name => name !== "." && name !== "..").sort();
  const before = performance.now();
  const code = engine.callMain(request.args);
  const done = performance.now();
  const exists = name => fs.analyzePath(name).exists;
  const logName = request.kind === "format" ? "lualatex.log" : "main.log";
  const log = exists(logName) ? fs.readFile(logName, {encoding: "utf8"}) : "";
  const pdf = exists("main.pdf") ? fs.readFile("main.pdf") : null;
  const extracted = performance.now();
  if (code && !log) throw new Error(messages.join("\n").slice(-900));
  if (request.kind === "format") {
    if (code || !exists("lualatex.fmt")) throw new Error("Format creation failed " + log.slice(-700));
    latexFormat = fs.readFile("lualatex.fmt");
  }
  // Never restore a process from a linear-memory image. A constrained run
  // admits a normal full build but refuses the extra heap copy.
  let copy_ms = null, copy_bytes = 0;
  if (request.copyBudget >= memoryBytes) {
    const begin = performance.now();
    const copy = memory.buffer.slice(0);
    copy_ms = performance.now() - begin;
    copy_bytes = copy.byteLength;
    if (await digest(copy) !== await digest(memory.buffer)) throw new Error("Memory copy mismatch");
  }
  const verify = performance.now();
  const pending = latexFormat && digest(latexFormat);
  const submitted = performance.now();
  const format_sha256 = pending && await pending;
  const verified = performance.now();
  if (request.compactProof) {
    if (request.kind === "format") expectedFormat = format_sha256;
    if (!expectedFormat || format_sha256 !== expectedFormat) throw new Error("Changed format");
  }
  const payload = request.compactProof ? pdf : pdf && btoa(Array.from(pdf, byte => String.fromCharCode(byte)).join(""));
  if (request.compactProof) {
    if (code || (request.kind === "format" ? (pdf || !log.includes("Beginning to dump on file lualatex.fmt")) :
        (!pdf || !log.includes("tikz.sty") || !log.includes("lmroman10-regular.otf") ||
         /Missing character:|Overfull \\[hv]box|LaTeX Font Warning:|undefined references|Rerun to get/i.test(log)))) {
      throw new Error("Incomplete session " + request.kind + " " + log.slice(-400));
    }
    const expected = [...files.keys()].filter(k => !k.startsWith("engine."));
    if (request.kind !== "format") expected.push("main.tex", "station.tex", "lualatex.fmt");
    if (JSON.stringify(names) !== JSON.stringify(expected.sort())) throw new Error("MEMFS leak");
  }
  const finished = performance.now();
  return {
    kind: request.kind, code, ...(request.compactProof ? {entries: names.length} : {log, names}),
    memory_bytes: memory.buffer.byteLength,
    instance: ++sequence, from_module: instantiated === 1,
    growth_refused: refused, copy_bytes, copy_ms,
    fallback: (copy_bytes || request.article) ? null : "copy-budget",
    format_bytes: latexFormat?.byteLength, format_sha256,
    allocation_ms: allocated - start, memfs_ms: resourcesStaged - initialized,
    project_ms: before - resourcesStaged, extract_ms: extracted - done,
    format_digest_ms: verified - verify, digest_submit_ms: submitted - verify,
    digest_resume_ms: verified - submitted, proof_ms: finished - verified,
    worker_ms: finished - start, post_engine_ms: finished - done, pdf_bytes: pdf?.byteLength || 0,
    init_ms: initialized - start, stage_ms: before - initialized, engine_ms: done - before,
    pdf: payload,
  };
}

async function localFormat(data) {
  const start = performance.now();
  if (!formatKey || latexFormat || sequence || data.source !== undefined || data.station !== undefined ||
      JSON.stringify(data.args) !== boundArgs) {
    throw new Error("Unsafe format preparation");
  }
  const saved = data.saved;
  let decision = "fresh";
  if (saved) {
    decision = "context-changed";
    if (saved.key === formatKey) {
      decision = "damaged";
      if (saved.blob instanceof Blob && saved.blob.size === saved.size && saved.size > 0) {
        const bytes = new Uint8Array(await saved.blob.arrayBuffer());
        const sha = await digest(bytes);
        if (sha === saved.sha) {
          latexFormat = bytes;
          expectedFormat = sha;
          return {kind: "format", format_decision: "restored", format_key: formatKey,
                  format_sha256: sha, format_bytes: bytes.byteLength, pdf_bytes: 0,
                  instance: 0, worker_ms: performance.now() - start};
        }
      }
    }
  }
  const result = await run(data);
  return {...result, format_decision: decision, format_key: formatKey,
          blob: new Blob([latexFormat])};
}

self.onmessage = async ({data}) => {
  const enter = performance.timeOrigin + performance.now();
  try {
    const result = data.manifest ? await prepare(data.manifest, data.reuseModule, data.binding) :
      data.keepFormat && data.kind === "format" ? await localFormat(data) : await run(data);
    if (data.clock) {
      result.enter = enter;
      result.post = performance.timeOrigin + performance.now();
    }
    postMessage(result, result.pdf instanceof Uint8Array ? [result.pdf.buffer] : []);
  } catch (error) {
    postMessage({error: String(error), stack: String(error.stack).slice(0, 800)});
  }
};
