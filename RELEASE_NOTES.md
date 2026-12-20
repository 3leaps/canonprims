# Release Notes

The latest three releases, newest first. The complete history is in
[CHANGELOG.md](CHANGELOG.md); the notes for each cut are in
[docs/releases/](docs/releases/).

---

## v0.2.1 - 2026-12-19

Documentation, cross-language test coverage, and host-tool pin updates for the
YAML+JSON canonical digest pair. The canonicalization behavior, public APIs,
refusal codes, and conformance corpus are unchanged from 0.2.0.

- `README.md` points YAML users to `yamlprims` and `canondocs` while keeping
  `canonprims` a leaf with no YAML dependency.
- New guide `docs/guides/yaml-config-digest.md` with verified `canondocs` CLI
  and Go (`yamlprims` + `canonprims`) recipes, refusal reference, and digest
  stability guidance.
- Workflow-checker host CLI pin (`config/yamlprims-cli.txt`) bumped to
  `yamlprims v0.4.0`.
- Cross-language differential checks now also compare the
  vector-from-canonical-bytes constructor across Rust, Go, Python and
  TypeScript; release staging prints the pushed tag identity and candidate
  workflow runs.

Details: [docs/releases/v0.2.1.md](docs/releases/v0.2.1.md).

---

## v0.2.0 - 2026-12-02

canonprims now has four independent implementations of `jcs/rfc8785`: Rust,
Go, pure Python and native TypeScript. The Python package is one universal
wheel with no dependencies, and the TypeScript package has no WebAssembly
and no dependencies. Public names, signatures and refusal codes are
unchanged, and the conformance corpus is unchanged.

- Python `canonprims` (PyPI): pure Python, standard library only, one
  `py3-none-any` wheel for CPython 3.10 and later instead of five compiled
  `cp310-abi3` wheels.
- TypeScript `@3leaps/canonprims` (npm): native TypeScript with nothing
  compiled at import. CI runs it on Node.js, Deno and Bun, under a strict
  Content-Security-Policy in headless Chrome, and in workerd.
- Python and TypeScript now expose the composition helpers (vector, NDJSON
  prefix, canonical sets), with the set-only codes in `SET_CODES`.
- `make crosscheck` holds Rust, Go and Python byte for byte equal;
  `make ts-check` holds TypeScript equal to Rust.

Details: [docs/releases/v0.2.0.md](docs/releases/v0.2.0.md).

---

## v0.1.5 - 2026-11-09

The command-line binary is now `canonprims` (it was `canon`), with three new
`jcs` modes for golden vectors, NDJSON prefixes and canonical sets, and the
library helpers behind them in Rust and Go. The Go package path, crate names,
bindings and conformance corpus are unchanged.

- `canonprims jcs --vector`, `--ndjson-array [--head N]` and `--sort-set`.
  `--ndjson-array` and `--sort-set` combine with each other and with one of
  `--vector` or `--digest`; `--sort-set` also combines with `--check`.
- `canonprims-json` and Go package `canon`: vector, strict NDJSON-prefix and
  canonical-set helpers, with refusal codes `not_an_array` and
  `duplicate_set_element`, held byte for byte equal by `make crosscheck`.
- Release archives are `canonprims-X.Y.Z-<platform>`; staging and verifying a
  published 0.1.0 to 0.1.4 release still expects its `canon-*` names.

Details: [docs/releases/v0.1.5.md](docs/releases/v0.1.5.md).
