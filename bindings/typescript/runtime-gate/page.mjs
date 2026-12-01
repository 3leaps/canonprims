// SPDX-License-Identifier: MIT OR Apache-2.0
// The package page's only script. It records CSP violations with a
// capture-phase listener registered before anything is imported, then runs
// the positive control and the canonprims corpus. The package must load,
// agree with Node on every case, and cause no violation at all; the policy
// itself is proven on the separate probe page. The report leaves through the
// DOM (#result), dumped by headless Chrome.

const violations = [];
window.addEventListener(
  "securitypolicyviolation",
  (e) => {
    violations.push({
      effectiveDirective: e.effectiveDirective,
      violatedDirective: e.violatedDirective,
      blockedURI: e.blockedURI,
      disposition: e.disposition,
    });
  },
  true,
);

const report = { doc: "page", page: location.pathname, trivial: null, load: null, lines: null, violations };

async function run() {
  try {
    report.trivial = (await import("./trivial.mjs")).trivial;
  } catch (e) {
    report.trivial = `${e?.constructor?.name}: ${e?.message}`;
  }
  try {
    const { corpusLines } = await import("./corpus-lines.mjs");
    const canonprims = await import("./canonprims/index.js");
    const { default: cases } = await import("./cases.mjs");
    report.load = "ok";
    report.lines = corpusLines(canonprims, cases);
  } catch (e) {
    report.load = `${e?.constructor?.name}: ${e?.message}`;
  }
}

run()
  .catch((e) => {
    report.error = `${e?.constructor?.name}: ${e?.message}`;
  })
  .finally(() => {
    setTimeout(() => {
      document.getElementById("result").textContent = JSON.stringify(report);
    }, 250);
  });
