# canonprims

Canonical serialization for structured data (RFC 8785 and successors).

canonprims turns a structured document into one exact byte sequence, so that
two programs, in two languages, on two operating systems, hash it to the same
digest. Its first scheme is the RFC 8785 JSON Canonicalization Scheme
(`jcs/rfc8785`).

There are four implementations:

- **Rust** crates (`canonprims-core`, `canonprims-json`) and the
  `canonprims` command.
- **Go**, a pure-Go package (`github.com/3leaps/canonprims/canon`) in the
  root module, that uses only the standard library and needs no cgo.
- **Python**, a pure-Python package (`canonprims` on PyPI) that uses only the
  standard library.
- **TypeScript**, a native TypeScript package (`@3leaps/canonprims` on npm)
  with no dependencies and no WebAssembly.

All four must pass the same conformance corpus
(`conformance/canonical-json/v0`) and produce byte-identical results on
generated input. CI fails if any one disagrees.

The four share a parser architecture (an explicit container stack, members
written in place and re-sorted only when out of order), so their agreement
is weaker evidence against a shared parser-design error. The independent
evidence comes from elsewhere: number serialization is implemented
differently in each (ryu-based in Rust, `strconv` with an exact `math/big`
integer check in Go, the language's own shortest round-trip digits in Python
and TypeScript, placed by the ECMAScript rules), and the corpus expectations
are hand-derived, with the
file-based accept cases also checked against ECMAScript and a separate Python
checker (see Development).

### Packages

| Language | Package | Status |
| --- | --- | --- |
| Rust | `canonprims-core`, `canonprims-json` (crates.io) | shipped with v0.1.1 |
| Go | `github.com/3leaps/canonprims` (package `canon`) | shipped with v0.1.1 |
| TypeScript | `@3leaps/canonprims` (npm), a native TypeScript implementation with no dependencies | shipped with v0.1.2; native from v0.2.0 |
| Python | `canonprims` (PyPI), a pure-Python implementation with no dependencies | shipped with v0.1.2; pure Python from v0.2.0 |

The four implementations are independent and pass the same corpus; their
outputs are compared byte for byte on generated input. Releases 0.1.2 to
0.1.5 built the Python and TypeScript packages from the Rust
implementation; see `bindings/python/README.md` and
`bindings/typescript/README.md`.

## Status

0.1.1 was the first release; 0.1.2 adds the Python and TypeScript bindings; 0.1.3 adds OIDC Trusted Publishing for PyPI and npm and published-release registry verification; 0.1.5 renames the command from `canon` to `canonprims` and adds vector, NDJSON-prefix and canonical-set helpers; 0.2.0 replaces the Rust-built Python and TypeScript packages with pure-Python and native TypeScript implementations, which also expose the composition helpers. While the version is 0.x the API may still change between minor releases.

## Use

### Command line

```console
$ echo '{"b": 2, "a": [1.0, 1e21]}' | canonprims jcs
{"a":[1,1e+21],"b":2}
$ echo '{"b": 2, "a": 1}' | canonprims jcs --digest
sha256:...
$ canonprims jcs --check fixture.json    # exit 0 only if already canonical
$ echo '{"b": 2, "a": 1}' | canonprims jcs --vector
{"byte_length":13,"canonical":"{\"a\":1,\"b\":2}","digest":"sha256:...","scheme":"jcs/rfc8785"}
$ canonprims jcs --ndjson-array --head 4 --digest journal.ndjson   # first 4 lines as one array
sha256:...
$ echo '[{"id":"b"},{"id":"a"}]' | canonprims jcs --sort-set
[{"id":"a"},{"id":"b"}]
$ canonprims info
{"corpus":"canonical-json/v0","corpus_digest":"sha256:...","scheme":"jcs/rfc8785","spec":"RFC 8785"}
$ canonprims version --extended
{"name":"canonprims","schemes":[{"corpus":"canonical-json/v0",...}],"version":"0.2.1"}
```

`--vector` writes the canonical bytes, their length and digest as one
canonical JSON object. `--ndjson-array` reads strict LF-terminated NDJSON
(no CR LF, no blank or unterminated line) as one array; `--head N` uses
exactly the first N lines. `--sort-set` sorts an array's elements by their
canonical bytes and refuses duplicates; with `--check` it requires the input
to be sorted already. The command was named `canon` through 0.1.4.

The command writes data to stdout and diagnostics to stderr. Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | The input was refused, or `--check` found it not canonical |
| 2 | Usage error |
| 4 | The input could not be read |
| 5 | The output could not be written |

### Rust

```rust
use canonprims_json::canonprims_core::{DigestAlg, Limits};

let limits = Limits::default();
let bytes = canonprims_json::canonicalize(br#"{"b":2,"a":1}"#, &limits)?;
assert_eq!(bytes, br#"{"a":1,"b":2}"#);
let digest = canonprims_json::digest(br#"{"b":2,"a":1}"#, &limits, DigestAlg::Sha256)?;
let vector = canonprims_json::vector(br#"{"b":2,"a":1}"#, &limits)?; // .to_json()
let set = canonprims_json::sort_canonical_set(br#"[2,1]"#, &limits)?;
let cut = canonprims_json::canonicalize_ndjson(b"{\"a\":1}\n", None, &limits)?;
```

### Go

```go
import "github.com/3leaps/canonprims/canon"

out, err := canon.Canonicalize(canon.JCS, input, canon.DefaultLimits())
d, err := canon.Digest(canon.JCS, input, canon.DefaultLimits(), "sha256")
v, err := canon.VectorOf(input, canon.DefaultLimits()) // v.JSON()
set, err := canon.SortCanonicalSet([]byte(`[2,1]`), canon.DefaultLimits())
cut, err := canon.CanonicalizeNDJSON(journal, 4, canon.DefaultLimits())
```

## What it refuses

Nothing is repaired. Input outside the RFC 8785 / I-JSON domain is refused
with a named code that is the same in every language:

`invalid_json`, `invalid_utf8`, `duplicate_member`, `lone_surrogate`,
`noncharacter`, `non_finite_number`, `integer_outside_binary64`, `too_deep`,
`too_large`. The canonical-set helpers add `not_an_array` and
`duplicate_set_element`.

Every call takes explicit limits on input size, nesting depth, object
members and string length. When a limit is exceeded the call returns a
refusal. It never panics and never allocates without bound.

The precise rules, including which code applies when an input has several
defects, are in [docs/spec/jcs-rfc8785.md](docs/spec/jcs-rfc8785.md).

## What it does not do

- **No Unicode normalization.** Strings are canonicalized as given, and NFC
  is the caller's policy.
- **No YAML or other formats.** canonprims stays a leaf with no YAML
  dependency. For YAML input, project to I-JSON with
  [yamlprims](https://github.com/3leaps/yamlprims) and pass the result to
  canonprims, or use the [canondocs](https://github.com/3leaps/canondocs)
  command line directly; see
  [docs/guides/yaml-config-digest.md](docs/guides/yaml-config-digest.md).
- **No schema validation.**

## Development

```console
make check        # everything CI runs: fmt, lint, tests, corpus, witnesses, crosscheck, deny
make crosscheck   # Rust, Go and Python agreement only (ts-check covers TypeScript)
make corpus       # regenerate the corpus from scripts/canonical-json-corpus.py
make doctor       # host tool versions against the recommended minimums
make pr-final     # before a PR: check plus the maintainer's public-surface scan
make python-check # Python: build the wheel, run its tests and corpus, agree with Rust
make ts-check     # TypeScript: build the package, run its tests and corpus, agree with Rust
```

Requirements:

- Rust 1.88 or later.
- Go 1.21 or later for the module (CI uses Go 1.26).
- Python 3.
- Node.js and network access to GitHub, for the independent corpus witnesses.
- `cargo-deny`.
- The `yamlprims` CLI from a [3leaps/yamlprims](https://github.com/3leaps/yamlprims)
  release archive pinned in `config/yamlprims-cli.txt`, named by
  `CANONPRIMS_YAMLPRIMS_BIN` as an absolute path (never looked up on `PATH`).
  `make check` and the release tooling read the workflow YAML through it. The
  trust anchor is the binary's SHA-256 committed in that file, not the path:
  the file is copied, and the copy runs only if its digest is the committed
  one for the host platform. It is a host tool for these checks only; nothing
  built or shipped from this repository depends on it.

  ```bash
  export CANONPRIMS_YAMLPRIMS_BIN=/absolute/path/to/yamlprims
  ```
- For `make python-check`: Python 3.10 or later with `venv` and `pip`;
  it installs the hash-pinned build backend in
  `config/python-build-requirements.txt` into a throwaway environment.
- For `make ts-check`: Node.js 20 or later and npm; it installs the TypeScript compiler pinned in
  `bindings/typescript/package-lock.json`.

`.goneat/tools.yaml` declares a recommended minimum version for each host tool
the checks and the release ceremony run (git, gh, jq, Python, gpg, minisign,
Go, yamlprims), and `make doctor` reports each one against it (`DOCTOR_SCOPE=dev` for the
development set). It fails when a tool is missing, older, or prints a version
it cannot read; `config/doctor-versions.txt` says how each tool's version is
read. The minimums are the versions this repository is known to
work with, not proven lower bounds; older versions may work, YMMV. Two are
firm: jq 1.6 rejects a jq keyword used as a variable name, and the release
scripts refuse Python older than 3.11.

The corpus expectations are written by hand or taken from RFC 8785. They are
not produced by any implementation. `make witness` checks the expected
bytes of every file-based accept case against ECMAScript `JSON.stringify`
and against a separate Python checker pinned by commit and sha256
(`config/witness.sha256`). The Python checker cannot witness the five
accept cases for ES6-spelled integers, and says so. Neither witness enforces
the strict input domain, so refusal cases and generated cases rest on the
four implementations agreeing.

## License

Licensed under either of [Apache License, Version 2.0](LICENSE-APACHE) or
[MIT license](LICENSE-MIT) at your option. See [NOTICE](NOTICE) for project
name and trademark notices.

Unless you explicitly state otherwise, any contribution intentionally
submitted for inclusion in this work, as defined in the Apache-2.0 license,
shall be dual licensed as above, without any additional terms or conditions.
