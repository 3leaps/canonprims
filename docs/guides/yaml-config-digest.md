# Digesting a YAML config file

Give a YAML or JSON configuration file (policy, manifest, role definition) a
stable SHA-256 digest you can sign and compare, with no C code underneath.

`canonprims` is a leaf primitive: it canonicalizes and digests I-JSON under
RFC 8785 (`jcs/rfc8785`) and carries no YAML parser. For YAML input, compose it
with [yamlprims](https://github.com/3leaps/yamlprims) (YAML 1.2.2 Core Schema
to RFC 7493 I-JSON) or run the [canondocs](https://github.com/3leaps/canondocs)
CLI, which composes both libraries in a single binary:

```text
YAML 1.2.2 Core Schema -> RFC 7493 I-JSON (yamlprims) -> RFC 8785 JCS (canonprims) -> SHA-256
```

For an overview of the full pair across `yamlprims`, `canonprims`, and
`canondocs`, see
[canondocs `docs/guides/yaml-json-digest-pair.md`](https://github.com/3leaps/canondocs/blob/main/docs/guides/yaml-json-digest-pair.md).

## Example input

Given `policy.yaml`:

```yaml
version: 1
policy:
  retries: 3
  enabled: true
  name: "default"
```

Its canonical RFC 8785 form (68 bytes) and SHA-256 digest are:

```text
{"policy":{"enabled":true,"name":"default","retries":3},"version":1}
sha256:0b134816dc57f19276edc84cb2afc639115b5384e37e3f74ad072179b0d314cc
```

## Command line (`canondocs`)

```sh
canondocs jcs --digest policy.yaml
# sha256:0b134816dc57f19276edc84cb2afc639115b5384e37e3f74ad072179b0d314cc

# From stdin (explicit --from yaml required on stdin):
canondocs jcs --from yaml --digest < policy.yaml

# Golden vector record (canonical bytes, byte length, digest, scheme):
canondocs jcs --vector policy.yaml

# Multi-document YAML bundle (opt-in; single-document refusal is the default):
canondocs jcs --multi-doc=array --digest bundle.yaml
canondocs jcs --multi-doc=ndjson bundle.yaml

# Inspect pinned yamlprims / canonprims versions and yamlprims spec revision:
canondocs info
```

## Go (`yamlprims` + `canonprims`)

Requires `github.com/3leaps/yamlprims` (`v0.4.0` or later) and
`github.com/3leaps/canonprims` (`v0.2.0` or later). Both packages are pure Go
using only the standard library.

The recipe below matches the `canondocs v0.2.0` default limits (16 MiB input,
depth 64, 65536 mapping members, 4 MiB string/key budget) and single-document
contract, with opt-in merge keys via `allowMergeKeys`. `yaml.LoadAllBytes` and
`yaml.EncodeIJSONWith` return `*yaml.Error` (see the Go error column in
[Refusals you will meet](#refusals-you-will-meet)); `canon.Digest` returns
`canon.Refusal`.

```go
package main

import (
	"fmt"
	"math"
	"os"

	"github.com/3leaps/canonprims/canon"
	"github.com/3leaps/yamlprims/yaml"
)

func DigestYAMLConfig(input []byte, allowMergeKeys bool) (string, error) {
	const (
		maxInputBytes    = 16 << 20
		maxDepth         = 64
		maxObjectMembers = 65536
		maxStringBytes   = 4 << 20
	)

	yopts := yaml.DefaultIJSONOptions()
	yopts.UnknownTags = yaml.UnknownTagsReject
	if allowMergeKeys {
		yopts.MergeKeys = yaml.MergeKeysApply
	} else {
		yopts.MergeKeys = yaml.MergeKeysReject
	}
	yopts.Limits.MaxInputBytes = maxInputBytes
	yopts.Limits.MaxDepth = maxDepth
	yopts.Limits.MaxScalarBytes = maxStringBytes
	yopts.Limits.MaxKeyBytes = maxStringBytes + int(yaml.NodeOverhead)
	yopts.Limits.MaxMappingEntries = maxObjectMembers
	yopts.Limits.MaxDocuments = 2 // distinguishes 1 doc from multi-doc streams
	yopts.Limits.MaxOutputBytes = max(yopts.Limits.MaxOutputBytes, maxInputBytes)

	docs, yerr := yaml.LoadAllBytes(input, yopts)
	if yerr != nil {
		// With MaxDocuments=2, a 3+ document stream fails here with
		// ErrorKindLimitExceeded (LimitMaxDocuments).
		return "", yerr
	}
	switch len(docs) {
	case 0:
		return "", fmt.Errorf("empty_stream: stream holds no document")
	case 1:
	default:
		return "", fmt.Errorf("multi_document_stream: stream holds more than one document")
	}

	ijson, yerr := yaml.EncodeIJSONWith(docs[0].IntoRoot(), yopts)
	if yerr != nil {
		return "", yerr
	}

	// Input size and projected I-JSON output size were already bounded by
	// yamlprims (MaxInputBytes / MaxOutputBytes). Lift only MaxBytes here while
	// keeping canonprims depth, member, and string-length limits in force.
	limits := canon.Limits{
		MaxBytes:         math.MaxInt,
		MaxDepth:         maxDepth,
		MaxObjectMembers: maxObjectMembers,
		MaxStringBytes:   maxStringBytes,
	}
	return canon.Digest(canon.JCS, []byte(ijson), limits, "sha256")
}

func main() {
	data, err := os.ReadFile("policy.yaml")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	digest, err := DigestYAMLConfig(data, false)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Println(digest)
}
```

## Other languages (Rust, Python, TypeScript)

Recipes are added to this guide only after they are cross-checked against the
shared 75 `yaml/jcs-rfc8785-v0` conformance vectors (published in
[canondocs `v0.2.0` `testdata/yaml-jcs-rfc8785-v0`](https://github.com/3leaps/canondocs/tree/v0.2.0/testdata/yaml-jcs-rfc8785-v0)).
Today the **canondocs CLI** (`canondocs v0.2.0`) and **Go**
(`github.com/3leaps/yamlprims v0.4.0` + `github.com/3leaps/canonprims v0.2.0`)
recipes above are cross-checked and proven against all 75 vectors.

`canonprims` already exposes the matching `digest` entry point in every
language:

- **Rust:** `canonprims_json::digest(bytes, &limits, DigestAlg::Sha256)`
- **Go:** `canon.Digest(canon.JCS, bytes, limits, "sha256")`
- **Python:** `canonprims.digest(data, limits=..., alg="sha256")`
- **TypeScript:** `digest(input, limits, "sha256")`

Rust, Python, and TypeScript recipes will be added here once each language's
`yamlprims` + `canonprims` composition is cross-checked against the 75 vectors.

## Refusals you will meet

Both `yamlprims` and `canonprims` fail closed rather than repairing or guessing
input. `canondocs` maps every failure to a single refusal code; calling
`yamlprims` directly in Go returns a `*yaml.Error` with `Error.Kind` (and
`Detail`), while `canon.Digest` returns `canon.Refusal`:

| Condition | `canondocs` CLI code | `yamlprims` Go `*yaml.Error` / recipe error | Notes |
| --- | --- | --- | --- |
| Empty, whitespace-only, or comment-only file | `empty_stream` | `len(docs) == 0` check | An explicit empty document (`---`) or `null`/`~` is JSON `null`. |
| More than one YAML document (`---`) | `multi_document_stream` | `len(docs) > 1` (2 docs) or `ErrorKindLimitExceeded` (`LimitMaxDocuments`, 3+ docs) | Refused by default; opt in with `canondocs --multi-doc=array` or `--multi-doc=ndjson`. |
| Non-string mapping key (`1: a`, `true: a`, `[a]: 1`) | `non_string_key` | `ErrorKindType` (`Detail.Found == "non_string_key"`) or `ErrorKindInvalidKey` | Every mapping key must resolve to a string. |
| Repeated key in a mapping | `duplicate_key` | `ErrorKindDuplicateKey` | Duplicate keys are never last-wins. |
| `.nan`, `.inf`, `-.inf`, or overflowing float | `non_finite_number` | `ErrorKindFloatOutOfRange` | I-JSON and RFC 8785 admit finite numbers only. |
| Integer outside `-(2^53-1)..2^53-1` | `integer_outside_ijson` | `ErrorKindIntegerOutOfRange` | Stricter than JSON binary64 so distinct YAML integers never collide. |
| Tag outside YAML 1.2.2 Core Schema (`!custom`, `!!timestamp`) | `unsupported_tag` | `ErrorKindUnknownTag` | Core tags (`!!str`, `!!int`, `!!float`, `!!bool`, `!!null`, `!!seq`, `!!map`) resolve normally. |
| `<<` merge key | `merge_key_rejected` | `ErrorKindMergeRejected` | Refused by default; opt in with `allowMergeKeys=true` (`yaml.MergeKeysApply`) / `--allow-merge-keys`. Quoted `"<<"` is an ordinary string key. |
| Unicode noncharacter (`U+FDD0..U+FDEF`, `U+nFFFE`, `U+nFFFF`) | `noncharacter` | `ErrorKindType` (`Detail.Found == "noncharacter"`) | Rejected in both keys and string values. |
| Ill-formed UTF-8 | `invalid_utf8` | `ErrorKindInvalidUtf8` | Input must be valid UTF-8. |
| Nesting, size, member, or alias-expansion limit exceeded | `too_deep` / `too_large` | `ErrorKindLimitExceeded` (`LimitMaxDepth`, etc.) / `ErrorKindOutputLimitExceeded` | Bounded input, node, alias, and I-JSON output-byte budgets prevent expansion bombs. |

## Digest stability

A digest depends on the YAML 1.2.2 Core Schema loading rules, the I-JSON
projection, and RFC 8785 canonicalization. A specification-level fix in
`yamlprims` or `canonprims` that changes a loaded value changes the digest of
affected inputs and is called out in the release notes. Record the pinned
`yamlprims` and `canonprims` versions (or the output of `canondocs info`)
alongside long-lived digests.
