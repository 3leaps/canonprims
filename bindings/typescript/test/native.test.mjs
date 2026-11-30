// SPDX-License-Identifier: MIT OR Apache-2.0
// Properties of the native TypeScript implementation: UTF-16 member order,
// byte-order marks, iterative nesting, throughput, and its SHA-256.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";

import * as canonprims from "@3leaps/canonprims";
import { Refusal, limits } from "@3leaps/canonprims";

// The package exports only its entry point; the hash module is read by path.
const { sha256Hex } = await import(new URL("../node_modules/@3leaps/canonprims/dist/sha256.js", import.meta.url).href);

const L = canonprims.DEFAULT_LIMITS;
const enc = (s) => new TextEncoder().encode(s);
const dec = (b) => new TextDecoder().decode(b);
const refusal = (f) => {
  try {
    f();
  } catch (e) {
    if (e instanceof Refusal) return [e.code, e.offset];
    throw e;
  }
  return ["ok"];
};

test("member names sort by UTF-16 code units: U+10000 before U+E000", () => {
  // Code point order would put U+E000 first; UTF-16 puts the surrogate
  // pair D800 DC00 first (RFC 8785 3.2.3).
  for (const text of ['{"\\ue000":1,"\\ud800\\udc00":2}', '{"":1,"\u{10000}":2}']) {
    assert.equal(dec(canonprims.canonicalize(text, L)), '{"\u{10000}":2,"":1}');
  }
  assert.equal(canonprims.check('{"\u{10000}":2,"":1}', L), undefined);
  assert.deepEqual(refusal(() => canonprims.check('{"":1,"\u{10000}":2}', L))[0], "not_canonical");
  // A prefix sorts first; comparison is unsigned per unit.
  assert.equal(dec(canonprims.canonicalize('{"ab":1,"a":2,"é":3,"Z":4}', L)), '{"Z":4,"a":2,"ab":1,"é":3}');
});

test("a byte-order mark is invalid_json at offset 0, never stripped", () => {
  const bom = [0xef, 0xbb, 0xbf];
  for (const body of ["1", "{}", '"a"']) {
    const input = new Uint8Array([...bom, ...enc(body)]);
    for (const verb of [canonprims.canonicalize, canonprims.check, canonprims.digest]) {
      assert.deepEqual(refusal(() => verb(input, L)), ["invalid_json", 0]);
    }
  }
  // U+FEFF inside a member name is data: it neither collides with the name
  // without it nor disappears.
  assert.equal(dec(canonprims.canonicalize('{"﻿a":1,"a":2}', L)), '{"a":2,"﻿a":1}');
  assert.deepEqual(refusal(() => canonprims.canonicalize('{"﻿a":1,"\\ufeffa":2}', L))[0], "duplicate_member");
});

test("UTF-8 is validated over the whole input before parsing", () => {
  // A grammar error comes first in the text, bad UTF-8 later: invalid_utf8 wins.
  assert.deepEqual(refusal(() => canonprims.canonicalize(new Uint8Array([0x5d, 0x22, 0xc0, 0x80, 0x22]), L)), ["invalid_utf8", 2]);
  for (const bad of [[0xed, 0xa0, 0x80], [0xf4, 0x90, 0x80, 0x80], [0xe0, 0x80, 0xaf], [0xc1, 0xbf], [0xe2, 0x82], [0xff], [0x80]]) {
    assert.deepEqual(refusal(() => canonprims.canonicalize(new Uint8Array([0x22, ...bad, 0x22]), L)), ["invalid_utf8", 1], `${bad}`);
  }
  // The largest well-formed sequences are admitted.
  assert.equal(dec(canonprims.canonicalize(new Uint8Array([0x22, 0xf4, 0x8f, 0xbf, 0xbd, 0xed, 0x9f, 0xbf, 0x22]), L)), '"\u{10fffd}퟿"');
});

test("nesting is iterative: depth 100000 with a raised maxDepth", () => {
  const depth = 100_000;
  const deep = limits({ maxDepth: depth });
  const arrays = "[".repeat(depth) + "]".repeat(depth);
  assert.equal(dec(canonprims.canonicalize(arrays, deep)), arrays);
  assert.equal(canonprims.check(arrays, deep), undefined);
  const objects = '{"b":1,"a":'.repeat(depth) + "0" + "}".repeat(depth);
  const out = dec(canonprims.canonicalize(objects, deep));
  assert.equal(out, '{"a":'.repeat(depth) + "0" + ',"b":1}'.repeat(depth));
  assert.deepEqual(refusal(() => canonprims.canonicalize(arrays, limits({ maxDepth: depth - 1 })))[0], "too_deep");
  assert.deepEqual(refusal(() => canonprims.canonicalize("[[1]]", limits({ maxDepth: 1 }))), ["too_deep", 1]);
});

test("throughput: inputs near the 16 MiB default are fast", () => {
  const started = Date.now();
  const str = '"' + "a".repeat(16 * 1024 * 1024 - 2) + '"';
  assert.equal(canonprims.canonicalize(str, L).length, str.length);
  const nums = "[" + Array.from({ length: 1_000_000 }, (_, i) => String(i * 1.5)).join(",") + "]";
  assert.equal(dec(canonprims.canonicalize(nums, L)), nums);
  const members = "{" + Array.from({ length: 200_000 }, (_, i) => `"k${(199_999 - i).toString().padStart(6, "0")}":${i}`).join(",") + "}";
  const sorted = dec(canonprims.canonicalize(members, L));
  assert.ok(sorted.startsWith('{"k000000":199999,"k000001":199998'));
  const elapsed = Date.now() - started;
  assert.ok(elapsed < 20_000, `took ${elapsed} ms`);
});

test("SHA-256 FIPS 180-4 known answers", () => {
  const kat = [
    ["", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
    ["abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"],
    ["abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"],
    [
      "abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu",
      "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1",
    ],
  ];
  for (const [msg, want] of kat) assert.equal(sha256Hex(enc(msg)), want, JSON.stringify(msg));
  assert.equal(sha256Hex(new Uint8Array(1_000_000).fill(0x61)), "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
  // Every length across the one- and two-block padding boundaries.
  for (let n = 0; n <= 200; n++) {
    const m = new Uint8Array(n).map((_, i) => (i * 31 + n) & 0xff);
    assert.equal(sha256Hex(m), createHash("sha256").update(m).digest("hex"), `length ${n}`);
  }
});

test("digest hashes the canonical bytes", () => {
  for (const text of ['{"b":1,"a":2}', "[1e21]", '"\\u00e9"', "  null  "]) {
    const want = createHash("sha256").update(canonprims.canonicalize(text, L)).digest("hex");
    assert.equal(canonprims.digest(text, L), "sha256:" + want);
  }
});

test("numbers: integer tokens, fractions and ES6 spelling", () => {
  const cases = [
    ["9007199254740992", "9007199254740992"],
    ["18446744073709551616", "18446744073709552000"],
    ["18446744073709552000", "18446744073709552000"],
    ["-0", "0"],
    ["-0.0e-0", "0"],
    ["9007199254740993.0", "9007199254740992"],
    ["1e-7", "1e-7"],
    ["0.000001", "0.000001"],
    ["1E21", "1e+21"],
    ["123456789012345680000", "123456789012345680000"],
    ["5e-324", "5e-324"],
    ["1e-400", "0"],
    [(2n ** 1000n).toString(), "1.0715086071862673e+301"],
  ];
  for (const [tok, want] of cases) assert.equal(dec(canonprims.canonicalize(tok, L)), want, tok);
  for (const [tok, code] of [
    ["9007199254740993", "integer_outside_binary64"],
    ["18446744073709551615", "integer_outside_binary64"],
    ["1" + "0".repeat(309), "integer_outside_binary64"],
    ["9".repeat(5000), "integer_outside_binary64"],
    ["1e400", "non_finite_number"],
    ["-1.8e308", "non_finite_number"],
    ["01", "invalid_json"],
    ["1.", "invalid_json"],
    ["-", "invalid_json"],
    [".5", "invalid_json"],
  ]) {
    assert.equal(refusal(() => canonprims.canonicalize(tok, L))[0], code, tok);
  }
});
