# SPDX-License-Identifier: MIT OR Apache-2.0
"""Differential driver (docs/spec/jcs-rfc8785.md, "Conformance harness
protocol"): one hex-encoded input per stdin line, one result per stdout line,
default limits.

An optional argument selects the operation, as the Rust and Go drivers do:
``jcs`` (default), ``vector``, ``vector-canonical``, ``sort-set``,
``check-set``, ``ndjson[:N]``, ``ndjson-set[:N]``. An unknown one exits 2.
"""

from __future__ import annotations

import re
import sys
from typing import Callable, Optional

import canonprims

Operation = Callable[[bytes, canonprims.Limits], bytes]
_HEX = re.compile(r"(?:[0-9a-f]{2})*")
_HEAD = re.compile(r"(?P<name>ndjson|ndjson-set)(?::(?P<n>[0-9]+))?")


def _check_set(data: bytes, limits: canonprims.Limits) -> bytes:
    canonprims.check_canonical_set(data, limits)
    return data


def _ndjson_set(head: Optional[int]) -> Operation:
    def op(data: bytes, limits: canonprims.Limits) -> bytes:
        elements = canonprims.ndjson_elements(data, limits, head)
        # As the command does: the lines were bounded when selected.
        unbounded = canonprims.Limits(
            max_bytes=sys.maxsize,
            max_depth=limits.max_depth,
            max_object_members=limits.max_object_members,
            max_string_bytes=limits.max_string_bytes,
        )
        return canonprims.assemble_canonical_set(elements, unbounded)

    return op


def operation(mode: str) -> Optional[Operation]:
    if mode in ("", "jcs"):
        return canonprims.canonicalize
    if mode == "vector":
        return lambda data, limits: canonprims.vector(data, limits).to_json()
    if mode == "vector-canonical":
        return lambda data, limits: canonprims.vector_of_canonical(data, limits).to_json()
    if mode == "sort-set":
        return canonprims.sort_canonical_set
    if mode == "check-set":
        return _check_set
    m = _HEAD.fullmatch(mode)
    if m is None:
        return None
    head = None
    if m.group("n") is not None:
        # As the Go driver (strconv.Atoi): a head outside the signed 64-bit
        # range is a usage error. Bound the digits before converting.
        digits = m.group("n").lstrip("0") or "0"
        if len(digits) > 19:
            return None
        head = int(digits)
        if head < 1 or head > 2**63 - 1:
            return None
    if m.group("name") == "ndjson":
        return lambda data, limits: canonprims.canonicalize_ndjson(data, limits, head)
    return _ndjson_set(head)


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    op = operation(mode)
    if op is None:
        print(f"canon-diff: unknown operation {mode!r}", file=sys.stderr)
        return 2
    limits = canonprims.Limits()
    out = sys.stdout.buffer
    for raw in sys.stdin.buffer:
        # LF-terminated only: a CR is not hex and is refused, as in Rust and Go.
        line = raw[:-1] if raw.endswith(b"\n") else raw
        try:
            text = line.decode("ascii")
        except UnicodeDecodeError:
            text = None
        if text is None or _HEX.fullmatch(text) is None:
            print("canon-diff: line is not hex", file=sys.stderr)
            return 2
        data = bytes.fromhex(text)
        try:
            out.write(b"ok " + op(data, limits).hex().encode() + b"\n")
        except canonprims.Refusal as r:
            out.write(r.code.encode() + b"\n")
    out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
