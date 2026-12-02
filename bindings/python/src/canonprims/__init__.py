# SPDX-License-Identifier: MIT OR Apache-2.0
"""RFC 8785 JSON canonicalization over a strict I-JSON loader.

A pure-Python implementation of the ``jcs/rfc8785`` scheme, with no
dependencies outside the standard library, gated by the same conformance
corpus as the Rust crate and the Go package and compared with them byte for
byte. The same four verbs: :func:`canonicalize`, :func:`check`,
:func:`digest` and :func:`scheme_info`, and the same composition helpers:
:func:`vector`, :func:`vector_of_canonical`, :func:`ndjson_elements`,
:func:`canonicalize_ndjson`, :func:`sort_canonical_set`,
:func:`check_canonical_set` and :func:`assemble_canonical_set`.

Input is bytes from any object that exports a buffer (its raw bytes, in C
order); a ``str`` is encoded as UTF-8 and nothing else. An input with no
canonical form raises :class:`Refusal` carrying one normative code; nothing
is repaired.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Final, Iterable, Optional, Union

from . import _compose, _jcs
from ._jcs import Stop as _Stop

__all__ = [
    "CODES",
    "SET_CODES",
    "Limits",
    "Refusal",
    "SchemeInfo",
    "Vector",
    "assemble_canonical_set",
    "canonicalize",
    "canonicalize_ndjson",
    "check",
    "check_canonical_set",
    "digest",
    "ndjson_elements",
    "scheme_info",
    "sort_canonical_set",
    "vector",
    "vector_of_canonical",
]

__version__: Final[str] = "0.2.0"

Input = Union[bytes, bytearray, memoryview, str]  # or any buffer exporter

#: Every refusal code of the four verbs, in spec order. ``not_canonical``
#: comes only from check (and the helpers that require canonical input).
CODES: Final = (
    "too_large",
    "invalid_utf8",
    "invalid_json",
    "lone_surrogate",
    "noncharacter",
    "duplicate_member",
    "non_finite_number",
    "integer_outside_binary64",
    "too_deep",
    "not_canonical",
)

#: The two refusal codes only the canonical-set helpers produce.
SET_CODES: Final = (
    "not_an_array",
    "duplicate_set_element",
)

_SCHEME: Final = "jcs/rfc8785"
# The sha256 of the conformance corpus MANIFEST.json this implementation was
# gated against (the test suite checks it against the corpus).
_CORPUS_DIGEST: Final = "sha256:de3ac543580ddb90f7e3a6e72239097274d3635ea783f302a9260b5a7d0c8d90"


class Refusal(ValueError):
    """The input has no canonical form (or, from :func:`check`, is not in it).

    ``code`` is normative and identical across languages; ``offset`` is the
    informative byte offset in the input where the defect was found.
    """

    def __init__(self, code: str, offset: int) -> None:
        super().__init__(f"{code} at byte {offset}")
        self.code = code
        self.offset = offset


@dataclass(frozen=True)
class Limits:
    """Explicit resource limits; every verb takes one.

    Exceeding a limit is a ``too_large`` or ``too_deep`` refusal. A limit of 0
    allows none of that thing, and a negative limit behaves as 0. Each limit
    must be an ``int`` (not ``bool``). The defaults match every other
    canonprims implementation.
    """

    max_bytes: int = _jcs.DEFAULT_MAX_BYTES
    max_depth: int = _jcs.DEFAULT_MAX_DEPTH
    max_object_members: int = _jcs.DEFAULT_MAX_OBJECT_MEMBERS
    max_string_bytes: int = _jcs.DEFAULT_MAX_STRING_BYTES

    def __post_init__(self) -> None:
        for name in ("max_bytes", "max_depth", "max_object_members", "max_string_bytes"):
            value = getattr(self, name)
            if type(value) is not int:
                raise TypeError(f"Limits.{name} must be an int, got {value!r}")

    def _args(self) -> tuple[int, int, int, int]:
        return (
            max(self.max_bytes, 0),
            max(self.max_depth, 0),
            max(self.max_object_members, 0),
            max(self.max_string_bytes, 0),
        )


@dataclass(frozen=True)
class SchemeInfo:
    """What the scheme is and which corpus gated this build."""

    scheme: str
    spec: str
    corpus: str
    corpus_digest: str


@dataclass(frozen=True, init=False)
class Vector:
    """A golden test vector: canonical bytes with their length and digest.

    Made only by :func:`vector` (from any input) or
    :func:`vector_of_canonical` (from bytes that must already be canonical),
    so it always holds canonical bytes.
    """

    canonical: bytes
    digest: str

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("make a Vector with canonprims.vector or canonprims.vector_of_canonical")

    @classmethod
    def _of(cls, canonical: bytes) -> "Vector":
        v = object.__new__(cls)
        object.__setattr__(v, "canonical", canonical)
        object.__setattr__(v, "digest", _sha256(canonical))
        return v

    @property
    def byte_length(self) -> int:
        return len(self.canonical)

    @property
    def scheme(self) -> str:
        return _SCHEME

    def to_json(self) -> bytes:
        """The vector as one canonical JSON object, with no trailing newline:
        ``{"byte_length":N,"canonical":"...","digest":"sha256:...","scheme":"jcs/rfc8785"}``."""
        text = _jcs.quote(self.canonical.decode("utf-8"))
        return (
            f'{{"byte_length":{len(self.canonical)},"canonical":{text},'
            f'"digest":"{self.digest}","scheme":"{_SCHEME}"}}'
        ).encode("utf-8")


def _bytes(data: Input, cap: Optional[int] = None) -> bytes:
    """The input's bytes. With ``cap`` (the call's ``max_bytes``), an input
    longer than ``cap`` is refused as ``too_large`` before anything is copied
    or encoded: a buffer by its byte length, a ``str`` by its length (its
    UTF-8 form is never shorter). ``bytes`` is used as it is, not copied."""
    if isinstance(data, str):
        if cap is not None and len(data) > cap:
            raise Refusal("too_large", cap)
        return data.encode("utf-8")
    if type(data) is bytes:
        if cap is not None and len(data) > cap:
            raise Refusal("too_large", cap)
        return data
    try:
        view = memoryview(data)
    except TypeError:
        raise TypeError(f"input must be bytes-like or str, not {type(data).__name__}") from None
    with view:
        if cap is not None and view.nbytes > cap:
            raise Refusal("too_large", cap)
        return view.tobytes()


def _prefix(data: Input, n: int) -> bytes:
    """At most the first ``n`` bytes of the input, converting no more than
    that: an NDJSON reader never looks past ``max_bytes + 1`` bytes (a line
    that ends beyond ``max_bytes`` is ``too_large`` whatever follows), so the
    tail of a longer input is neither copied nor encoded."""
    if isinstance(data, str):
        # Each code point is at least one UTF-8 byte: the first n code points
        # cover the first n bytes.
        return data[:n].encode("utf-8")[:n]
    if type(data) is bytes:
        return data if len(data) <= n else data[:n]
    try:
        view = memoryview(data)
    except TypeError:
        raise TypeError(f"input must be bytes-like or str, not {type(data).__name__}") from None
    with view:
        if view.nbytes <= n:
            return view.tobytes()
        out = bytearray()
        _take(view, n, out)
        return bytes(out)


def _take(view: memoryview, budget: int, out: bytearray) -> None:
    """Append the first ``budget`` bytes of ``view`` (C order) to ``out``.

    Whole leading rows (along the first dimension) or items are copied while
    they fit, so at most ``budget`` bytes; the remainder comes from the next
    row or item. That row or item is cut at the byte level when it is
    C-contiguous and of a native format. Otherwise (a row that is itself
    strided, or an item of a structured format) Python cannot address part of
    it, and that one row or item is copied whole, which can be most of the
    input (a strided view of shape [1, N]). That is the documented contract of
    the NDJSON helpers: the copy is bounded for str (by characters) and for
    C-contiguous buffers (by bytes), and a non-contiguous buffer may be copied
    in full."""
    if budget <= 0 or view.nbytes == 0:
        return
    if view.ndim == 0:
        try:
            with view.cast("B") as flat:
                out += flat[:budget]
            return
        except TypeError:
            out += view.tobytes()[:budget]
            return
    unit = view.nbytes // view.shape[0]  # bytes per row (or per item, in 1-D)
    whole = min(budget // unit, view.shape[0])
    if whole:
        with view[:whole] as lead:
            out += lead.tobytes()
        budget -= whole * unit
    if budget <= 0 or whole >= view.shape[0]:
        return
    with view[whole : whole + 1] as part:
        if part.c_contiguous:
            try:
                with part.cast("B") as flat:
                    out += flat[:budget]
                return
            except TypeError:
                pass
        out += part.tobytes()[:budget]

def _limits(limits: Limits) -> tuple[int, int, int, int]:
    if not isinstance(limits, Limits):
        raise TypeError(f"limits must be canonprims.Limits, not {type(limits).__name__}")
    return limits._args()


def _head(head: Optional[int]) -> Optional[int]:
    if head is None:
        return None
    if type(head) is not int:
        raise TypeError(f"head must be an int or None, got {head!r}")
    if head < 1:
        raise ValueError(f"head must be at least 1, got {head}")
    return head


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def canonicalize(data: Input, limits: Limits) -> bytes:
    """Return the RFC 8785 canonical form of a strict I-JSON text."""
    args = _limits(limits)
    raw = _bytes(data, args[0])
    try:
        return _jcs.canonicalize(raw, *args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def check(data: Input, limits: Limits) -> None:
    """Return if the input is already canonical; raise :class:`Refusal` if not.

    An input in the domain but not byte-identical to its canonical form is
    refused with ``not_canonical`` at the first differing byte.
    """
    args = _limits(limits)
    raw = _bytes(data, args[0])
    try:
        _compose.check(raw, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def digest(data: Input, limits: Limits, alg: str = "sha256") -> str:
    """Hash the canonical form, written ``<alg>:<lowercase hex>``.

    The only algorithm is ``sha256``; any other is a ``ValueError`` (not a
    :class:`Refusal`: it is about the call, not the input).
    """
    args = _limits(limits)
    if not isinstance(alg, str):
        raise TypeError(f"alg must be a str, not {type(alg).__name__}")
    if alg != "sha256":
        raise ValueError(f"unknown_algorithm: {alg!r}")
    raw = _bytes(data, args[0])
    try:
        return _sha256(_jcs.canonicalize(raw, *args))
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def scheme_info() -> SchemeInfo:
    """The scheme, its specification, and the corpus this build was gated on."""
    return SchemeInfo(_SCHEME, "RFC 8785", "canonical-json/v0", _CORPUS_DIGEST)


def vector(data: Input, limits: Limits) -> Vector:
    """Canonicalize the input and describe the result (refusals as
    :func:`canonicalize`)."""
    return Vector._of(canonicalize(data, limits))


def vector_of_canonical(data: Input, limits: Limits) -> Vector:
    """Wrap bytes that must already be canonical (refusals as :func:`check`,
    ``not_canonical`` included)."""
    args = _limits(limits)
    raw = _bytes(data, args[0])
    try:
        _compose.check(raw, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None
    return Vector._of(raw)


def ndjson_elements(data: Input, limits: Limits, head: Optional[int] = None) -> list[bytes]:
    """The canonical bytes of each line of a strict NDJSON prefix.

    Every line from the start of the input, or exactly the first ``head``
    (at least 1). Each selected line must end with LF (not CR LF) and hold one
    JSON text, canonicalized one level shallower; together they must fit in
    ``max_bytes``, and bytes after them are never examined. Framing defects,
    too few lines and empty input are ``invalid_json``; offsets are into the
    input.

    Only the first ``max_bytes + 1`` bytes are read. For ``bytes``,
    ``bytearray``, ``mmap`` and any other C-contiguous buffer, no more than that
    is copied. For a ``str``, at most ``max_bytes + 1`` characters are encoded
    (up to four UTF-8 bytes each) before the cut. A non-contiguous buffer (a
    strided or indirect view) may be copied in full first; pass its bytes
    instead when the input can be large and untrusted.
    """
    args = _limits(limits)
    raw = _prefix(data, args[0] + 1)
    n = _head(head)
    try:
        return _compose.ndjson_elements(raw, n, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def canonicalize_ndjson(data: Input, limits: Limits, head: Optional[int] = None) -> bytes:
    """A strict NDJSON prefix (see :func:`ndjson_elements`) as one canonical
    array, lines in input order."""
    return _compose.join(ndjson_elements(data, limits, head))


def sort_canonical_set(data: Input, limits: Limits) -> bytes:
    """The input, which must be an array, as a canonical set: its elements
    sorted by their canonical bytes (unsigned, byte by byte) with no two equal.

    A non-array is ``not_an_array``; a repeated element (including elements
    that differ only in member order, escaping or number spelling) is
    ``duplicate_set_element``.
    """
    args = _limits(limits)
    raw = _bytes(data, args[0])
    try:
        return _compose.sort_canonical_set(raw, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def check_canonical_set(data: Input, limits: Limits) -> None:
    """Return if the input is byte-identical to its canonical set; otherwise
    raise the canonical-set refusal, or ``not_canonical`` at the first
    differing byte."""
    args = _limits(limits)
    raw = _bytes(data, args[0])
    try:
        _compose.check_canonical_set(raw, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None


def assemble_canonical_set(elements: Iterable[Input], limits: Limits) -> bytes:
    """The canonical set of elements that must each already be canonical one
    level shallower (checked in order, with :func:`check`'s refusals).

    The elements are the input: before each is examined, the array they make
    so far (brackets, elements and commas) must fit in ``max_bytes``.
    """
    args = _limits(limits)
    # Lazily: each element is converted (bounded by max_bytes) only after the
    # previous one has been checked, so an earlier refusal wins and an
    # unbounded iterable is never drained.
    parts = (_bytes(e, args[0]) for e in elements)
    try:
        return _compose.assemble_canonical_set(parts, args)
    except _Stop as s:
        raise Refusal(s.code, s.at) from None
