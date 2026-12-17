// SPDX-License-Identifier: GPL-2.0-or-later
"use strict";

const cacheId = "novatex-" + new URL(".", location.href).pathname;

function dispatch(worker, command) {
  const start = performance.now();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      worker.terminate();
      reject(new Error("Worker timeout"));
    }, command.survey ? 120000 : 60000);
    worker.onerror = error => {
      clearTimeout(timer);
      reject(new Error(error.message));
    };
    worker.onmessage = ({data}) => {
      clearTimeout(timer);
      if (data.running) {
        worker.terminate();
        if (command.kind !== "cancel") return reject(new Error("Unexpected cancellation"));
        data.kind = command.kind;
        data.cancelled = true;
      }
      if (data.error) return reject(new Error(data.error + "\n" + data.stack));
      const elapsed_ms = performance.now() - start;
      resolve({...data, elapsed_ms, ...(data.worker_ms === undefined ? {} : {
        outside_worker_ms: elapsed_ms - data.worker_ms,
        gap_ms: elapsed_ms - data.init_ms - data.stage_ms - data.engine_ms,
      })});
    };
    worker.postMessage(command);
  });
}

// Keep scalar evidence only. Transfer the PDF to the client, hash it and
// release both the typed array and its buffer before the following edit.
async function series(config) {
  const origin = performance.now();
  const loads = [], rows = [], stops = [];
  let worker;
  const {manifest, args, formatArgs, surveyMiB, reuseModule, plan} = config;
  const options = {survey: true, article: true, compactProof: true, surveyMiB};
  const now = () => performance.now() - origin;

  async function retire(reason) {
    const start_ms = now();
    if (reason !== "cancel") worker.terminate();
    worker = null;
    const stopped_ms = now();
    // Probe the actual live process tree during an idle window. No forced GC.
    await new Promise(done => setTimeout(done, 800));
    stops.push({reason, worker: loads.length, start_ms, stopped_ms, end_ms: now()});
  }

  async function step(item, kind) {
    const command = {kind, ...options, args: kind === "format" ? formatArgs : args};
    if (kind !== "format") Object.assign(command, {source: item.source, station: item.station});
    const {pdf, ...row} = await dispatch(worker, command);
    row.worker = loads.length;
    row.end_ms = now();
    if (kind === "run") {
      if (!(pdf instanceof Uint8Array) || pdf.byteLength !== row.pdf_bytes) throw new Error("Missing PDF");
      const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", pdf));
      row.sha256 = Array.from(hash, b => b.toString(16).padStart(2, "0")).join("");
      row.digest_ms = now() - row.end_ms;
      row.index = item.index;
    } else if (pdf || (kind === "cancel" && !row.cancelled)) {
      throw new Error("Unexpected outcome for " + kind);
    }
    rows.push(row);
  }

  try {
    for (const item of plan) {
      if (item.kind === "open") {
        if (worker) throw new Error("Worker still active");
        worker = new Worker("worker.js");
        loads.push(await dispatch(worker, {manifest, survey: true, reuseModule}));
        await step(item, "format");
      } else if (item.kind === "cancel") {
        await step(item, "cancel");
        await retire("cancel");
        const cache = await caches.open(cacheId);
        await cache.put(new URL("XITSMath-Regular.otf", location.href), new Response("damaged"));
      } else if (item.kind === "run") {
        await step(item, "run");
      } else {
        await retire(item.kind);
      }
    }
    return {loads, rows, stops, total_ms: now()};
  } finally {
    if (worker) worker.terminate();
    await caches.delete(cacheId);
  }
}

async function check() {
  const config = await (await fetch("config.json")).json();
  if (config.plan) return series(config);
  const {manifest, args, variants, formatArgs, survey, surveyMiB, reuseModule, repeat} = config;
  const origin = performance.now();
  const rows = [], loads = [];
  let worker;
  async function open() {
    worker = new Worker("worker.js");
    loads.push(await dispatch(worker, {manifest, survey, reuseModule}));
  }
  async function run(kind, copyBudget = 64 * 1024 * 1024) {
    const result = await dispatch(worker, {kind, args: kind === "format" ? formatArgs : args,
                                           article: !!formatArgs, survey, surveyMiB, station: variants[kind], copyBudget});
    if (kind === "cancel" && !result.cancelled) throw new Error("Missed cancellation");
    rows.push({...result, worker: loads.length, end_ms: performance.now() - origin});
  }
  async function edits() {
    await run("first");
    await run("edit");
    if (repeat) {
      await run("first");
      await run("edit");
    }
  }
  try {
    await open();
    if (formatArgs) {
      await run("format");
      await edits();
      if (survey) {
        await run("cancel");
        const cache = await caches.open(cacheId);
        await cache.put(new URL("XITSMath-Regular.otf", location.href), new Response("damaged"));
        await open();
        await run("format");
        await run("repaired");
      }
      return {loads, rows};
    }
    await edits();
    await run("error");
    await run("retry", 0);
    await run("cancel");
    await open();
    await run("cached");
    worker.terminate();
    // The final Worker must reject this single stale resource and fetch it again.
    const cache = await caches.open(cacheId);
    await cache.put(new URL("station.tex", location.href), new Response("invalid"));
    await open();
    await run("repaired");
    return {loads, rows};
  } finally {
    if (worker) worker.terminate();
    await caches.delete(cacheId);
  }
}

check().catch(error => ({error: String(error), stack: String(error.stack)}))
  .then(async data => {
    const result = await fetch("result", {method: "POST", body: JSON.stringify(data)});
    if (!result.ok) throw new Error("Local report rejected");
    document.body.textContent = "Report sent locally. Close this tab and check the terminal for the verdict.";
  }).catch(() => {
    document.body.textContent = "Local report failed. Please check the terminal.";
  });
