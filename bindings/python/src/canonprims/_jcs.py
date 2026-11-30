# SPDX-License-Identifier: MIT OR Apache-2.0
"""The jcs/rfc8785 scheme in pure Python (docs/spec/jcs-rfc8785.md).

A port of the Go twin (canon/parse.go, canon/number.go). The input is
decoded as strict UTF-8 in one call, then parsed left to right with an
explicit container stack (never the call stack) and compiled patterns for
whitespace, string runs and number tokens. Output is collected as text
fragments; an object whose members arrive out of order re-emits its member
fragments in UTF-16 code-unit order when it closes.

Positions inside the parser are indices into the decoded text. A refusal
carries the index; the public layer converts it to a byte offset.
"""

from __future__ import annotations

import re

DEFAULT_MAX_BYTES = 16 << 20
DEFAULT_MAX_DEPTH = 128
DEFAULT_MAX_OBJECT_MEMBERS = 1 << 20
DEFAULT_MAX_STRING_BYTES = 16 << 20

# The largest finite binary64 has 309 decimal digits: any longer integer
# token is outside binary64, refused before it is converted.
_MAX_INT_DIGITS = 309

_WS = re.compile(r"[ \t\n\r]*")
# A run of string data that needs no decoding: no quote, backslash or C0
# control character.
_RUN = re.compile(r'[^"\\\x00-\x1f]*')
_HEX4 = re.compile(r"[0-9A-Fa-f]{4}")
_NUMBER = re.compile(r"-?(?P<int>0|[1-9][0-9]*)(?P<frac>\.[0-9]+)?(?P<exp>[eE][+-]?[0-9]+)?")
_DIGITS = frozenset("0123456789")
# U+FDD0..U+FDEF and every code point ending in FFFE or FFFF (RFC 7493 2.1).
_NONCHAR = re.compile(
    "[\ufdd0-\ufdef" + "".join(chr(plane << 16 | 0xFFFE) + chr(plane << 16 | 0xFFFF) for plane in range(17)) + "]"
)
# What ECMAScript JSON.stringify escapes (RFC 8785 3.2.2.2).
_ESCAPE = re.compile(r'["\\\x00-\x1f]')
_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}
for _c in range(0x20):
    _ESCAPES.setdefault(chr(_c), f"\\u{_c:04x}")
del _c
_SIMPLE = {'"': 0x22, "\\": 0x5C, "/": 0x2F, "b": 0x08, "f": 0x0C, "n": 0x0A, "r": 0x0D, "t": 0x09}


class Stop(Exception):
    """Internal refusal: ``at`` is an index into the decoded text, or a byte
    offset when ``in_bytes`` is set."""

    def __init__(self, code: str, at: int, in_bytes: bool = False) -> None:
        super().__init__(code, at)
        self.code = code
        self.at = at
        self.in_bytes = in_bytes


def is_noncharacter(cp: int) -> bool:
    return 0xFDD0 <= cp <= 0xFDEF or cp & 0xFFFE == 0xFFFE


def quote(text: str) -> str:
    """Serialize decoded string data as ECMAScript JSON.stringify does."""
    if _ESCAPE.search(text) is None:
        return '"' + text + '"'
    return '"' + _ESCAPE.sub(lambda m: _ESCAPES[m.group()], text) + '"'


def _utf8_len(cp: int) -> int:
    return 1 if cp < 0x80 else 2 if cp < 0x800 else 3 if cp < 0x10000 else 4


def format_number(f: float) -> str:
    """A finite binary64 as ECMAScript Number::toString (RFC 8785 3.2.2.3).

    The digits are the shortest that round-trip (Python's repr), placed by
    the ECMAScript rules, not by repr's own exponent thresholds.
    """
    if f == 0:
        return "0"  # covers -0
    sign = ""
    if f < 0:
        sign = "-"
        f = -f
    r = repr(f)
    exp = 0
    if "e" in r:
        r, e = r.split("e")
        exp = int(e)
    if "." in r:
        whole, frac = r.split(".")
    else:
        whole, frac = r, ""
    digits = whole + frac
    n = len(whole) + exp  # value = 0.digits * 10**n
    stripped = digits.lstrip("0")
    n -= len(digits) - len(stripped)
    digits = stripped.rstrip("0")
    k = len(digits)
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * -n + digits
    mantissa = digits[0] + ("." + digits[1:] if k > 1 else "")
    return f"{sign}{mantissa}e{'+' if n - 1 >= 0 else ''}{n - 1}"


class _Object:
    __slots__ = ("keys", "spans", "sorted", "seen")

    def __init__(self) -> None:
        self.keys: list[bytes] = []  # member names as UTF-16BE, input order
        self.spans: list[list[int]] = []  # fragment spans of "name":value
        self.sorted = True  # names so far strictly ascending
        self.seen: set[str] = set()


class _Parser:
    __slots__ = ("s", "n", "pos", "max_depth", "max_members", "max_string", "out", "stack")

    def __init__(self, s: str, max_depth: int, max_members: int, max_string: int) -> None:
        self.s = s
        self.n = len(s)
        self.pos = 0
        self.max_depth = max_depth
        self.max_members = max_members
        self.max_string = max_string
        self.out: list[str] = []
        # One entry per open container: an _Object, or None for an array.
        self.stack: list[_Object | None] = []

    def run(self) -> str:
        s, n, out, stack = self.s, self.n, self.out, self.stack
        ws = _WS.match
        self.pos = ws(s, 0).end()
        need_value = True
        while True:
            if need_value:
                pos = self.pos
                if pos >= n:
                    raise Stop("invalid_json", pos)
                c = s[pos]
                if c == "{" or c == "[":
                    if len(stack) >= self.max_depth:
                        raise Stop("too_deep", pos)
                    pos = ws(s, pos + 1).end()
                    self.pos = pos
                    if c == "{":
                        if pos < n and s[pos] == "}":
                            self.pos = pos + 1
                            out.append("{}")
                            need_value = False
                            continue
                        out.append("{")
                        obj = _Object()
                        stack.append(obj)
                        self._member(obj)
                    else:
                        if pos < n and s[pos] == "]":
                            self.pos = pos + 1
                            out.append("[]")
                            need_value = False
                            continue
                        stack.append(None)
                        out.append("[")
                    continue
                if c == '"':
                    out.append(quote(self._string()))
                elif c == "t":
                    self._literal("true")
                elif c == "f":
                    self._literal("false")
                elif c == "n":
                    self._literal("null")
                elif c == "-" or c in _DIGITS:
                    self._number()
                else:
                    raise Stop("invalid_json", pos)
                need_value = False
                continue

            # A value has just been completed.
            if not stack:
                pos = ws(s, self.pos).end()
                if pos != n:
                    raise Stop("invalid_json", pos)
                return "".join(out)
            top = stack[-1]
            if top is not None:
                top.spans[-1][1] = len(out)
            pos = ws(s, self.pos).end()
            self.pos = pos
            if pos >= n:
                raise Stop("invalid_json", pos)
            c = s[pos]
            if c == ",":
                self.pos = ws(s, pos + 1).end()
                if top is not None:
                    self._member(top)
                else:
                    out.append(",")
                need_value = True
            elif c == "}" and top is not None:
                self.pos = pos + 1
                self._close_object(top)
            elif c == "]" and top is None:
                self.pos = pos + 1
                out.append("]")
                stack.pop()
            else:
                raise Stop("invalid_json", pos)

    def _member(self, top: _Object) -> None:
        """One member's name and colon, in the spec's order of steps; leaves
        the parser at the start of the value."""
        s, n, pos = self.s, self.n, self.pos
        if pos >= n or s[pos] != '"':
            raise Stop("invalid_json", pos)
        if len(top.keys) >= self.max_members:
            raise Stop("too_large", pos)
        at = pos
        name = self._string()
        if name in top.seen:
            raise Stop("duplicate_member", at)
        top.seen.add(name)
        pos = _WS.match(s, self.pos).end()
        if pos >= n or s[pos] != ":":
            raise Stop("invalid_json", pos)
        self.pos = _WS.match(s, pos + 1).end()
        key = name.encode("utf-16-be")
        out = self.out
        if top.keys:
            out.append(",")
            if top.sorted and not top.keys[-1] < key:
                top.sorted = False
        start = len(out)
        out.append(quote(name))
        out.append(":")
        top.keys.append(key)
        top.spans.append([start, len(out)])

    def _close_object(self, top: _Object) -> None:
        """Finish the innermost object, re-emitting its members in UTF-16
        code-unit order when the input did not have them in order."""
        out = self.out
        if not top.sorted:
            base = top.spans[0][0]
            segment = out[base:]
            keys, spans = top.keys, top.spans
            ordered: list[str] = []
            for i, k in enumerate(sorted(range(len(keys)), key=keys.__getitem__)):
                if i:
                    ordered.append(",")
                a, b = spans[k]
                ordered.extend(segment[a - base : b - base])
            # The same number of fragments: enclosing spans stay valid.
            out[base:] = ordered
        out.append("}")
        self.stack.pop()

    def _literal(self, word: str) -> None:
        if not self.s.startswith(word, self.pos):
            raise Stop("invalid_json", self.pos)
        self.pos += len(word)
        self.out.append(word)

    def _overflow(self, chunk: str, room: int) -> int:
        """The index in chunk of the code point whose UTF-8 bytes take the
        running total past room."""
        total = 0
        for i, ch in enumerate(chunk):
            total += _utf8_len(ord(ch))
            if total > room:
                return i
        raise AssertionError("no overflow in chunk")

    def _string(self) -> str:
        """Decode the string whose opening quote is at self.pos."""
        s, n, limit = self.s, self.n, self.max_string
        pos = self.pos + 1
        parts: list[str] = []
        size = 0  # decoded UTF-8 bytes so far
        while True:
            end = _RUN.match(s, pos).end()
            if end > pos:
                chunk = s[pos:end]
                bad = _NONCHAR.search(chunk)
                width = end - pos if chunk.isascii() else len(chunk.encode("utf-8"))
                if size + width > limit:
                    # Code point by code point: a noncharacter is refused
                    # before it is appended, the limit after.
                    over = self._overflow(chunk, limit - size)
                    if bad is not None and bad.start() <= over:
                        raise Stop("noncharacter", pos + bad.start())
                    raise Stop("too_large", pos + over)
                if bad is not None:
                    raise Stop("noncharacter", pos + bad.start())
                parts.append(chunk)
                size += width
                pos = end
            if pos >= n:
                raise Stop("invalid_json", pos)
            c = s[pos]
            if c == '"':
                self.pos = pos + 1
                return "".join(parts)
            if c != "\\":
                raise Stop("invalid_json", pos)  # a C0 control character
            at = pos
            pos += 1
            if pos >= n:
                raise Stop("invalid_json", pos)
            e = s[pos]
            pos += 1
            cp = _SIMPLE.get(e)
            if cp is None:
                if e != "u" or _HEX4.match(s, pos) is None:
                    raise Stop("invalid_json", at)
                u = int(s[pos : pos + 4], 16)
                pos += 4
                if 0xDC00 <= u <= 0xDFFF:
                    raise Stop("lone_surrogate", at)
                if 0xD800 <= u <= 0xDBFF:
                    if s[pos : pos + 2] != "\\u":
                        raise Stop("lone_surrogate", at)
                    pos += 2
                    if _HEX4.match(s, pos) is None:
                        raise Stop("invalid_json", pos - 2)
                    lo = int(s[pos : pos + 4], 16)
                    pos += 4
                    if not 0xDC00 <= lo <= 0xDFFF:
                        raise Stop("lone_surrogate", at)
                    cp = 0x10000 + ((u - 0xD800) << 10) + (lo - 0xDC00)
                else:
                    cp = u
            if is_noncharacter(cp):
                raise Stop("noncharacter", at)
            parts.append(chr(cp))
            size += _utf8_len(cp)
            if size > limit:
                raise Stop("too_large", at)

    def _number(self) -> None:
        """Scan the longest prefix matching the number grammar, classify it,
        and append its canonical form."""
        s, n, start = self.s, self.n, self.pos
        m = _NUMBER.match(s, start)
        if m is None:  # "-" without a digit
            raise Stop("invalid_json", start + 1)
        int_end = m.end("int")
        if m.group("int") == "0" and int_end < n and s[int_end] in _DIGITS:
            raise Stop("invalid_json", int_end)  # leading zero
        frac, exp = m.group("frac"), m.group("exp")
        if frac is None and int_end < n and s[int_end] == ".":
            raise Stop("invalid_json", int_end + 1)  # "1." or "1.e5"
        frac_end = m.end("frac") if frac is not None else int_end
        if exp is None and frac_end < n and s[frac_end] in "eE":
            raise Stop("invalid_json", frac_end + 1)  # "1e" or "1e+"
        token = m.group()
        self.pos = m.end()
        if frac is None and exp is None:
            negative = token[0] == "-"
            digits = int_end - start - negative
            if digits > _MAX_INT_DIGITS:
                raise Stop("integer_outside_binary64", start)
            f = float(token)
            if f in (float("inf"), float("-inf")):
                raise Stop("integer_outside_binary64", start)
            text = format_number(f)
            # Admitted when exact, or already the ES6 spelling of its nearest
            # binary64. Every integer below 10**15 < 2**53 is exact.
            if text != token and digits > 15:
                if not f.is_integer() or int(abs(f)) != int(token[negative:]):
                    raise Stop("integer_outside_binary64", start)
            self.out.append(text)
            return
        # float() is correctly rounded (ties to even); underflow gives 0 or a
        # subnormal and is admitted. Only overflow to infinity is refused.
        f = float(token)
        if f in (float("inf"), float("-inf")):
            raise Stop("non_finite_number", start)
        self.out.append(format_number(f))


def _byte_offset(raw: bytes, s: str, at: int) -> int:
    if len(raw) == len(s):  # ASCII: indices are byte offsets
        return at
    return len(s[:at].encode("utf-8"))


def canonicalize(raw: bytes, max_bytes: int, max_depth: int, max_members: int, max_string: int) -> bytes:
    """Canonical bytes of raw, or Stop with a byte offset. Limits are
    already non-negative."""
    if len(raw) > max_bytes:
        raise Stop("too_large", max_bytes, True)
    try:
        s = raw.decode("utf-8")  # strict: overlongs, surrogates, > U+10FFFF
    except UnicodeDecodeError as e:
        raise Stop("invalid_utf8", e.start, True) from None
    try:
        return _Parser(s, max_depth, max_members, max_string).run().encode("utf-8")
    except Stop as stop:
        if not stop.in_bytes:
            stop.at = _byte_offset(raw, s, stop.at)
            stop.in_bytes = True
        raise
