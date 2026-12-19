# Changelog

All notable changes to this project are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.1] - 2026-12-19

- Documentation: `README.md` names [yamlprims](https://github.com/3leaps/yamlprims)
  and [canondocs](https://github.com/3leaps/canondocs) as the route for YAML
  input while keeping `canonprims` a leaf with no YAML dependency
- Documentation: add `docs/guides/yaml-config-digest.md`, covering the
  `canondocs` CLI and Go (`yamlprims` + `canonprims`) recipes for digesting a
  YAML config file, the fail-closed refusal set, and digest stability
- Release tooling: bump the pinned `yamlprims` host CLI in
  `config/yamlprims-cli.txt` from `v0.3.1` to `v0.4.0` (verified archive and
  extracted binary SHA-256s for all five platforms)
- Cross-language tests: compare the vector-from-canonical-bytes constructor
  (`vector_of_canonical` / `VectorOfCanonical` / `vectorOfCanonical`) byte for
  byte across Rust, Go, Python and TypeScript in `make crosscheck`,
  `make python-check` and `make ts-check` (#32)
- Release tooling and CI: print the pushed tag identity and list candidate
  workflow runs during release staging (#30), print the `make` version without
  a pipe in the `make-check` composite action (#31), and record the `v0.2.0`
  arm64 runner images while correcting `v0.1.5` (#29)

## [0.2.0] - 2026-12-02

- `make ts-runtime-gate` (and a CI job) runs the TypeScript package in
  headless Chrome under `default-src 'none'; script-src 'self'` and in a
  pinned workerd release with Node.js compatibility off; every corpus case
  must agree with Node.js, with no policy violation from the package: the
  CSP violation reports Chrome sends to the test server for each package
  page must be exactly one, the `eval` canary the page runs after the corpus.
  Each environment's controls, run in pages and a worker that never load the
  package, must show it refuses WebAssembly compilation, string evaluation
  and (in workerd) `node:fs`, while WebAssembly compiles on a page that
  allows `'wasm-unsafe-eval'`
- The Python package is a pure-Python implementation of `jcs/rfc8785`
  (standard library only): one `py3-none-any` wheel built with `flit_core`
  replaces the five compiled `cp310-abi3` wheels, so it installs on any
  CPython 3.10 or later with no compiler. The parser is iterative (no
  recursion; deep nesting is bounded only by `max_depth`), and every public
  name and signature is unchanged
- The TypeScript package is a native TypeScript implementation with no
  dependencies and no WebAssembly: nothing is compiled at import, and it runs
  wherever ES modules do (Node.js, Deno, Bun, browsers, strict-CSP pages and
  edge runtimes). SHA-256 is computed synchronously in the package. Every
  public export keeps its signature; a limit above `Number.MAX_SAFE_INTEGER`
  now behaves as that maximum (it was 2^32 - 1, the WebAssembly address
  range)
- Release artifacts: from 0.2.0 a release ships one universal
  `canonprims-X.Y.Z-py3-none-any.whl` instead of five `cp310-abi3` wheels. The
  tag workflow builds it once (hash-pinned `flit_core`, `SOURCE_DATE_EPOCH`
  from the tagged commit), checks and tests it with `scripts/python-check.sh`,
  and keeps that exact wheel; the npm package builds without a WebAssembly
  target. Signing, staging, OIDC publication and registry verification expect
  the universal wheel from 0.2.0 and still verify the five abi3 wheels of a
  published 0.1.x release. `scripts/build-wheel.sh`, the manylinux2014 images
  and the rustup-init pins are removed
- The release workflow policy check (`scripts/release-workflow-permissions.py`)
  compares every step of every job in the reviewed workflows with its reviewed
  profile, so any changed or added step text is refused, however its shell
  spells a command. Steps that name a container runtime literally are refused
  with that reason; the only container remains the SBOM job's pinned image
- Python and TypeScript expose the composition helpers: `vector`,
  `vector_of_canonical` / `vectorOfCanonical`, `canonicalize_ndjson` /
  `canonicalizeNdjson`, `sort_canonical_set` / `sortCanonicalSet`,
  `check_canonical_set` / `checkCanonicalSet` and `assemble_canonical_set` /
  `assembleCanonicalSet`, with the two set-only refusal codes in a new
  `SET_CODES`; `CODES` is unchanged
- `make crosscheck` compares Rust, Go and Python byte for byte (corpus,
  generated inputs, and the vector, canonical-set and NDJSON helpers;
  the vector-from-canonical-bytes constructor is tested in each language
  but not compared);
  `make ts-check` compares TypeScript with the same
  Rust outputs. `make deps-check` refuses any runtime dependency of the Python
  or TypeScript package
- Release tooling: the workflow checkers (`scripts/release-workflow-pin.py`,
  `scripts/release-workflow-permissions.py`) read YAML through the `yamlprims`
  CLI (`yamlprims dump --plain`, YAML 1.2 Core Schema) instead of PyYAML,
  which is no longer used. The binary is trusted by its SHA-256, committed
  per platform in `config/yamlprims-cli.txt`: the file named by
  `CANONPRIMS_YAMLPRIMS_BIN` (an absolute path, now required by `make check`,
  the release tooling tests and the release ceremony; no `PATH` lookup) is
  copied into a private directory and only that copy runs, and only if its
  digest is committed for the host platform. It must then identify as
  yamlprims at or above the committed minimum and pass a fixed contract
  probe. Each read has a deadline on the whole run and a cap on input and
  output, and a refusal, malformed output or a duplicate key fails closed.
  CI downloads the pinned v0.3.1 CLI archive for each runner and checks the
  archive's and the extracted binary's SHA-256
  (`scripts/ci-install-yamlprims.sh`, `scripts/ci-extract-yamlprims.py`),
  replacing `scripts/ci-install-pyyaml.sh` and
  `config/ci-python-requirements.txt`. `make doctor` reports the version of
  the authenticated binary. The CLI is a CI and release-validation host tool
  only; no crate, binding, Go module or shipped binary depends on it
- The structural workflow mutation controls run on the parsed workflow
  (`check_data`); every mutation must change the workflow and be refused by
  the policy. A failure of the YAML reader (refusal, exit status, timeout,
  size, malformed output) is a separate error type and fails the control
  instead of counting as a rejection
- A workflow pin failure while verifying a tag now reports only its own cause;
  it is no longer also reported as a tag signature failure
- The YAML reader gives the first run of each private copy of the CLI (its
  version probe) its own 120-second deadline, so a slow first start is not a
  reader timeout; every later run keeps the 30-second deadline
- Record the `v0.1.5` arm64 runner group and runner image versions in
  `docs/releases/v0.1.5.md`
- Dependencies and CI tools: Cargo lockfile patch updates (including
  `ryu-js` 1.0.4 and `clap` 4.6.9); the release SBOM image
  (`ghcr.io/fulmenhq/sbom-tools`) moves to the v0.5.16 index digest; goneat
  v0.6.9, Go 1.26.11 and Node 22.23.5 in CI; `dtolnay/rust-toolchain` at a
  newer reviewed commit and `actions/download-artifact` v8.0.2, each pinned by
  digest
- The workflow checkers compile and run `scripts/yaml_json.py` from its
  source bytes instead of loading it through the import system, which would
  execute a cached `.pyc` in an untracked `scripts/__pycache__` whose
  recorded source size and mtime match. A forged-cache control covers all
  four checker modes
- `.fulmen/repo.yaml` declares its target registries (crates.io, the Go
  proxy, npm, PyPI)
- `make deps-check` refuses any crate whose name contains `fulmen` (any case
  or script), not only `rsfulmen`, and recognises a prim by a `prims` name
  segment in any script. It now also checks the Python and TypeScript
  binding workspaces, every locked package, the all-features dependency
  graph, and every dependency each package in that graph declares, whether
  or not a feature selects it. Local path packages other than the
  repository's own are refused, and the repository's own package names are
  accepted only from their own directories, never from a registry, git or
  another path. `docs/decisions/PDR-0002-dependency-and-build-policy.md`
  records the check's scope
- CI tool downloads (`scripts/ci-install-tools.sh`,
  `scripts/ci-install-yamlprims.sh`) pass `--retry-all-errors`, so curl
  retries every error, not only the timeouts and HTTP statuses it treats as
  transient; every download is still checked against its pinned SHA-256
  before it is unpacked or run
- `.fulmen/repo.yaml` and the README describe the four implementations

## [0.1.5] - 2026-11-09

- The command-line binary is renamed from `canon` to `canonprims`; release
  archives are `canonprims-X.Y.Z-<platform>`. The Go package path
  `github.com/3leaps/canonprims/canon`, the crate names and the Python and npm
  package names are unchanged. Release staging still expects `canon-*` archive
  names for published releases 0.1.0 through 0.1.4
- `canonprims jcs --vector`: one canonical JSON object holding the canonical
  bytes as a string, their byte length, their `sha256:` digest and the scheme
- `canonprims jcs --ndjson-array [--head N]`: canonicalize a strict
  LF-terminated NDJSON prefix (no CR LF, no blank line, no unterminated line)
  as one canonical array; only the selected lines are parsed and bounded,
  and the command does not wait for input after them
- `canonprims jcs --sort-set`: canonicalize an array as a canonical set,
  sorted by element canonical bytes with duplicates refused; with `--check`,
  require the input to be that set already
- Library helpers behind those modes in `canonprims-json` (`vector`,
  `Vector`, `ndjson_elements`, `canonicalize_ndjson`, `sort_canonical_set`,
  `check_canonical_set`, `assemble_canonical_set`) and in Go package `canon`
  (`VectorOf`, `VectorOfCanonical`, `Vector`, `NDJSONElements`,
  `CanonicalizeNDJSON`, `SortCanonicalSet`, `CheckCanonicalSet`,
  `AssembleCanonicalSet`), with refusal codes `not_an_array` and
  `duplicate_set_element`; Rust and Go agree byte for byte on each in
  `make crosscheck`
- Numeric command-line options (`--max-*`, `--head`) accept only ASCII decimal
  digits; a sign, space or `_` is a usage error
- Record the `v0.1.4` arm64 runner group and runner image versions in
  `docs/releases/v0.1.4.md`

## [0.1.4] - 2026-10-31

- `scripts/release-github-preflight.sh` supports read-only `GITHUB_TOKEN`
  execution under `GITHUB_ACTIONS=true` (where GitHub omits `bypass_actors` on
  `/rulesets/<id>` and restricts `/immutable-releases` to `Administration`
  tokens, falling back to `.immutable == true` on the published release for the
  tag), while preserving the strict `bypass_actors` and `/immutable-releases`
  requirements during maintainer preflight
- Record the `v0.1.3` arm64 runner group and runner image versions in
  `docs/releases/v0.1.3.md`

## [0.1.3] - 2026-10-31

- OIDC Trusted Publishing workflow (`.github/workflows/registry-publish.yml`)
  for PyPI (`canonprims`) and npm (`@3leaps/canonprims`), gated by
  tag-restricted `publish-pypi` and `publish-npm` environments, with
  `scripts/ci-prepare-pypi-publish.sh` and `scripts/ci-publish-npm-oidc.sh`
  re-verifying staged SHA-256 digests against the signed `SHA256SUMS` manifest
  before upload
- Published-release staging and live registry digest and provenance verification
  (`scripts/release-stage-published.sh`, `scripts/release-verify-registries.sh`,
  `scripts/release-verify-registries.py`, `make release-stage-published`,
  `make release-verify-registries`), binding staged signing keys, fingerprint
  pins and release notes to the verified tag commit and checking PyPI
  organization ownership (`3leaps`), PyPI PEP 740 provenance attestations, npm
  SHA-512 SRI integrity, and npm Sigstore provenance attestations
- Read-only GitHub repository and OIDC environment preflight
  (`scripts/release-github-preflight.sh`, `make release-github-preflight`),
  verifying the `publish-pypi` and `publish-npm` environments (required
  reviewer + `v*` tag policy), the `Tag Publish Protection` ruleset, and
  `immutable_releases`
- OpenPGP signer command-line pinning (`-c gpg.format=openpgp -c gpg.program=gpg
  -c gpg.openpgp.program=gpg`), default `~/.gnupg` keyring refusal in
  `scripts/release-tag-common.sh` and `scripts/release-post-tag-selector.sh`,
  and the 3-line tag message attribution trailer in
  `scripts/release-prepare-tag-message.py`
- Bare-name npm redirector helper (`scripts/pack-npm-redirector.sh`,
  `make release-pack-npm-redirector`) and two-phase unsigned draft staging
  (`make release-stage`, `make release-crates-clean`)
- Rust `canon-diff` crosscheck driver enforces lowercase-only ASCII hex
  (`0-9a-f`) on `--max-bytes`, `--max-depth`, `--max-members` and
  `--max-string-bytes`, matching Go `difftool`, Python and TypeScript drivers
- macOS `/bin/bash` (Bash 3.2) empty-array expansion and `EXIT` trap exit-code
  preservation in `scripts/build-wheel.sh` and release scripts, enforced by a
  static `bash -n` and empty-array guard in `scripts/jq-portability.sh`
- Windows-portable mode-`120000` symlink index blobs and `core.autocrlf=false`
  in `scripts/surface-scan.test.sh` and `scripts/content-check.test.sh`, and
  `npm` (`>= 10.0.0`) and `uv` (`>= 0.5.0`) tool minimum declarations in
  `.goneat/tools.yaml` and `config/doctor-versions.txt`
- Verbatim `LICENSE-MIT` and `LICENSE-APACHE` texts with project name and
  trademark notices separated into `NOTICE` at the repository root and in the
  Python and TypeScript binding packages

## [0.1.2] - 2026-10-28

- Python binding `canonprims` (`bindings/python`, PyO3): one abi3 wheel per
  platform for CPython 3.10 and later, on linux amd64/arm64 (manylinux2014),
  darwin arm64 and windows amd64/arm64. The four verbs over any buffer with
  explicit `Limits` (a negative limit behaves as 0); refusals raised as
  `canonprims.Refusal` with the normative code and byte offset
- TypeScript binding `@3leaps/canonprims` (`bindings/typescript`): one
  WebAssembly module with no imports, embedded in an ES module with no runtime
  dependencies, tested in CI on Node.js 20 and 22. The four verbs over
  `Uint8Array` or any `ArrayBufferView` with explicit limits; refusals thrown
  as `Refusal`. A string with an unpaired surrogate is a `TypeError`, and an
  input longer than `maxBytes` is refused before it reaches the module
- Both bindings pass the `canonical-json/v0` corpus and agree with Rust byte
  for byte on the corpus and the crosscheck seeds (`make python-check`,
  `make ts-check`)
- The wheels and the npm package are release assets, built and tested in the
  tag workflow and covered by the release checksums and both signatures
- The WebAssembly crate allows unsafe code only on its exported functions
  ([SecDR-0001](docs/security/SecDR-0001-wasm-export-unsafe-allowance.md))
- The release tag restore confirms origin's tag object even when the checkout
  already holds it
- Built bindings carry no build-host path
- The trademark notice names 3 Leaps, LLC as a North Carolina LLC

## [0.1.1] - 2026-10-27

The first published release. A `v0.1.0` tag was created but never released:
its tag workflow could not read the tag on a private repository. Everything
listed here ships in 0.1.1.

- The release workflow looks up its tag through the GitHub API with the
  read-only job token, so it runs on a private repository
- RFC 8785 JSON Canonicalization Scheme (`jcs/rfc8785`) over a strict I-JSON
  loader, in Rust (`canonprims-core`, `canonprims-json`) and in pure Go
  (`github.com/3leaps/canonprims/canon`), with the same refusal codes and explicit limits
- `canon` command: `canon jcs [--check] [--digest] FILE|-`, `canon info` and
  `canon version [--extended]`
- Conformance corpus `canonical-json/v0`, whose file-based accept cases are
  witnessed against ECMAScript and a separate Python checker
- Rust/Go byte-for-byte agreement gate on the corpus and on generated input
- Release process: one signed tag per release (`vX.Y.Z`) for the Rust crates
  and the root Go module, committed public signing pins and
  fingerprint anchors read from the tagged commit, a read-only tag workflow
  that builds the `canon` CLI for five platforms, and crates.io publication
  in which package verification is compiled only in credential-free CI and
  the registry token is released only for the verified package's checksum
- Public-surface checks: a vocabulary-free content check of tracked files in
  `make check`, and a maintainer-only limensafe scan in `make pr-final`

[Unreleased]: https://github.com/3leaps/canonprims/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/3leaps/canonprims/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/3leaps/canonprims/compare/v0.1.5...v0.2.0
[0.1.5]: https://github.com/3leaps/canonprims/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/3leaps/canonprims/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/3leaps/canonprims/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/3leaps/canonprims/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/3leaps/canonprims/releases/tag/v0.1.1
