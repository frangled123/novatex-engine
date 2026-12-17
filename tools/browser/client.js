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
      const received = performance.now();
      const elapsed_ms = received - start;
      if (command.clock && data.enter !== undefined) {
        data.queue_ms = data.enter - (performance.timeOrigin + start);
        data.reply_ms = performance.timeOrigin + received - data.post;
        data.handler_ms = data.post - data.enter;
        data.sent = performance.timeOrigin + start;
      }
      resolve({...data, elapsed_ms, ...(data.engine_ms === undefined ? {} : {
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
  const {manifest, args, formatArgs, surveyMiB, reuseModule, plan, keepFormat, rotateGap} = config;
  const options = {survey: true, article: true, compactProof: true, surveyMiB, clock: true};
  const now = () => performance.now() - origin;
  const binding = keepFormat && [config.buildKey, formatArgs, args, surveyMiB, reuseModule,
                                 "UTC", "1735689600", "format-v1"];
  let saved, start = 0, age = 0, attempts = 0, lastGap = 0;
  const hash = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
                                         b => b.toString(16).padStart(2, "0")).join("");
  const heap = () => performance.memory?.usedJSHeapSize ?? null;

  async function retire(reason) {
    const start_ms = now();
    if (reason !== "cancel") worker.terminate();
    worker = null;
    const stopped_ms = now();
    // Probe the actual live process tree during an idle window. No forced GC.
    await new Promise(done => setTimeout(done, 800));
    stops.push({reason, worker: loads.length, start_ms, stopped_ms, end_ms: now(), heap_after: heap()});
    if (reason === "switch" || reason === "end") saved = undefined;
  }

  async function step(item, kind) {
    const command = {kind, ...options, args: kind === "format" ? formatArgs : args};
    if (kind !== "format") Object.assign(command, {source: item.source, station: item.station});
    if (kind === "format" && keepFormat) {
      command.keepFormat = true;
      command.saved = saved;
      if (saved && config.faults) {
        attempts++;
        if (attempts === 1) {
          command.saved = {...saved, blob: new Blob([new Uint8Array(saved.size)])};
        } else if (attempts === 2) {
          command.saved = {...saved, key: "old-build"};
        }
      }
    }
    const {pdf, blob, ...row} = await dispatch(worker, command);
    row.worker = loads.length;
    row.end_ms = now();
    if (kind === "format" && keepFormat) {
      if (row.format_key !== loads.at(-1).formatKey) throw new Error("Format key mismatch");
      if (blob) {
        if (blob.size !== row.format_bytes || await hash(await blob.arrayBuffer()) !== row.format_sha256) {
          throw new Error("Bad exported format");
        }
        saved = {blob, sha: row.format_sha256, size: blob.size, key: row.format_key};
      } else if (!saved || saved.sha !== row.format_sha256 || saved.key !== row.format_key) {
        throw new Error("Unbound format");
      }
    }
    if (kind === "run") {
      if (!(pdf instanceof Uint8Array) || pdf.byteLength !== row.pdf_bytes) throw new Error("Missing PDF");
      row.sha256 = await hash(pdf);
      const record = [item.index, item.revision, row.sha256].join("/");
      if (await hash(new TextEncoder().encode(record)) !== item.proof) throw new Error("Native proof failed");
      row.digest_ms = now() - row.end_ms;
      row.index = item.index;
      row.checked_ms = now();
      row.request_ms = row.checked_ms - start;
      row.js_heap = heap();
      lastGap = row.gap_ms;
      age++;
      start = row.checked_ms;
    } else if (pdf || (kind === "cancel" && !row.cancelled)) {
      throw new Error("Unexpected outcome for " + kind);
    }
    rows.push(row);
  }

  async function open(item) {
    if (worker) throw new Error("Worker still active");
    worker = new Worker("worker.js");
    age = 0;
    loads.push(await dispatch(worker, {manifest, survey: true, reuseModule, binding, clock: true}));
    await step(item, "format");
  }

  try {
    for (const item of plan) {
      if (item.kind === "open") {
        await open(item);
      } else if (item.kind === "cancel") {
        await step(item, "cancel");
        await retire("cancel");
        const cache = await caches.open(cacheId);
        await cache.put(new URL("XITSMath-Regular.otf", location.href), new Response("damaged"));
      } else if (item.kind === "run") {
        if (rotateGap && age >= 4 && lastGap >= rotateGap) {
          await retire("slow");
          await open(item);
        }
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
