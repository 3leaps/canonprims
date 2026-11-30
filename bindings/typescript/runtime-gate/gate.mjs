// SPDX-License-Identifier: MIT OR Apache-2.0
// The browser page's only script, loaded from the page's own origin. It
// records every CSP violation, runs the positive control, the canonprims
// corpus and the two probes, then writes one JSON report into #result for the
// headless browser to dump. Nothing is fetched: the page's policy has no
// connect-src, so the report leaves through the DOM.

const violations = [];
document.addEventListener("securitypolicyviolation", (e) => {
  violations.push({
    effectiveDirective: e.effectiveDirective,
    violatedDirective: e.violatedDirective,
    blockedURI: e.blockedURI,
    disposition: e.disposition,
  });
});

const report = { page: location.pathname, trivial: null, load: null, lines: null, wasm: null, eval: null, violations };

async function run() {
  // Positive control: a dependency-free module must load.
  try {
    report.trivial = (await import("./trivial.mjs")).trivial;
  } catch (e) {
    report.trivial = `${e?.constructor?.name}: ${e?.message}`;
  }
  const helpers = await import("./corpus-lines.mjs");
  try {
    const canonprims = await import("./canonprims/index.js");
    const { default: cases } = await import("./cases.mjs");
    report.load = "ok";
    report.lines = helpers.corpusLines(canonprims, cases);
  } catch (e) {
    report.load = `${e?.constructor?.name}: ${e?.message}`;
  }
  // Probes: compiling WebAssembly from bytes, and code from a string.
  report.wasm = helpers.attempt(() => new WebAssembly.Module(helpers.EMPTY_WASM));
  report.eval = helpers.attempt(() => new Function("return 1")());
}

run()
  .catch((e) => {
    report.error = `${e?.constructor?.name}: ${e?.message}`;
  })
  .finally(() => {
    // Violation events are delivered as tasks after the refused call; let
    // them arrive before the report is written.
    setTimeout(() => {
      document.getElementById("result").textContent = JSON.stringify(report);
    }, 250);
  });
