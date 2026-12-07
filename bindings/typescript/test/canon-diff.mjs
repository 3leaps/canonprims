// SPDX-License-Identifier: MIT OR Apache-2.0
// Differential driver (docs/spec/jcs-rfc8785.md, "Conformance harness
// protocol"): one lowercase-hex input per stdin line, one result per stdout
// line, default limits. An optional argument selects the operation, as the
// Rust and Go drivers do: `jcs` (default), `vector`, `vector-canonical`,
// `sort-set`, `check-set`, `ndjson[:N]`, `ndjson-set[:N]`. An unknown one
// exits 2.
import { readFileSync, writeSync } from "node:fs";

import * as c from "@3leaps/canonprims";

const L = c.DEFAULT_LIMITS;

/** `name` or `name:N` with N plain decimal digits, at least 1. */
function headOf(mode, name) {
  if (mode === name) return [true, undefined];
  if (!mode.startsWith(name + ":")) return [false];
  const rest = mode.slice(name.length + 1);
  if (!/^[0-9]+$/.test(rest)) return [false];
  const n = Number(rest);
  if (!Number.isSafeInteger(n) || n < 1) return [false];
  return [true, n];
}

function operation(mode) {
  switch (mode) {
    case "":
    case "jcs":
      return (i) => c.canonicalize(i, L);
    case "vector":
      return (i) => c.vector(i, L).json();
    case "vector-canonical":
      return (i) => c.vectorOfCanonical(i, L).json();
    case "sort-set":
      return (i) => c.sortCanonicalSet(i, L);
    case "check-set":
      return (i) => {
        c.checkCanonicalSet(i, L);
        return i;
      };
  }
  let [ok, head] = headOf(mode, "ndjson");
  if (ok) return (i) => c.canonicalizeNdjson(i, L, head);
  [ok, head] = headOf(mode, "ndjson-set");
  if (ok) {
    return (i) => {
      const elements = c.ndjsonElements(i, L, head);
      // As the command does: the lines were bounded when selected.
      return c.assembleCanonicalSet(elements, c.limits({ maxBytes: Number.MAX_SAFE_INTEGER }));
    };
  }
  return null;
}

const mode = process.argv[2] ?? "";
const op = operation(mode);
if (op === null) {
  process.stderr.write(`canon-diff: unknown operation ${JSON.stringify(mode)}\n`);
  process.exit(2);
}

const data = readFileSync(0);
let start = 0;
const out = [];
while (start < data.length) {
  let end = data.indexOf(0x0a, start);
  if (end < 0) end = data.length;
  const line = data.subarray(start, end).toString("latin1");
  start = end + 1;
  if (line.length % 2 !== 0 || !/^[0-9a-f]*$/.test(line)) {
    process.stderr.write("canon-diff: line is not hex\n");
    process.exit(2);
  }
  try {
    out.push("ok " + Buffer.from(op(new Uint8Array(Buffer.from(line, "hex")))).toString("hex") + "\n");
  } catch (e) {
    if (!(e instanceof c.Refusal)) throw e;
    out.push(e.code + "\n");
  }
}
writeSync(1, out.join(""));
