# canonprims (Python)

RFC 8785 JSON canonicalization over a strict I-JSON loader, in pure Python:
one `py3-none-any` wheel with no dependencies outside the standard library,
no compiler and no native extension. It is gated by the same
`canonical-json/v0` conformance corpus as the Rust and Go implementations,
and compared with them byte for byte on generated input.

```python
import canonprims

limits = canonprims.Limits()  # explicit on every call; documented defaults
canonprims.canonicalize(b'{"b":1,"a":2}', limits)  # b'{"a":2,"b":1}'
canonprims.digest(b'{"b":1,"a":2}', limits)        # 'sha256:...'
canonprims.check(b'{"a":2,"b":1}', limits)         # None, or raises Refusal
canonprims.scheme_info()
```

The composition helpers match the Rust crate and the Go package:

```python
canonprims.vector(b'{"b":1}', limits).to_json()       # golden test vector
canonprims.canonicalize_ndjson(b'1\n{"a":2}\n', limits, head=2)
canonprims.sort_canonical_set(b'[3,1,2]', limits)     # b'[1,2,3]'
canonprims.check_canonical_set(b'[1,2,3]', limits)
canonprims.assemble_canonical_set([b'2', b'1'], limits)
```

Input is the bytes of any buffer exporter (`bytes`, `bytearray`, `memoryview`,
`array`, `mmap`, ...); a `str` is encoded as UTF-8. Limits follow the spec: a
negative limit behaves as 0. An input with no canonical form raises
`canonprims.Refusal` (a `ValueError`) with a normative `code` and an
informative byte `offset`. Nothing is repaired. Nesting uses an explicit
stack, not the call stack, so `max_depth` can be raised safely.

Requires Python 3.10 or later. With no native code, the one wheel installs
wherever such a Python runs, on any operating system and architecture. See the
repository README and `docs/spec/jcs-rfc8785.md` for the scheme.

## Performance and native wheels

The implementation decodes the whole input in one call and scans it with
compiled regular expressions, so typical documents (manifests, metadata,
records) take well under a millisecond, and a 10 MiB input takes from
under a second (long strings) to a few seconds (densely packed small
values). Compiled native accelerator wheels (PEP 425 platform wheels
alongside this `py3-none-any` fallback) remain a possible future option if a
high-volume workload ever warrants them; the pure package would stay the
reference and the fallback.
