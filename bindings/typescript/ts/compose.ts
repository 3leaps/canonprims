// SPDX-License-Identifier: MIT OR Apache-2.0
// Composition helpers built on canonicalize (docs/spec/jcs-rfc8785.md,
// "Composition helpers"): golden vectors, strict NDJSON prefixes framed as
// one canonical array, and canonical sets. They agree byte for byte, and
// code for code, with the Rust crate canonprims-json and the Go package canon.

import { Bytes, type RawLimits, canonicalizeBytes, checkBytes, firstDifference, writeString } from "./parse.js";
import { Refusal } from "./refusal.js";
import { sha256Hex } from "./sha256.js";

const SCHEME = "jcs/rfc8785";

/**
 * A golden test vector: canonical bytes under `jcs/rfc8785`, their length and
 * their `sha256:` digest. Only {@link vector} and {@link vectorOfCanonical}
 * make one, so the bytes are always canonical.
 */
export class Vector {
  readonly #canonical: Uint8Array;
  /** The length of the canonical bytes. */
  readonly byteLength: number;
  /** `sha256:<lowercase hex>` of the canonical bytes. */
  readonly digest: string;
  /** The scheme the bytes are canonical under. */
  readonly scheme: "jcs/rfc8785" = SCHEME;

  /** @internal Use {@link vector} or {@link vectorOfCanonical}. */
  constructor(canonical: Uint8Array, token: symbol) {
    if (token !== MAKE) throw new TypeError("canonprims: use vector() or vectorOfCanonical()");
    this.#canonical = canonical;
    this.byteLength = canonical.length;
    this.digest = "sha256:" + sha256Hex(canonical);
    Object.freeze(this);
  }

  /** A copy of the canonical bytes. */
  get canonical(): Uint8Array {
    return this.#canonical.slice();
  }

  /**
   * The vector as one canonical JSON object, without a trailing newline:
   * `{"byte_length":N,"canonical":"...","digest":"sha256:...","scheme":"jcs/rfc8785"}`.
   */
  json(): Uint8Array {
    const out = new Bytes(this.#canonical.length + 160);
    out.ascii(`{"byte_length":${this.byteLength},"canonical":`);
    writeString(out, this.#canonical);
    out.ascii(`,"digest":"${this.digest}","scheme":"${SCHEME}"}`);
    return out.take();
  }
}

const MAKE = Symbol("canonprims.Vector");

export function makeVector(canonical: Uint8Array): Vector {
  return new Vector(canonical, MAKE);
}

/** The limits for one element of an assembled array: one level shallower. */
function elementLimits(l: RawLimits): RawLimits {
  if (l.maxDepth === 0) throw new Refusal("too_deep", 0);
  return { ...l, maxDepth: l.maxDepth - 1 };
}

/** The canonical bytes of each selected line of a strict NDJSON prefix. */
export function ndjsonElementsBytes(input: Uint8Array, head: number | undefined, l: RawLimits): Uint8Array[] {
  const elem = elementLimits(l);
  const out: Uint8Array[] = [];
  let pos = 0;
  while ((head === undefined || out.length < head) && pos < input.length) {
    // Look for the LF only where it may lie: a line ending past maxBytes is
    // refused without scanning the rest of the input.
    const window = Math.min(input.length, l.maxBytes);
    let nl = -1;
    for (let i = pos; i < window; i++) {
      if (input[i] === 0x0a) {
        nl = i;
        break;
      }
    }
    if (nl < 0) {
      if (input.length > l.maxBytes) throw new Refusal("too_large", l.maxBytes);
      throw new Refusal("invalid_json", input.length); // the final line has no LF
    }
    if (nl > pos && input[nl - 1] === 0x0d) throw new Refusal("invalid_json", nl - 1);
    let blank = true;
    for (let i = pos; i < nl; i++) {
      const c = input[i]!;
      if (c !== 0x20 && c !== 0x09 && c !== 0x0d) {
        blank = false;
        break;
      }
    }
    if (blank) throw new Refusal("invalid_json", pos);
    try {
      out.push(canonicalizeBytes(input.subarray(pos, nl), elem));
    } catch (e) {
      if (e instanceof Refusal) throw new Refusal(e.code, pos + e.offset);
      throw e;
    }
    pos = nl + 1;
  }
  if (out.length === 0 || (head !== undefined && out.length < head)) throw new Refusal("invalid_json", pos);
  return out;
}

/** `[` element `,` element ... `]`. */
export function join(elements: readonly Uint8Array[]): Uint8Array {
  let n = 2;
  for (const e of elements) n += e.length + 1;
  const out = new Bytes(n);
  out.push(0x5b);
  elements.forEach((e, i) => {
    if (i > 0) out.push(0x2c);
    out.append(e, 0, e.length);
  });
  out.push(0x5d);
  return out.take();
}

/** Unsigned byte order. */
function compareBytes(a: Uint8Array, b: Uint8Array): number {
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    const d = a[i]! - b[i]!;
    if (d !== 0) return d;
  }
  return a.length - b.length;
}

function sortSet(elements: Uint8Array[]): Uint8Array {
  elements.sort(compareBytes);
  // The offset is where the repeat would start in the sorted output.
  let at = 1;
  for (let i = 1; i < elements.length; i++) {
    at += elements[i - 1]!.length + 1;
    if (compareBytes(elements[i - 1]!, elements[i]!) === 0) throw new Refusal("duplicate_set_element", at);
  }
  return join(elements);
}

/**
 * The top-level elements of canonical JSON bytes, or null when the value is
 * not an array. Canonical bytes have no whitespace outside strings, and
 * inside a string every `"` and `\` is escaped.
 */
function splitArray(c: Uint8Array): Uint8Array[] | null {
  if (c.length < 2 || c[0] !== 0x5b || c[c.length - 1] !== 0x5d) return null;
  const inner = c.subarray(1, c.length - 1);
  const out: Uint8Array[] = [];
  if (inner.length === 0) return out;
  let depth = 0;
  let inString = false;
  let escaped = false;
  let start = 0;
  for (let i = 0; i < inner.length; i++) {
    const b = inner[i]!;
    if (inString) {
      if (escaped) escaped = false;
      else if (b === 0x5c) escaped = true;
      else if (b === 0x22) inString = false;
      continue;
    }
    if (b === 0x22) inString = true;
    else if (b === 0x5b || b === 0x7b) depth++;
    else if (b === 0x5d || b === 0x7d) depth--;
    else if (b === 0x2c && depth === 0) {
      out.push(inner.subarray(start, i));
      start = i + 1;
    }
  }
  out.push(inner.subarray(start));
  return out;
}

export function sortCanonicalSetBytes(input: Uint8Array, l: RawLimits): Uint8Array {
  const c = canonicalizeBytes(input, l);
  const elements = splitArray(c);
  if (elements === null) throw new Refusal("not_an_array", 0);
  return sortSet(elements);
}

export function checkCanonicalSetBytes(input: Uint8Array, l: RawLimits): void {
  const sorted = sortCanonicalSetBytes(input, l);
  const at = firstDifference(sorted, input);
  if (at >= 0) throw new Refusal("not_canonical", at);
}

export function assembleCanonicalSetBytes(elements: Iterable<Uint8Array>, l: RawLimits): Uint8Array {
  const elem = elementLimits(l);
  const maxBytes = l.maxBytes;
  let size = 2;
  const parts: Uint8Array[] = [];
  for (const e of elements) {
    const comma = parts.length > 0 ? 1 : 0;
    if (size > maxBytes || e.length > maxBytes - size - comma) throw new Refusal("too_large", maxBytes);
    size += comma + e.length;
    // Own a copy before checking it, so the bytes checked are the bytes
    // kept even if the caller reuses or changes the yielded buffer.
    const own = e.slice();
    checkBytes(own, elem);
    parts.push(own);
  }
  if (size > maxBytes) throw new Refusal("too_large", maxBytes);
  return sortSet(parts);
}
