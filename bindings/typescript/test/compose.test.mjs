// SPDX-License-Identifier: MIT OR Apache-2.0
// The composition helpers (docs/spec/jcs-rfc8785.md, "Composition helpers").
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";

import * as c from "@3leaps/canonprims";
import { Refusal, limits } from "@3leaps/canonprims";

const L = c.DEFAULT_LIMITS;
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

test("vector JSON is canonical and consistent", () => {
  const v = c.vector('{"b":"x\\"\\u00e9","a":[1e21]}', L);
  const canonical = '{"a":[1e+21],"b":"x\\"é"}';
  assert.equal(dec(v.canonical), canonical);
  assert.equal(v.byteLength, enc(canonical).length);
  assert.equal(v.digest, "sha256:" + createHash("sha256").update(enc(canonical)).digest("hex"));
  assert.equal(v.scheme, "jcs/rfc8785");
  const json = v.json();
  assert.equal(c.check(json, L), undefined);
  assert.equal(dec(json), `{"byte_length":${v.byteLength},"canonical":${JSON.stringify(canonical)},"digest":"${v.digest}","scheme":"jcs/rfc8785"}`);
  // The canonical bytes are a copy; the vector is frozen.
  v.canonical.fill(0);
  assert.equal(dec(v.canonical), canonical);
  assert.ok(Object.isFrozen(v));
  assert.throws(() => new c.Vector(enc("1"), Symbol("x")), TypeError);
  assert.deepEqual(refusal(() => c.vector('{"a":1,"a":2}', L))[0], "duplicate_member");
});

test("vectorOfCanonical requires canonical bytes and keeps a copy", () => {
  const input = enc('{"a":1}');
  const v = c.vectorOfCanonical(input, L);
  input[2] = 0x62;
  assert.equal(dec(v.canonical), '{"a":1}');
  assert.deepEqual(refusal(() => c.vectorOfCanonical('{ "a":1}', L)), ["not_canonical", 1]);
  assert.deepEqual(refusal(() => c.vectorOfCanonical("[", L))[0], "invalid_json");
});

test("NDJSON frames lines in order", () => {
  assert.equal(dec(c.canonicalizeNdjson('{"b":1,"a":2}\n[3]\n"x"\n', L)), '[{"a":2,"b":1},[3],"x"]');
  assert.equal(dec(c.canonicalizeNdjson("1\n2\n3\n", L, 2)), "[1,2]");
  // Bytes after the selected lines are never examined.
  assert.equal(dec(c.canonicalizeNdjson("1\n\xff garbage", L, 1)), "[1]");
  assert.deepEqual(c.ndjsonElements("1\n[2]\n", L).map(dec), ["1", "[2]"]);
});

test("NDJSON framing refusals, offsets into the input", () => {
  const cases = [
    ["", undefined, ["invalid_json", 0]],
    ["1", undefined, ["invalid_json", 1]],
    ["1\r\n", undefined, ["invalid_json", 1]],
    ["1\n\n", undefined, ["invalid_json", 2]],
    ["1\n \t\r\n", undefined, ["invalid_json", 4]],
    ["1\n2\n", 3, ["invalid_json", 4]],
    ["1\n[1,]\n", undefined, ["invalid_json", 5]],
    ['1\n{"a":1,"a":2}\n', undefined, ["duplicate_member", 9]],
  ];
  for (const [text, head, want] of cases) {
    assert.deepEqual(refusal(() => c.canonicalizeNdjson(text, L, head)), want, JSON.stringify(text));
  }
});

test("NDJSON limits: depth one shallower, size before framing", () => {
  assert.deepEqual(refusal(() => c.canonicalizeNdjson("1\n", limits({ maxDepth: 0 }))), ["too_deep", 0]);
  assert.deepEqual(refusal(() => c.canonicalizeNdjson("[1]\n", limits({ maxDepth: 1 })))[0], "too_deep");
  assert.equal(dec(c.canonicalizeNdjson("1\n", limits({ maxDepth: 1 }))), "[1]");
  // The line's LF lies beyond maxBytes: too_large, not invalid_json.
  assert.deepEqual(refusal(() => c.canonicalizeNdjson("12345\n", limits({ maxBytes: 4 }))), ["too_large", 4]);
  assert.deepEqual(refusal(() => c.canonicalizeNdjson("1\n2\n", limits({ maxBytes: 3 }))), ["too_large", 3]);
  assert.equal(dec(c.canonicalizeNdjson("1\n2\n", limits({ maxBytes: 4 }))), "[1,2]");
  assert.equal(dec(c.canonicalizeNdjson("1\n2\n", limits({ maxBytes: 2 }), 1)), "[1]");
});

test("NDJSON head must be a positive integer", () => {
  for (const bad of [0, -1]) assert.throws(() => c.canonicalizeNdjson("1\n", L, bad), RangeError);
  for (const bad of [1.5, "1", null, 1n]) assert.throws(() => c.canonicalizeNdjson("1\n", L, bad), TypeError);
});

test("canonical sets sort by canonical bytes and refuse duplicates", () => {
  assert.equal(dec(c.sortCanonicalSet('[3,1,{"b":1,"a":2},"x",[]]', L)), '["x",1,3,[],{"a":2,"b":1}]');
  assert.equal(dec(c.sortCanonicalSet("[]", L)), "[]");
  // Equal after canonicalization: member order and number spelling.
  assert.deepEqual(refusal(() => c.sortCanonicalSet('[{"a":1,"b":2},{"b":2,"a":1}]', L)), ["duplicate_set_element", 15]);
  assert.deepEqual(refusal(() => c.sortCanonicalSet("[1,1.0]", L)), ["duplicate_set_element", 3]);
  assert.deepEqual(refusal(() => c.sortCanonicalSet('{"a":[1]}', L)), ["not_an_array", 0]);
  assert.deepEqual(refusal(() => c.sortCanonicalSet('"[1]"', L)), ["not_an_array", 0]);
  assert.deepEqual(refusal(() => c.sortCanonicalSet("[1,", L))[0], "invalid_json");
  // Strings holding brackets, commas and escaped quotes split correctly.
  assert.equal(dec(c.sortCanonicalSet('["b,]","a\\"[",{"x":"}"}]', L)), '["a\\"[","b,]",{"x":"}"}]');
});

test("checkCanonicalSet", () => {
  assert.equal(c.checkCanonicalSet("[1,2]", L), undefined);
  assert.deepEqual(refusal(() => c.checkCanonicalSet("[2,1]", L)), ["not_canonical", 1]);
  assert.deepEqual(refusal(() => c.checkCanonicalSet("[1, 2]", L)), ["not_canonical", 3]);
  assert.deepEqual(refusal(() => c.checkCanonicalSet("[1,1]", L))[0], "duplicate_set_element");
});

test("assembleCanonicalSet checks each element and the assembled size", () => {
  assert.equal(dec(c.assembleCanonicalSet(["2", '{"a":1}', enc("1")], L)), '[1,2,{"a":1}]');
  assert.equal(dec(c.assembleCanonicalSet([], L)), "[]");
  assert.deepEqual(refusal(() => c.assembleCanonicalSet(["2", "1 "], L)), ["not_canonical", 1]);
  assert.deepEqual(refusal(() => c.assembleCanonicalSet(["1", "1"], L))[0], "duplicate_set_element");
  assert.deepEqual(refusal(() => c.assembleCanonicalSet(["[1]"], limits({ maxDepth: 1 })))[0], "too_deep");
  assert.deepEqual(refusal(() => c.assembleCanonicalSet(["1"], limits({ maxDepth: 0 }))), ["too_deep", 0]);
  // An empty list needs room for []; each element is sized before it is examined.
  assert.deepEqual(refusal(() => c.assembleCanonicalSet([], limits({ maxBytes: 1 }))), ["too_large", 1]);
  assert.equal(dec(c.assembleCanonicalSet(["1", "2"], limits({ maxBytes: 5 }))), "[1,2]");
  assert.deepEqual(refusal(() => c.assembleCanonicalSet(["1", "not json"], limits({ maxBytes: 5 }))), ["too_large", 5]);
  // The caller's elements are not modified.
  const e = enc("2");
  c.assembleCanonicalSet([e, "1"], L);
  assert.equal(dec(e), "2");
  assert.throws(() => c.assembleCanonicalSet(null, L), TypeError);
});

test("CODES keeps the verb codes; SET_CODES holds the set-only codes", () => {
  assert.equal(c.CODES.length, 10);
  assert.deepEqual([...c.SET_CODES], ["not_an_array", "duplicate_set_element"]);
  assert.ok(c.SET_CODES.every((code) => !c.CODES.includes(code)));
});

test("assembleCanonicalSet is lazy, ordered and keeps what it checked", () => {
  const pulled = [];
  function* items(list) {
    for (const x of list) {
      pulled.push(x);
      yield x;
    }
    throw new Error("iterable advanced past the refusal");
  }
  assert.equal(refusal(() => c.assembleCanonicalSet(items([new Uint8Array([0x5b]), "1"]), L))[0], "invalid_json");
  assert.equal(pulled.length, 1);
  // "[0]" fits in 3 bytes; the second element does not, and nothing after it
  // is requested from an endless iterable.
  let n = 0;
  function* zeros() {
    for (;;) {
      n++;
      yield "0";
    }
  }
  assert.equal(refusal(() => c.assembleCanonicalSet(zeros(), limits({ maxBytes: 3 })))[0], "too_large");
  assert.equal(n, 2);
  // An earlier refusal wins over a later element that cannot be converted.
  assert.equal(refusal(() => c.assembleCanonicalSet(["?", "\ud800"], L))[0], "invalid_json");
  // A reused buffer: the bytes checked are the bytes kept.
  function* reused() {
    const b = new Uint8Array([0x5b]);
    yield b;
    b[0] = 0x31;
    yield new Uint8Array([0x32]);
  }
  assert.equal(refusal(() => c.assembleCanonicalSet(reused(), L))[0], "invalid_json");
  function* sameView() {
    const b = new Uint8Array([0x31]);
    yield b;
    b[0] = 0x32;
    yield b;
  }
  assert.equal(new TextDecoder().decode(c.assembleCanonicalSet(sameView(), L)), "[1,2]");
});

test("oversized input is refused before it is encoded", () => {
  assert.deepEqual(refusal(() => c.canonicalize("0".repeat(10), limits({ maxBytes: 9 }))), ["too_large", 9]);
  // A string over the cap is too_large even with an unpaired surrogate (no TypeError first).
  assert.equal(refusal(() => c.canonicalize("\ud800".repeat(10), limits({ maxBytes: 9 })))[0], "too_large");
});

test("NDJSON reads only a bounded prefix, with the full-scan result", async () => {
  // Reference: the internal full-input scan (what every implementation does).
  const internal = await import(new URL("../node_modules/@3leaps/canonprims/dist/compose.js", import.meta.url));
  const enc = new TextEncoder();
  const outcome = (f) => {
    try {
      return ["ok", new TextDecoder().decode(f())];
    } catch (e) {
      if (e instanceof Refusal) return [e.code, null];
      throw e;
    }
  };
  const cores = ["", "1\n", "1\n2\n", "12\n3\n", "[1]\n", "1\r\n", " \n1\n", "1", "\n", "1\n22\n333\n", "\u00e9\n", "\ud83d\ude00\n"];
  const tails = ["", "x", "4\n", "\n\n\n", "9".repeat(5000), "\ud83d\ude00".repeat(3)];
  for (const core of cores) {
    for (const tail of tails) {
      const text = core + tail;
      const raw = enc.encode(text);
      for (let m = 0; m < 12; m++) {
        const lim = limits({ maxBytes: m });
        const rawLim = { maxBytes: m, maxDepth: lim.maxDepth, maxObjectMembers: lim.maxObjectMembers, maxStringBytes: lim.maxStringBytes };
        for (const head of [undefined, 1, 2, 3]) {
          const want = outcome(() => internal.join(internal.ndjsonElementsBytes(raw, head, rawLim)));
          assert.deepEqual(outcome(() => c.canonicalizeNdjson(raw, lim, head)), want, `${JSON.stringify(text.slice(0, 12))} m=${m} head=${head}`);
          assert.deepEqual(outcome(() => c.canonicalizeNdjson(text, lim, head)), want, `string ${JSON.stringify(text.slice(0, 12))} m=${m} head=${head}`);
        }
      }
    }
  }
  // The tail is not encoded: an unpaired surrogate after the prefix is never seen.
  assert.equal(new TextDecoder().decode(c.canonicalizeNdjson("0\n" + "x".repeat(10) + "\ud800", limits({ maxBytes: 2 }), 1)), "[0]");
});
