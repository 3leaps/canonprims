// SPDX-License-Identifier: MIT OR Apache-2.0
// The jcs/rfc8785 loader and serializer (docs/spec/jcs-rfc8785.md): one
// iterative left-to-right pass over the raw bytes with an explicit container
// stack, writing canonical bytes as it goes. Nesting never uses the call
// stack, so a caller may raise maxDepth freely. The structure follows the Go
// implementation (canon/parse.go and canon/number.go).

import { Refusal } from "./refusal.js";

/** Limits after validation: non-negative integers. */
export interface RawLimits {
  readonly maxBytes: number;
  readonly maxDepth: number;
  readonly maxObjectMembers: number;
  readonly maxStringBytes: number;
}

// A leading U+FEFF in a member name is data, so the decoder must not strip it.
const utf8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

/** A growable byte buffer. */
export class Bytes {
  buf: Uint8Array;
  len = 0;

  constructor(capacity: number) {
    this.buf = new Uint8Array(Math.max(capacity, 16));
  }

  reserve(extra: number): void {
    const need = this.len + extra;
    if (need <= this.buf.length) return;
    let cap = this.buf.length * 2;
    while (cap < need) cap *= 2;
    const next = new Uint8Array(cap);
    next.set(this.buf.subarray(0, this.len));
    this.buf = next;
  }

  push(b: number): void {
    if (this.len === this.buf.length) this.reserve(1);
    this.buf[this.len++] = b;
  }

  append(src: Uint8Array, start: number, end: number): void {
    const n = end - start;
    this.reserve(n);
    this.buf.set(src.subarray(start, end), this.len);
    this.len += n;
  }

  ascii(s: string): void {
    this.reserve(s.length);
    for (let i = 0; i < s.length; i++) this.buf[this.len++] = s.charCodeAt(i);
  }

  /** A copy of the bytes written. */
  take(): Uint8Array {
    return this.buf.slice(0, this.len);
  }
}

const HEX = "0123456789abcdef";

/**
 * Write one decoded code point of string data as ECMAScript JSON.stringify
 * does (RFC 8785 section 3.2.2.2): the short escapes, `\u00xx` for other
 * controls, and everything else as UTF-8.
 */
function writeCodePoint(out: Bytes, r: number): void {
  switch (r) {
    case 0x22:
      out.push(0x5c);
      out.push(0x22);
      return;
    case 0x5c:
      out.push(0x5c);
      out.push(0x5c);
      return;
    case 0x08:
      out.push(0x5c);
      out.push(0x62);
      return;
    case 0x09:
      out.push(0x5c);
      out.push(0x74);
      return;
    case 0x0a:
      out.push(0x5c);
      out.push(0x6e);
      return;
    case 0x0c:
      out.push(0x5c);
      out.push(0x66);
      return;
    case 0x0d:
      out.push(0x5c);
      out.push(0x72);
      return;
  }
  if (r < 0x20) {
    out.ascii("\\u00" + HEX[r >> 4]! + HEX[r & 0xf]!);
  } else if (r < 0x80) {
    out.push(r);
  } else if (r < 0x800) {
    out.push(0xc0 | (r >> 6));
    out.push(0x80 | (r & 0x3f));
  } else if (r < 0x10000) {
    out.push(0xe0 | (r >> 12));
    out.push(0x80 | ((r >> 6) & 0x3f));
    out.push(0x80 | (r & 0x3f));
  } else {
    out.push(0xf0 | (r >> 18));
    out.push(0x80 | ((r >> 12) & 0x3f));
    out.push(0x80 | ((r >> 6) & 0x3f));
    out.push(0x80 | (r & 0x3f));
  }
}

/** Serialize well-formed UTF-8 string data as a canonical JSON string. */
export function writeString(out: Bytes, data: Uint8Array): void {
  out.push(0x22);
  let i = 0;
  while (i < data.length) {
    const c = data[i]!;
    if (c >= 0x80) {
      // Multi-byte sequences are emitted unchanged.
      const n = c >= 0xf0 ? 4 : c >= 0xe0 ? 3 : 2;
      out.append(data, i, i + n);
      i += n;
      continue;
    }
    writeCodePoint(out, c);
    i++;
  }
  out.push(0x22);
}

/**
 * The offset of the first byte that does not start a well-formed UTF-8
 * sequence (Unicode Table 3-7), or -1 when the whole input is well formed.
 */
export function firstInvalidUtf8(b: Uint8Array): number {
  const n = b.length;
  let i = 0;
  while (i < n) {
    const c = b[i]!;
    if (c < 0x80) {
      i++;
      continue;
    }
    let need: number;
    let lo = 0x80;
    let hi = 0xbf;
    if (c >= 0xc2 && c <= 0xdf) need = 1;
    else if (c === 0xe0) (need = 2), (lo = 0xa0);
    else if ((c >= 0xe1 && c <= 0xec) || c === 0xee || c === 0xef) need = 2;
    else if (c === 0xed) (need = 2), (hi = 0x9f);
    else if (c === 0xf0) (need = 3), (lo = 0x90);
    else if (c >= 0xf1 && c <= 0xf3) need = 3;
    else if (c === 0xf4) (need = 3), (hi = 0x8f);
    else return i;
    if (i + need >= n) return i; // truncated sequence
    const c1 = b[i + 1]!;
    if (c1 < lo || c1 > hi) return i;
    for (let k = 2; k <= need; k++) {
      const ck = b[i + k]!;
      if (ck < 0x80 || ck > 0xbf) return i;
    }
    i += need + 1;
  }
  return -1;
}

/** U+FDD0..U+FDEF and every code point ending in FFFE or FFFF (RFC 7493 2.1). */
function isNoncharacter(r: number): boolean {
  return (r >= 0xfdd0 && r <= 0xfdef) || (r & 0xfffe) === 0xfffe;
}

/** The largest finite binary64 has 309 integer digits. */
const MAX_INT_DIGITS = 309;

/**
 * ECMAScript Number::toString of a finite binary64 (RFC 8785 3.2.2.3).
 * String() is that algorithm; -0 becomes "0".
 */
function formatNumber(f: number): string {
  return String(f);
}

interface Frame {
  obj: boolean;
  names: string[]; // decoded member names, input order
  starts: number[]; // output span of each `"name":value`, parallel to names
  ends: number[];
  sorted: boolean; // names so far are in strictly ascending order
  seen: Set<string> | null;
}

class Parser {
  private readonly in: Uint8Array;
  private pos = 0;
  private readonly lim: RawLimits;
  readonly out: Bytes;
  private readonly stack: Frame[] = [];
  private readonly scratch = new Bytes(64); // decoded member name

  constructor(input: Uint8Array, lim: RawLimits) {
    this.in = input;
    this.lim = lim;
    this.out = new Bytes(input.length + 16);
  }

  private skipWS(): void {
    const b = this.in;
    let p = this.pos;
    while (p < b.length) {
      const c = b[p]!;
      if (c !== 0x20 && c !== 0x09 && c !== 0x0a && c !== 0x0d) break;
      p++;
    }
    this.pos = p;
  }

  run(): void {
    const b = this.in;
    const out = this.out;
    this.skipWS();
    let needValue = true;
    for (;;) {
      if (needValue) {
        if (this.pos >= b.length) throw new Refusal("invalid_json", this.pos);
        const c = b[this.pos]!;
        if (c === 0x7b || c === 0x5b) {
          if (this.stack.length >= this.lim.maxDepth) throw new Refusal("too_deep", this.pos);
          this.pos++;
          this.skipWS();
          if (c === 0x7b) {
            if (this.pos < b.length && b[this.pos] === 0x7d) {
              this.pos++;
              out.push(0x7b);
              out.push(0x7d);
              needValue = false;
              continue;
            }
            out.push(0x7b);
            this.stack.push({ obj: true, names: [], starts: [], ends: [], sorted: true, seen: null });
            this.member();
          } else {
            if (this.pos < b.length && b[this.pos] === 0x5d) {
              this.pos++;
              out.push(0x5b);
              out.push(0x5d);
              needValue = false;
              continue;
            }
            this.stack.push({ obj: false, names: [], starts: [], ends: [], sorted: true, seen: null });
            out.push(0x5b);
          }
          continue;
        }
        if (c === 0x22) this.str(false);
        else if (c === 0x74) this.literal("true");
        else if (c === 0x66) this.literal("false");
        else if (c === 0x6e) this.literal("null");
        else if (c === 0x2d || (c >= 0x30 && c <= 0x39)) this.number();
        else throw new Refusal("invalid_json", this.pos);
        needValue = false;
        continue;
      }

      // A value has just been completed.
      if (this.stack.length === 0) {
        this.skipWS();
        if (this.pos !== b.length) throw new Refusal("invalid_json", this.pos);
        return;
      }
      const top = this.stack[this.stack.length - 1]!;
      if (top.obj) top.ends[top.ends.length - 1] = out.len;
      this.skipWS();
      if (this.pos >= b.length) throw new Refusal("invalid_json", this.pos);
      const c = b[this.pos]!;
      if (c === 0x2c) {
        this.pos++;
        this.skipWS();
        if (top.obj) this.member();
        else out.push(0x2c);
        needValue = true;
      } else if (c === 0x7d && top.obj) {
        this.pos++;
        this.closeObject(top);
      } else if (c === 0x5d && !top.obj) {
        this.pos++;
        out.push(0x5d);
        this.stack.pop();
      } else {
        throw new Refusal("invalid_json", this.pos);
      }
    }
  }

  /** One object member's name and colon, in the spec's order of steps. */
  private member(): void {
    const b = this.in;
    const out = this.out;
    const top = this.stack[this.stack.length - 1]!;
    if (this.pos >= b.length || b[this.pos] !== 0x22) throw new Refusal("invalid_json", this.pos);
    if (top.names.length >= this.lim.maxObjectMembers) throw new Refusal("too_large", this.pos);
    const at = this.pos;
    const n = top.names.length;
    if (n > 0) out.push(0x2c);
    const start = out.len;
    const name = this.str(true)!;
    if (top.seen === null) top.seen = new Set();
    if (top.seen.has(name)) throw new Refusal("duplicate_member", at);
    top.seen.add(name);
    this.skipWS();
    if (this.pos >= b.length || b[this.pos] !== 0x3a) throw new Refusal("invalid_json", this.pos);
    this.pos++;
    this.skipWS();
    // Plain < on strings compares UTF-16 code units (RFC 8785 3.2.3).
    if (n > 0 && top.sorted && !(top.names[n - 1]! < name)) top.sorted = false;
    out.push(0x3a);
    top.names.push(name);
    top.starts.push(start);
    top.ends.push(out.len);
  }

  /** Close the innermost object, re-sorting its members when out of order. */
  private closeObject(top: Frame): void {
    const out = this.out;
    if (!top.sorted) {
      const base = top.starts[0]!;
      const copy = out.buf.slice(base, out.len);
      const names = top.names;
      const idx = names.map((_, i) => i);
      idx.sort((x, y) => (names[x]! < names[y]! ? -1 : 1));
      out.len = base;
      for (let i = 0; i < idx.length; i++) {
        if (i > 0) out.push(0x2c);
        const k = idx[i]!;
        out.append(copy, top.starts[k]! - base, top.ends[k]! - base);
      }
    }
    out.push(0x7d);
    this.stack.pop();
  }

  private literal(word: string): void {
    const b = this.in;
    if (b.length - this.pos < word.length) throw new Refusal("invalid_json", this.pos);
    for (let i = 0; i < word.length; i++) {
      if (b[this.pos + i] !== word.charCodeAt(i)) throw new Refusal("invalid_json", this.pos);
    }
    this.pos += word.length;
    this.out.ascii(word);
  }

  private hex4(): number {
    const b = this.in;
    if (b.length - this.pos < 4) return -1;
    let v = 0;
    for (let i = 0; i < 4; i++) {
      const c = b[this.pos + i]!;
      let h: number;
      if (c >= 0x30 && c <= 0x39) h = c - 0x30;
      else if (c >= 0x61 && c <= 0x66) h = c - 0x61 + 10;
      else if (c >= 0x41 && c <= 0x46) h = c - 0x41 + 10;
      else return -1;
      v = (v << 4) | h;
    }
    this.pos += 4;
    return v;
  }

  /**
   * The string whose opening quote is at pos, written to the output in
   * canonical form. For a member name, its decoded value is returned.
   */
  private str(isName: boolean): string | undefined {
    const b = this.in;
    const n = b.length;
    const out = this.out;
    const max = this.lim.maxStringBytes;
    const name = this.scratch;
    name.len = 0;
    let ascii = true;
    let dlen = 0; // decoded UTF-8 bytes so far
    this.pos++; // opening quote
    out.push(0x22);
    for (;;) {
      if (this.pos >= n) throw new Refusal("invalid_json", this.pos);
      const c = b[this.pos]!;
      if (c === 0x22) {
        this.pos++;
        out.push(0x22);
        if (!isName) return undefined;
        return decodeName(name, ascii);
      }
      if (c < 0x20) throw new Refusal("invalid_json", this.pos);
      if (c < 0x80 && c !== 0x5c) {
        // A run of plain ASCII, copied at once; the length limit is checked
        // as if byte by byte.
        let end = this.pos + 1;
        while (end < n) {
          const d = b[end]!;
          if (d < 0x20 || d >= 0x80 || d === 0x22 || d === 0x5c) break;
          end++;
        }
        const run = end - this.pos;
        if (dlen + run > max) throw new Refusal("too_large", this.pos + (max - dlen));
        out.append(b, this.pos, end);
        if (isName) name.append(b, this.pos, end);
        dlen += run;
        this.pos = end;
        continue;
      }
      if (c !== 0x5c) {
        // The input is well-formed UTF-8: one whole code point.
        let r: number;
        let k: number;
        if (c >= 0xf0) {
          k = 4;
          r = ((c & 0x07) << 18) | ((b[this.pos + 1]! & 0x3f) << 12) | ((b[this.pos + 2]! & 0x3f) << 6) | (b[this.pos + 3]! & 0x3f);
        } else if (c >= 0xe0) {
          k = 3;
          r = ((c & 0x0f) << 12) | ((b[this.pos + 1]! & 0x3f) << 6) | (b[this.pos + 2]! & 0x3f);
        } else {
          k = 2;
          r = ((c & 0x1f) << 6) | (b[this.pos + 1]! & 0x3f);
        }
        if (isNoncharacter(r)) throw new Refusal("noncharacter", this.pos);
        out.append(b, this.pos, this.pos + k);
        if (isName) {
          name.append(b, this.pos, this.pos + k);
          ascii = false;
        }
        dlen += k;
        this.pos += k;
        if (dlen > max) throw new Refusal("too_large", this.pos - k);
        continue;
      }
      // An escape.
      const at = this.pos;
      this.pos++;
      if (this.pos >= n) throw new Refusal("invalid_json", this.pos);
      const e = b[this.pos]!;
      this.pos++;
      let r: number;
      switch (e) {
        case 0x22:
        case 0x5c:
        case 0x2f:
          r = e;
          break;
        case 0x62:
          r = 0x08;
          break;
        case 0x66:
          r = 0x0c;
          break;
        case 0x6e:
          r = 0x0a;
          break;
        case 0x72:
          r = 0x0d;
          break;
        case 0x74:
          r = 0x09;
          break;
        case 0x75: {
          const u = this.hex4();
          if (u < 0) throw new Refusal("invalid_json", at);
          if (u >= 0xdc00 && u <= 0xdfff) throw new Refusal("lone_surrogate", at);
          if (u >= 0xd800 && u <= 0xdbff) {
            if (n - this.pos < 2 || b[this.pos] !== 0x5c || b[this.pos + 1] !== 0x75) {
              throw new Refusal("lone_surrogate", at);
            }
            this.pos += 2;
            const lo = this.hex4();
            if (lo < 0) throw new Refusal("invalid_json", this.pos - 2);
            if (lo < 0xdc00 || lo > 0xdfff) throw new Refusal("lone_surrogate", at);
            r = 0x10000 + ((u - 0xd800) << 10) + (lo - 0xdc00);
          } else {
            r = u;
          }
          break;
        }
        default:
          throw new Refusal("invalid_json", at);
      }
      if (isNoncharacter(r)) throw new Refusal("noncharacter", at);
      writeCodePoint(out, r);
      const k = r < 0x80 ? 1 : r < 0x800 ? 2 : r < 0x10000 ? 3 : 4;
      if (isName) {
        if (k === 1) name.push(r);
        else {
          ascii = false;
          writeCodePoint(name, r); // r >= 0x80: plain UTF-8, never escaped
        }
      }
      dlen += k;
      if (dlen > max) throw new Refusal("too_large", at);
    }
  }

  /** Scan the longest number prefix, classify it, and write its canonical form. */
  private number(): void {
    const b = this.in;
    const n = b.length;
    const start = this.pos;
    let i = start;
    if (b[i] === 0x2d) i++;
    if (i >= n || b[i]! < 0x30 || b[i]! > 0x39) throw new Refusal("invalid_json", i);
    if (b[i] === 0x30) {
      i++;
      if (i < n && b[i]! >= 0x30 && b[i]! <= 0x39) throw new Refusal("invalid_json", i); // leading zero
    } else {
      while (i < n && b[i]! >= 0x30 && b[i]! <= 0x39) i++;
    }
    const intEnd = i;
    let isInt = true;
    if (i < n && b[i] === 0x2e) {
      isInt = false;
      i++;
      const d = i;
      while (i < n && b[i]! >= 0x30 && b[i]! <= 0x39) i++;
      if (i === d) throw new Refusal("invalid_json", i);
    }
    if (i < n && (b[i] === 0x65 || b[i] === 0x45)) {
      isInt = false;
      i++;
      if (i < n && (b[i] === 0x2b || b[i] === 0x2d)) i++;
      const d = i;
      while (i < n && b[i]! >= 0x30 && b[i]! <= 0x39) i++;
      if (i === d) throw new Refusal("invalid_json", i);
    }
    this.pos = i;

    if (isInt) {
      const digits = intEnd - start - (b[start] === 0x2d ? 1 : 0);
      // Checked before any conversion: no BigInt or float work on a huge token.
      if (digits > MAX_INT_DIGITS) throw new Refusal("integer_outside_binary64", start);
      const tok = asciiString(b, start, i);
      const f = Number(tok);
      if (!Number.isFinite(f)) throw new Refusal("integer_outside_binary64", start);
      const s = formatNumber(f);
      // Every integer below 10^15 < 2^53 is a binary64 value; above that,
      // compare exactly.
      if (s !== tok && digits > 15 && BigInt(f) !== BigInt(tok)) {
        throw new Refusal("integer_outside_binary64", start);
      }
      this.out.ascii(s);
      return;
    }
    // Number() is a correctly rounded conversion (ties to even). Underflow
    // gives 0 or a subnormal and is admitted; only infinity is refused.
    const f = Number(asciiString(b, start, i));
    if (!Number.isFinite(f)) throw new Refusal("non_finite_number", start);
    this.out.ascii(formatNumber(f));
  }
}

function asciiString(b: Uint8Array, start: number, end: number): string {
  // Short tokens: a direct loop. Long ones (a number token can be megabytes)
  // are decoded in one call into a flat string; the bytes are validated
  // ASCII, so UTF-8 decoding is exact.
  if (end - start > 64) return utf8.decode(b.subarray(start, end));
  let s = "";
  for (let i = start; i < end; i++) s += String.fromCharCode(b[i]!);
  return s;
}

function decodeName(name: Bytes, ascii: boolean): string {
  if (ascii && name.len <= 64) return asciiString(name.buf, 0, name.len);
  return utf8.decode(name.buf.subarray(0, name.len));
}

/**
 * The canonical bytes of `input` under validated limits, or a thrown
 * {@link Refusal}. Order of detection: size, encoding, then one parse in
 * which the first defect reached wins.
 */
export function canonicalizeBytes(input: Uint8Array, lim: RawLimits): Uint8Array {
  if (input.length > lim.maxBytes) throw new Refusal("too_large", lim.maxBytes);
  const bad = firstInvalidUtf8(input);
  if (bad >= 0) throw new Refusal("invalid_utf8", bad);
  const p = new Parser(input, lim);
  p.run();
  return p.out.take();
}

/** The index of the first differing byte, or -1 when equal. */
export function firstDifference(a: Uint8Array, b: Uint8Array): number {
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) if (a[i] !== b[i]) return i;
  return a.length === b.length ? -1 : n;
}

/** check: canonical bytes equal the input, or not_canonical at the first difference. */
export function checkBytes(input: Uint8Array, lim: RawLimits): void {
  const out = canonicalizeBytes(input, lim);
  const at = firstDifference(out, input);
  if (at >= 0) throw new Refusal("not_canonical", at);
}
