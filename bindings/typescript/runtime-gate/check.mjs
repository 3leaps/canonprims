// SPDX-License-Identifier: MIT OR Apache-2.0
// Judges one runtime report against the gate's controls and Node's corpus
// lines. Every control must give its expected result, for the expected
// reason; any other result fails the environment.
//
// Usage: node check.mjs <strict|wasm|workerd> <report.json> <node-lines.txt>

import { readFileSync } from "node:fs";

const [kind, reportPath, linesPath] = process.argv.slice(2);
const report = JSON.parse(readFileSync(reportPath, "utf8"));
const want = readFileSync(linesPath, "utf8").trimEnd().split("\n");
const failures = [];
const fail = (why) => failures.push(why);

// Positive controls and the subject.
if (report.error) fail(`the page script failed: ${report.error}`);
if (report.trivial !== "ran") fail(`positive control (trivial module) did not run: ${report.trivial}`);
if (report.load !== "ok") fail(`canonprims did not load: ${report.load}`);
if (!Array.isArray(report.lines)) fail("no corpus lines");
else if (report.lines.length !== want.length || report.lines.some((l, i) => l !== want[i])) {
  const i = report.lines.findIndex((l, j) => l !== want[j]);
  fail(`corpus lines differ from Node (${report.lines.length} vs ${want.length}; first at ${i}: ${report.lines[i]} / ${want[i]})`);
}

if (kind === "strict" || kind === "wasm") {
  const v = report.violations ?? [];
  const by = (uri) => v.filter((x) => x.blockedURI === uri && x.effectiveDirective === "script-src");
  // Code from a string is refused on both pages, by script-src.
  if (report.eval == null) fail("eval probe did not run");
  else if (report.eval.ok !== false) fail("eval probe was not refused");
  // Exactly one violation per probe: a second one means something else (the
  // package) tried the same thing and caught the error.
  if (by("eval").length !== 1) fail(`eval probe: want exactly one script-src violation for 'eval', got ${by("eval").length}`);
  if (kind === "strict") {
    // Compiling WebAssembly is refused, by script-src, as a CSP violation.
    if (report.wasm == null) fail("wasm probe did not run");
    else if (report.wasm.ok !== false) fail("wasm probe compiled under script-src 'self'");
    if (by("wasm-eval").length !== 1) fail(`wasm probe: want exactly one script-src violation for 'wasm-eval', got ${by("wasm-eval").length}`);
  } else {
    // Positive control: 'wasm-unsafe-eval' allows it.
    if (report.wasm?.ok !== true) fail(`wasm positive control failed under 'wasm-unsafe-eval': ${report.wasm?.error}`);
    if (v.some((x) => x.blockedURI === "wasm-eval")) fail("wasm page reported a wasm-eval violation");
  }
  // Nothing else may be refused: canonprims itself must cause no violation.
  const expected = new Set(kind === "strict" ? ["eval", "wasm-eval"] : ["eval"]);
  const other = v.filter((x) => !expected.has(x.blockedURI) || x.effectiveDirective !== "script-src");
  if (other.length) fail(`unexpected violations: ${JSON.stringify(other)}`);
} else if (kind === "workerd") {
  const refusedByEmbedder = (r) => r?.ok === false && /disallowed|code generation/i.test(r.error ?? "");
  if (!refusedByEmbedder(report.wasm)) fail(`wasm probe not refused by the isolate: ${JSON.stringify(report.wasm)}`);
  if (!refusedByEmbedder(report.eval)) fail(`eval probe not refused by the isolate: ${JSON.stringify(report.eval)}`);
  if (report.nodeFs?.ok !== false || !/node:fs|no such module/i.test(report.nodeFs?.error ?? "")) {
    fail(`node:fs import was not refused as a missing module: ${JSON.stringify(report.nodeFs)}`);
  }
} else {
  fail(`unknown kind ${kind}`);
}

if (failures.length) {
  for (const f of failures) console.error(`runtime-gate (${kind}): ${f}`);
  process.exit(1);
}
const extra = kind === "workerd" ? ` (wasm refused: ${report.wasm.error}; node:fs refused: ${report.nodeFs.error})` : "";
console.error(`runtime-gate (${kind}): ${want.length} corpus cases agree with Node; controls as expected${extra}`);
