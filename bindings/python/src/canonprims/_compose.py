# SPDX-License-Identifier: MIT OR Apache-2.0
"""Composition helpers over canonicalize (docs/spec/jcs-rfc8785.md,
"Composition helpers"): a port of canon/compose.go. Limits arrive as
non-negative ints; refusals are Stop with byte offsets."""

from __future__ import annotations

import re
from typing import Iterable

from ._jcs import Stop, canonicalize

# Top-level structure of canonical bytes: a string (every '"' and '\' inside
# is escaped) or one structural byte. Numbers and literals are skipped.
_TOKEN = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"|[\[\]{},]', re.S)


def _element_limits(limits: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """One level shallower, so the assembled array stays within max_depth."""
    max_bytes, max_depth, max_members, max_string = limits
    if max_depth == 0:
        raise Stop("too_deep", 0, True)
    return (max_bytes, max_depth - 1, max_members, max_string)


def check(raw: bytes, limits: tuple[int, int, int, int]) -> None:
    out = canonicalize(raw, *limits)
    if out != raw:
        raise Stop("not_canonical", first_difference(out, raw), True)


def first_difference(a: bytes, b: bytes) -> int:
    """The length of the common prefix: a binary search of C-speed
    comparisons, never a Python loop over the bytes."""
    va, vb = memoryview(a), memoryview(b)
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:  # a[:lo] == b[:lo]
        mid = (lo + hi + 1) // 2
        if va[:mid] == vb[:mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def ndjson_elements(raw: bytes, head: int | None, limits: tuple[int, int, int, int]) -> list[bytes]:
    elem = _element_limits(limits)
    max_bytes = limits[0]
    out: list[bytes] = []
    pos = 0
    n = len(raw)
    while (head is None or len(out) < head) and pos < n:
        # Look for the LF only where it may lie: a line ending past max_bytes
        # is refused without scanning the rest of the input.
        window = min(n, max_bytes)
        nl = raw.find(b"\n", pos, window) if pos < window else -1
        if nl < 0:
            if n > max_bytes:
                raise Stop("too_large", max_bytes, True)
            raise Stop("invalid_json", n, True)  # the final line has no LF
        body = raw[pos:nl]
        if body.endswith(b"\r"):
            raise Stop("invalid_json", nl - 1, True)
        if not body.strip(b" \t\r"):
            raise Stop("invalid_json", pos, True)
        try:
            out.append(canonicalize(body, *elem))
        except Stop as stop:
            raise Stop(stop.code, pos + stop.at, True) from None
        pos = nl + 1
    if not out or (head is not None and len(out) < head):
        raise Stop("invalid_json", pos, True)
    return out


def join(elements: list[bytes]) -> bytes:
    return b"[" + b",".join(elements) + b"]"


def _split_array(c: bytes) -> list[bytes] | None:
    """The top-level elements of canonical bytes, or None if not an array."""
    if len(c) < 2 or c[0] != 0x5B or c[-1] != 0x5D:
        return None
    if len(c) == 2:
        return []
    out: list[bytes] = []
    depth = 0
    start = 1
    for m in _TOKEN.finditer(c, 1, len(c) - 1):
        t = m.group()
        if len(t) != 1:
            continue  # a string
        if t in b"[{":
            depth += 1
        elif t in b"]}":
            depth -= 1
        elif depth == 0:  # a top-level comma
            out.append(c[start : m.start()])
            start = m.end()
    out.append(c[start:-1])
    return out


def _sort_set(elements: list[bytes]) -> bytes:
    elements.sort()  # unsigned bytewise; a prefix sorts first
    at = 1  # where the repeat would start in the sorted output
    for i in range(1, len(elements)):
        at += len(elements[i - 1]) + 1
        if elements[i - 1] == elements[i]:
            raise Stop("duplicate_set_element", at, True)
    return join(elements)


def sort_canonical_set(raw: bytes, limits: tuple[int, int, int, int]) -> bytes:
    elements = _split_array(canonicalize(raw, *limits))
    if elements is None:
        raise Stop("not_an_array", 0, True)
    return _sort_set(elements)


def check_canonical_set(raw: bytes, limits: tuple[int, int, int, int]) -> None:
    out = sort_canonical_set(raw, limits)
    if out != raw:
        raise Stop("not_canonical", first_difference(out, raw), True)


def assemble_canonical_set(elements: Iterable[bytes], limits: tuple[int, int, int, int]) -> bytes:
    elem = _element_limits(limits)
    max_bytes = limits[0]
    size = 2
    parts: list[bytes] = []
    for e in elements:
        comma = 1 if parts else 0
        if size > max_bytes or len(e) > max_bytes - size - comma:
            raise Stop("too_large", max_bytes, True)
        size += comma + len(e)
        check(e, elem)
        parts.append(e)
    if size > max_bytes:
        raise Stop("too_large", max_bytes, True)
    return _sort_set(parts)
