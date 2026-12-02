# @3leaps/canonprims

RFC 8785 JSON canonicalization over a strict I-JSON loader, implemented in
plain TypeScript. It has no dependencies, no WebAssembly and no Node-only
imports, and it uses only `TextEncoder` and `TextDecoder` from its runtime. It
passes the same `canonical-json/v0` conformance corpus as the Rust, Go and
Python implementations, and agrees with Rust byte for byte on generated
input.

It runs in Node.js (20 and later), Deno, Bun, browsers (including pages with
a strict Content Security Policy, since nothing is compiled or evaluated at
load time) and edge isolates.

Where it is tested, on every change, against the same conformance corpus as
the Rust, Go and Python implementations:

- Node.js 20 and 22, Deno and Bun: every corpus case agrees with Node.js.
- Headless Chrome, on a page served with
  `Content-Security-Policy: default-src 'none'; script-src 'self'` (no
  `'unsafe-eval'`, no `'wasm-unsafe-eval'`): the package loads and every
  corpus case agrees with Node.js.
- workerd (a pinned release, with Node.js compatibility turned off): the
  package loads and every corpus case agrees with Node.js.

Each restricted environment also proves on every run that it enforces its
policy, in a page or worker that never loads the package, so the package
cannot affect that evidence: compiling WebAssembly and evaluating a string
are refused there, a Node.js module is unavailable in workerd, and
WebAssembly does compile on a second page that allows `'wasm-unsafe-eval'`.
On the package's own pages the package must cause no policy violation at
all. The browser's violation evidence is the CSP reports Chrome itself sends
to the test server (the policy adds `report-uri`, which relaxes nothing),
which page script can neither suppress nor forge. Results from workerd are results from that workerd release, not a
statement about any hosted service.

```ts
import { canonicalize, check, digest, limits, schemeInfo } from "@3leaps/canonprims";

const l = limits(); // explicit on every call; documented defaults
canonicalize('{"b":1,"a":2}', l); // Uint8Array of {"a":2,"b":1}
digest('{"b":1,"a":2}', l);       // "sha256:..."
check('{"a":2,"b":1}', l);        // returns, or throws Refusal
schemeInfo();
```

Input is a `Uint8Array` or any `ArrayBufferView` (read as its bytes, never
written); a string is encoded as UTF-8, and a string with an unpaired
surrogate (no UTF-8 form) is a `TypeError`. An input with no canonical form
throws `Refusal` with a normative `code` and an informative byte `offset`.
Nothing is repaired. Limits follow the spec: a negative limit behaves as 0,
and a limit above `Number.MAX_SAFE_INTEGER` behaves as that maximum.

The parser is iterative, so raising `maxDepth` never exhausts the call
stack. `digest` is synchronous: the package carries its own SHA-256
(FIPS 180-4), since WebCrypto's is asynchronous.

The composition helpers match the Rust and Go ones: `vector` and
`vectorOfCanonical` (golden test vectors; `.json()` gives the canonical
vector object), `canonicalizeNdjson` and `ndjsonElements` (a strict NDJSON
prefix, optionally the first `head` lines), and `sortCanonicalSet`,
`checkCanonicalSet` and `assembleCanonicalSet` (canonical sets, refused with
`not_an_array` or `duplicate_set_element`).

See the repository README and `docs/spec/jcs-rfc8785.md` for the scheme.
