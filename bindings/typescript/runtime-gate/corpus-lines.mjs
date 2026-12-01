// SPDX-License-Identifier: MIT OR Apache-2.0
// One result line per corpus case, the same code in every runtime the gate
// runs (Node, the browser package pages, the workerd package worker):
// `<id> ok <digest>` or `<id> <refusal code>`. Inputs arrive as an ES module
// (cases.mjs), so no runtime needs file or network access.

const FIELDS = {
  max_bytes: "maxBytes",
  max_depth: "maxDepth",
  max_object_members: "maxObjectMembers",
  max_string_bytes: "maxStringBytes",
};

function fromHex(hex) {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(2 * i, 2 * i + 2), 16);
  return out;
}

export function corpusLines(canonprims, cases) {
  const lines = [];
  for (const k of cases) {
    const overrides = {};
    for (const [field, value] of Object.entries(k.limits)) overrides[FIELDS[field]] = value;
    const limits = canonprims.limits(overrides);
    const input =
      k.hex !== null
        ? fromHex(k.hex)
        : new TextEncoder().encode(k.generate.prefix + k.generate.unit.repeat(k.generate.count) + k.generate.suffix);
    try {
      lines.push(`${k.id} ok ${canonprims.digest(input, limits)}`);
    } catch (e) {
      if (!(e instanceof canonprims.Refusal)) throw e;
      lines.push(`${k.id} ${e.code}`);
    }
  }
  return lines;
}
