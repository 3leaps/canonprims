// SPDX-License-Identifier: MIT OR Apache-2.0
// The workerd gate worker (ES module syntax; the gate runs it with Node.js
// compatibility turned off, `no_nodejs_compat`). Any
// request returns one JSON report: the positive control, the canonprims corpus
// lines, and three probes that the isolate must refuse (compiling WebAssembly
// from bytes, code from a string, and a Node-only module).

import { attempt, corpusLines, EMPTY_WASM } from "./corpus-lines.mjs";
import { trivial } from "./trivial.mjs";

export default {
  async fetch() {
    const report = { trivial, load: null, lines: null, wasm: null, eval: null, nodeFs: null };
    try {
      const canonprims = await import("./canonprims/index.js");
      const { default: cases } = await import("./cases.mjs");
      report.load = "ok";
      report.lines = corpusLines(canonprims, cases);
    } catch (e) {
      report.load = `${e?.constructor?.name}: ${e?.message}`;
    }
    report.wasm = attempt(() => new WebAssembly.Module(EMPTY_WASM));
    report.eval = attempt(() => new Function("return 1")());
    try {
      await import("node:fs");
      report.nodeFs = { ok: true };
    } catch (e) {
      report.nodeFs = { ok: false, error: `${e?.constructor?.name}: ${e?.message}` };
    }
    return new Response(JSON.stringify(report), { headers: { "content-type": "application/json" } });
  },
};
