// SPDX-License-Identifier: MIT OR Apache-2.0
/**
 * RFC 8785 JSON canonicalization over a strict I-JSON loader.
 *
 * A native TypeScript implementation of the `jcs/rfc8785` scheme with no
 * dependencies and no WebAssembly: it runs unchanged in Node.js, Deno, Bun,
 * browsers (including pages with a strict Content Security Policy) and edge
 * isolates. The same four verbs as Rust, Go and Python:
 * {@link canonicalize}, {@link check}, {@link digest} and
 * {@link schemeInfo}, plus the composition helpers ({@link vector},
 * {@link canonicalizeNdjson}, {@link sortCanonicalSet} and friends). Input is
 * a `Uint8Array` (or any `ArrayBufferView`, read as its bytes); a string is
 * encoded as UTF-8 and nothing else, and a string with an unpaired surrogate
 * (which has no UTF-8 form) is a `TypeError`. An input with no canonical
 * form throws {@link Refusal} with one normative code; nothing is repaired.
 */

import {
  Vector,
  assembleCanonicalSetBytes,
  checkCanonicalSetBytes,
  join,
  makeVector,
  ndjsonElementsBytes,
  sortCanonicalSetBytes,
} from "./compose.js";
import { type RawLimits, canonicalizeBytes, checkBytes } from "./parse.js";
import { CODES, type Code, Refusal, SET_CODES } from "./refusal.js";
import { sha256Hex } from "./sha256.js";
import { PACKAGE_VERSION } from "./version.js";

export { CODES, Refusal, SET_CODES, Vector };
export type { Code };

/**
 * Explicit resource limits; every verb takes one. Exceeding a limit is a
 * `too_large` or `too_deep` refusal. A limit of 0 allows none of that thing; a
 * negative limit behaves as 0, and a limit above `Number.MAX_SAFE_INTEGER`
 * behaves as that maximum. Each limit must be an integer `number`.
 */
export interface Limits {
  readonly maxBytes: number;
  readonly maxDepth: number;
  readonly maxObjectMembers: number;
  readonly maxStringBytes: number;
}

export interface SchemeInfo {
  readonly scheme: string;
  readonly spec: string;
  readonly corpus: string;
  readonly corpusDigest: string;
}

export type Input = ArrayBufferView | string;

/** The sha256 of the conformance corpus MANIFEST.json this build was gated against. */
const CORPUS_DIGEST = "sha256:de3ac543580ddb90f7e3a6e72239097274d3635ea783f302a9260b5a7d0c8d90";

/** The documented defaults, shared by every canonprims implementation. */
export const DEFAULT_LIMITS: Limits = Object.freeze({
  maxBytes: 16 * 1024 * 1024,
  maxDepth: 128,
  maxObjectMembers: 1024 * 1024,
  maxStringBytes: 16 * 1024 * 1024,
});

/** Limits with the documented defaults, overridden field by field. */
export function limits(overrides: Partial<Limits> = {}): Limits {
  return Object.freeze({ ...DEFAULT_LIMITS, ...overrides });
}

function limit(l: Limits, name: keyof Limits): number {
  const v = l[name];
  if (typeof v !== "number" || !Number.isInteger(v)) {
    throw new TypeError(`canonprims: limits.${name} must be an integer number, got ${String(v)}`);
  }
  return Math.min(Math.max(v, 0), Number.MAX_SAFE_INTEGER);
}

function raw(l: Limits): RawLimits {
  if (l === null || typeof l !== "object") throw new TypeError("canonprims: limits are required");
  return {
    maxBytes: limit(l, "maxBytes"),
    maxDepth: limit(l, "maxDepth"),
    maxObjectMembers: limit(l, "maxObjectMembers"),
    maxStringBytes: limit(l, "maxStringBytes"),
  };
}

const utf8 = new TextEncoder();

// The index of the first unpaired UTF-16 surrogate, or -1. TextEncoder would
// replace one with U+FFFD; that is a repair, so it is refused instead.
function unpairedSurrogate(s: string): number {
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c >= 0xd800 && c <= 0xdbff) {
      const d = i + 1 < s.length ? s.charCodeAt(i + 1) : 0;
      if (d >= 0xdc00 && d <= 0xdfff) {
        i++;
        continue;
      }
      return i;
    }
    if (c >= 0xdc00 && c <= 0xdfff) return i;
  }
  return -1;
}

/** The input's bytes. A view is read in place; nothing writes to it. */
// With `cap` (the call's maxBytes), an input longer than `cap` is refused as
// too_large before it is encoded: a string by its length in UTF-16 code units
// (its UTF-8 form is never shorter), a view by its byte length.
function bytes(data: Input, cap?: number): Uint8Array {
  if (typeof data === "string") {
    if (cap !== undefined && data.length > cap) throw new Refusal("too_large", cap);
    const at = unpairedSurrogate(data);
    if (at >= 0) throw new TypeError(`canonprims: string has an unpaired surrogate at index ${at}; it has no UTF-8 form`);
    return utf8.encode(data);
  }
  if (ArrayBuffer.isView(data)) {
    if (cap !== undefined && data.byteLength > cap) throw new Refusal("too_large", cap);
    return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  }
  throw new TypeError("canonprims: input must be an ArrayBufferView or a string");
}

// At most the first `n` bytes of the input, converting no more than that: an
// NDJSON reader never looks past maxBytes + 1 bytes (a line that ends beyond
// maxBytes is too_large whatever follows), so the tail of a longer input is
// neither scanned nor encoded. A string is cut after n UTF-16 code units
// (each is at least one UTF-8 byte), never between the two halves of a pair.
function prefix(data: Input, n: number): Uint8Array {
  if (typeof data === "string") {
    let end = Math.min(data.length, n);
    if (end < data.length) {
      const last = data.charCodeAt(end - 1);
      if (end > 0 && last >= 0xd800 && last <= 0xdbff) end++;
    }
    return bytes(data.slice(0, end)).subarray(0, n);
  }
  const b = bytes(data);
  return b.length <= n ? b : b.subarray(0, n);
}

/** The RFC 8785 canonical form of a strict I-JSON text. */
export function canonicalize(data: Input, limits: Limits): Uint8Array {
  const l = raw(limits);
  return canonicalizeBytes(bytes(data, l.maxBytes), l);
}

/** Return if the input is already canonical; throw {@link Refusal} if not. */
export function check(data: Input, limits: Limits): void {
  const l = raw(limits);
  checkBytes(bytes(data, l.maxBytes), l);
}

/** Hash the canonical form, written `<alg>:<lowercase hex>`. */
export function digest(data: Input, limits: Limits, alg = "sha256"): string {
  if (alg !== "sha256") throw new RangeError(`canonprims: unknown digest algorithm ${JSON.stringify(alg)}`);
  return "sha256:" + sha256Hex(canonicalize(data, limits));
}

/** The scheme, its specification, and the corpus this build was gated on. */
export function schemeInfo(): SchemeInfo {
  return Object.freeze({ scheme: "jcs/rfc8785", spec: "RFC 8785", corpus: "canonical-json/v0", corpusDigest: CORPUS_DIGEST });
}

/** The package version. */
export const VERSION: string = PACKAGE_VERSION;

/** Canonicalize the input and describe the result as a {@link Vector}. */
export function vector(data: Input, limits: Limits): Vector {
  return makeVector(canonicalize(data, limits));
}

/**
 * Wrap bytes that must already be canonical; otherwise the refusal from
 * {@link check} (`not_canonical` included). The vector keeps its own copy.
 */
export function vectorOfCanonical(data: Input, limits: Limits): Vector {
  const l = raw(limits);
  const b = bytes(data, l.maxBytes);
  checkBytes(b, l);
  return makeVector(b.slice());
}

function headOf(head: number | undefined): number | undefined {
  if (head === undefined) return undefined;
  if (typeof head !== "number" || !Number.isInteger(head)) {
    throw new TypeError(`canonprims: head must be an integer number, got ${String(head)}`);
  }
  if (head < 1) throw new RangeError(`canonprims: head must be at least 1, got ${head}`);
  return head;
}

/**
 * The canonical bytes of each line of a strict NDJSON prefix: all lines, or
 * exactly the first `head` (at least 1). Every selected line must end with
 * LF, not CR LF, and must not be blank; each is canonicalized under `limits`
 * one level shallower. The selected lines must fit in `maxBytes`; bytes after
 * them are never examined. Refusal offsets are into the input.
 */
export function ndjsonElements(data: Input, limits: Limits, head?: number): Uint8Array[] {
  const l = raw(limits);
  const h = headOf(head);
  return ndjsonElementsBytes(prefix(data, l.maxBytes + 1), h, l);
}

/** A strict NDJSON prefix (see {@link ndjsonElements}) as one canonical array. */
export function canonicalizeNdjson(data: Input, limits: Limits, head?: number): Uint8Array {
  return join(ndjsonElements(data, limits, head));
}

/**
 * Canonicalize the input, which must be an array, as a canonical set: its
 * elements sorted by their canonical bytes (unsigned, byte by byte) with no
 * two identical. A non-array is `not_an_array`; a repeated element is
 * `duplicate_set_element`.
 */
export function sortCanonicalSet(data: Input, limits: Limits): Uint8Array {
  const l = raw(limits);
  return sortCanonicalSetBytes(bytes(data, l.maxBytes), l);
}

/**
 * Return if the input is byte-identical to its canonical set; otherwise the
 * refusal from {@link sortCanonicalSet}, or `not_canonical` at the first
 * differing byte.
 */
export function checkCanonicalSet(data: Input, limits: Limits): void {
  const l = raw(limits);
  checkCanonicalSetBytes(bytes(data, l.maxBytes), l);
}

/**
 * A canonical set from elements that are each already canonical under
 * `limits` one level shallower (each is checked, in order; the first that is
 * not gives its refusal, `not_canonical` included). Together with the array's
 * brackets and commas they must fit in `maxBytes`, checked before each
 * element is examined.
 */
export function assembleCanonicalSet(elements: Iterable<Input>, limits: Limits): Uint8Array {
  const l = raw(limits);
  if (elements === null || typeof elements !== "object" || typeof (elements as Iterable<Input>)[Symbol.iterator] !== "function") {
    throw new TypeError("canonprims: elements must be an iterable of inputs");
  }
  // Lazily: each element is converted (bounded by maxBytes) only after the
  // previous one has been checked, so an earlier refusal wins and an
  // unbounded iterable is never drained.
  const it = elements as Iterable<Input>;
  function* converted(): Generator<Uint8Array> {
    for (const e of it) yield bytes(e, l.maxBytes);
  }
  return assembleCanonicalSetBytes(converted(), l);
}
