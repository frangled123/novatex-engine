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
      resolve({...data, elapsed_ms: performance.now() - start});
    };
    worker.postMessage(command);
  });
}

async function check() {
  const {manifest, args, variants, formatArgs, survey, surveyMiB, reuseModule, repeat} =
    await (await fetch("config.json")).json();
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
