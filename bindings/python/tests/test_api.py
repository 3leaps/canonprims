# SPDX-License-Identifier: MIT OR Apache-2.0
"""The Python surface: types, the str convenience, limits and refusals."""

import array
import mmap
import tempfile
import tracemalloc
import unittest

import canonprims
from canonprims import Limits, Refusal

L = Limits()


class Api(unittest.TestCase):
    def test_bytes_and_buffers(self):
        text = b'{"b":1,"a":2}'
        with tempfile.TemporaryFile() as f:
            f.write(text)
            f.flush()
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
                for data in (
                    text,
                    bytearray(text),
                    memoryview(text),
                    memoryview(b"xx" + text)[2:],
                    array.array("B", text),
                    mapped,
                ):
                    self.assertEqual(canonprims.canonicalize(data, L), b'{"a":2,"b":1}')
                    self.assertIsNone(canonprims.check(b'{"a":2,"b":1}', L))
                    self.assertTrue(canonprims.digest(data, L).startswith("sha256:"))

    def test_wide_buffer_is_its_raw_bytes(self):
        # A multi-byte item buffer contributes its bytes in C order, as bytes() would.
        wide = array.array("H", [0x2231])  # b"1\"" on little-endian, b"\"1" on big-endian
        raw = wide.tobytes()
        try:
            want = canonprims.canonicalize(raw, L)
        except Refusal as r:
            with self.assertRaises(Refusal) as cm:
                canonprims.canonicalize(wide, L)
            self.assertEqual(cm.exception.code, r.code)
        else:
            self.assertEqual(canonprims.canonicalize(wide, L), want)

    def test_str_is_utf8_only(self):
        self.assertEqual(canonprims.canonicalize('"é"', L), '"é"'.encode())
        # A lone surrogate cannot be UTF-8; it is not smuggled in as an escape.
        with self.assertRaises(UnicodeEncodeError):
            canonprims.canonicalize('"\ud800"', L)

    def test_other_input_types_are_rejected(self):
        for bad in (None, 1, ["{}"], {"a": 1}):
            with self.assertRaises(TypeError):
                canonprims.canonicalize(bad, L)

    def test_limits_are_required_and_typed(self):
        with self.assertRaises(TypeError):
            canonprims.canonicalize(b"1")  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            canonprims.canonicalize(b"1", {"max_depth": 1})  # type: ignore[arg-type]
        for bad in (1.0, True, False, "1", None):
            with self.assertRaises(TypeError):
                Limits(max_depth=bad)  # type: ignore[arg-type]

    def test_negative_limits_behave_as_zero(self):
        # docs/spec/jcs-rfc8785.md: in a signed limit type, negative behaves as 0.
        cases = (
            ("max_bytes", b"1"),  # too_large at 0
            ("max_depth", b"1"),  # a scalar is fine at 0
            ("max_depth", b"[]"),  # too_deep at 0
            ("max_object_members", b"{}"),  # admitted at 0: no member started
            ("max_object_members", b'{"a":1}'),  # too_large at 0
            ("max_string_bytes", b'""'),  # admitted at 0
            ("max_string_bytes", b'"a"'),  # too_large at 0
        )
        for field, data in cases:
            want = self.outcome(data, Limits(**{field: 0}))
            for value in (-1, -(2**70)):
                with self.subTest(field=field, data=data, value=value):
                    self.assertEqual(self.outcome(data, Limits(**{field: value})), want)
        self.assertEqual(self.outcome(b"{}", Limits(max_object_members=-1)), b"{}")
        self.assertEqual(self.outcome(b"[]", Limits(max_depth=-1)), "too_deep")

    def outcome(self, data, limits):
        try:
            return canonprims.canonicalize(data, limits)
        except Refusal as r:
            return r.code

    def test_huge_limits_behave_as_the_maximum(self):
        self.assertEqual(canonprims.canonicalize(b"[1]", Limits(max_depth=2**70, max_bytes=2**200)), b"[1]")


    def test_defaults(self):
        self.assertEqual(
            (L.max_bytes, L.max_depth, L.max_object_members, L.max_string_bytes),
            (16 * 1024 * 1024, 128, 1024 * 1024, 16 * 1024 * 1024),
        )

    def test_refusal_is_typed(self):
        with self.assertRaises(Refusal) as cm:
            canonprims.canonicalize(b'{"a":1,"a":2}', L)
        self.assertIsInstance(cm.exception, ValueError)
        self.assertEqual(cm.exception.code, "duplicate_member")
        self.assertIn(cm.exception.code, canonprims.CODES)
        self.assertIsInstance(cm.exception.offset, int)
        self.assertEqual(str(cm.exception), f"duplicate_member at byte {cm.exception.offset}")

    def test_limits_refuse(self):
        with self.assertRaises(Refusal) as cm:
            canonprims.canonicalize(b"[[1]]", Limits(max_depth=1))
        self.assertEqual(cm.exception.code, "too_deep")
        with self.assertRaises(Refusal) as cm:
            canonprims.canonicalize(b"12345", Limits(max_bytes=4))
        self.assertEqual(cm.exception.code, "too_large")

    def test_check(self):
        self.assertIsNone(canonprims.check(b'{"a":1}', L))
        with self.assertRaises(Refusal) as cm:
            canonprims.check(b'{ "a":1}', L)
        self.assertEqual(cm.exception.code, "not_canonical")

    def test_digest(self):
        self.assertEqual(
            canonprims.digest(b"1", L),
            "sha256:6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b",
        )
        with self.assertRaises(ValueError) as cm:
            canonprims.digest(b"1", L, "md5")
        self.assertNotIsInstance(cm.exception, Refusal)

    def test_scheme_info(self):
        info = canonprims.scheme_info()
        self.assertEqual((info.scheme, info.spec, info.corpus), ("jcs/rfc8785", "RFC 8785", "canonical-json/v0"))
        self.assertTrue(info.corpus_digest.startswith("sha256:"))

    def test_utf16_member_order(self):
        # RFC 8785 3.2.3: UTF-16 code units, not code points. U+10000 is the
        # surrogate pair D800 DC00, which sorts before U+E000.
        out = canonprims.canonicalize(rb'{"\ue000":1,"\ud800\udc00":2,"a":3}', L)
        self.assertEqual(out, '{"a":3,"\U00010000":2,"\ue000":1}'.encode("utf-8"))
        # Raw UTF-8 member names sort the same way; a prefix sorts first.
        raw = '{"\ue000":1,"\U00010000":2,"ab":3,"a":4}'.encode("utf-8")
        self.assertEqual(canonprims.canonicalize(raw, L), '{"a":4,"ab":3,"\U00010000":2,"\ue000":1}'.encode("utf-8"))

    def test_byte_order_mark_is_refused(self):
        for data in (b"\xef\xbb\xbf1", b"\xef\xbb\xbf{}"):
            with self.assertRaises(Refusal) as cm:
                canonprims.canonicalize(data, L)
            self.assertEqual((cm.exception.code, cm.exception.offset), ("invalid_json", 0))

    def test_numbers(self):
        cases = {
            b"1e21": b"1e+21",
            b"1e20": b"100000000000000000000",
            b"0.000001": b"0.000001",
            b"1e-7": b"1e-7",
            b"-0": b"0",
            b"-0.0e-0": b"0",
            b"5e-324": b"5e-324",
            b"1.7976931348623157e308": b"1.7976931348623157e+308",
            b"0.30000000000000004": b"0.30000000000000004",
            b"9007199254740993.0": b"9007199254740992",
            b"18446744073709551616": b"18446744073709552000",
            b"18446744073709552000": b"18446744073709552000",
            b"1E+2": b"100",
            b"123e-20": b"1.23e-18",
        }
        for data, want in cases.items():
            with self.subTest(data=data):
                self.assertEqual(canonprims.canonicalize(data, L), want)
        refused = {
            b"9007199254740993": "integer_outside_binary64",
            b"18446744073709551615": "integer_outside_binary64",
            b"1" * 310: "integer_outside_binary64",
            b"1" + b"0" * 309: "integer_outside_binary64",
            b"1e400": "non_finite_number",
            b"-1e400": "non_finite_number",
            b"1e999.": "non_finite_number",  # classified before the trailing byte
            # A grammar failure inside the token wins over classification.
            b"9007199254740993.": "invalid_json",
            b"9007199254740993e": "invalid_json",
            b"9007199254740993e+": "invalid_json",
            b"9007199254740993.e1": "invalid_json",
            b"01": "invalid_json",
            b"1.": "invalid_json",
            b"1.e5": "invalid_json",
            b"1e": "invalid_json",
            b"1e+": "invalid_json",
            b"-": "invalid_json",
            b".5": "invalid_json",
            b"\xef\xbc\x91": "invalid_json",  # a fullwidth digit is not a digit
        }
        for data, code in refused.items():
            with self.subTest(data=data[:20]):
                self.assertEqual(self.outcome(data, L), code)
        # 2**1000 written out in full is exact, so it is admitted.
        big = str(2**1000).encode()
        self.assertEqual(self.outcome(big, L), canonprims.canonicalize(b"1.0715086071862673e301", L))

    def test_string_limit_and_noncharacter_order(self):
        # A noncharacter is refused before it is appended, the limit after.
        three = Limits(max_string_bytes=3)
        self.assertEqual(self.outcome('"abc\ufdd0"'.encode(), three), "noncharacter")
        self.assertEqual(self.outcome('"abcd\ufdd0"'.encode(), three), "too_large")
        self.assertEqual(self.outcome(b'"abc\\ufdd0"', three), "noncharacter")
        self.assertEqual(self.outcome(b'"abcd\\ufdd0"', three), "too_large")
        self.assertEqual(self.outcome('"\u00e9\u00e9"'.encode(), three), "too_large")
        self.assertEqual(self.outcome('"\u00e9a"'.encode(), three), '"\u00e9a"'.encode())
        for cp in (0xFDD0, 0xFDEF, 0xFFFE, 0xFFFF, 0x1FFFE, 0x10FFFF):
            with self.subTest(cp=hex(cp)):
                self.assertEqual(self.outcome(('"' + chr(cp) + '"').encode(), L), "noncharacter")

    def test_deep_nesting_does_not_use_the_call_stack(self):
        depth = 100_000
        deep = b"[" * depth + b"]" * depth
        self.assertEqual(canonprims.canonicalize(deep, Limits(max_depth=depth)), deep)
        self.assertEqual(self.outcome(deep, Limits(max_depth=depth - 1)), "too_deep")
        objects = b'{"a":' * depth + b"1" + b"}" * depth
        self.assertEqual(canonprims.canonicalize(objects, Limits(max_depth=depth)), objects)

    def test_large_inputs_are_fast(self):
        # Sanity bounds, far above the expected time, against a per-byte
        # Python loop sneaking back in.
        import time

        text = b'"' + b"abcdefg\\\\" * (1_600_000) + b'"'
        numbers = b"[" + b",".join(b"%d.5e3" % i for i in range(400_000)) + b"]"
        for data in (text, numbers):
            start = time.perf_counter()
            canonprims.canonicalize(data, L)
            self.assertLess(time.perf_counter() - start, 20.0)

    def test_set_codes(self):
        self.assertEqual(canonprims.SET_CODES, ("not_an_array", "duplicate_set_element"))
        self.assertFalse(set(canonprims.SET_CODES) & set(canonprims.CODES))

    def test_internal_exception_does_not_escape(self):
        with self.assertRaises(Refusal) as caught:
            canonprims.canonicalize(b"[", L)
        r = caught.exception
        self.assertEqual(r.code, "invalid_json")
        self.assertIsNone(r.__cause__)
        self.assertTrue(r.__suppress_context__)

    def test_oversized_input_refused_before_copy(self):
        # too_large comes from the length alone: no copy of the rejected
        # buffer, and a str is refused before it is encoded.
        big = bytearray(b"0" * (4 << 20))
        tracemalloc.start()
        try:
            with self.assertRaises(Refusal) as caught:
                canonprims.canonicalize(big, Limits(max_bytes=1))
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual((caught.exception.code, caught.exception.offset), ("too_large", 1))
        self.assertLess(peak, 1 << 20)
        with self.assertRaises(Refusal) as caught:
            canonprims.canonicalize("0" * 10, Limits(max_bytes=9))
        self.assertEqual(caught.exception.code, "too_large")

    def test_digest_alg_type(self):
        with self.assertRaises(TypeError):
            canonprims.digest(b"1", L, None)
        with self.assertRaises(ValueError):
            canonprims.digest(b"1", L, "sha512")

    def test_assemble_is_lazy_and_ordered(self):
        pulled = []

        def elements(items):
            for item in items:
                pulled.append(item)
                yield item
            raise AssertionError("iterable advanced past the refusal")

        # The first element is refused before the second is requested.
        with self.assertRaises(Refusal) as caught:
            canonprims.assemble_canonical_set(elements([b"[", b"1"]), L)
        self.assertEqual(caught.exception.code, "invalid_json")
        self.assertEqual(pulled, [b"["])
        # max_bytes: "[0]" fits in 3, the second element does not; nothing
        # after it is requested, however many follow.
        pulled.clear()

        def zeros():
            while True:
                pulled.append(b"0")
                yield b"0"

        with self.assertRaises(Refusal) as caught:
            canonprims.assemble_canonical_set(zeros(), Limits(max_bytes=3))
        self.assertEqual(caught.exception.code, "too_large")
        self.assertEqual(len(pulled), 2)
        # An earlier refusal wins over a later element that cannot be converted.
        with self.assertRaises(Refusal) as caught:
            canonprims.assemble_canonical_set(iter([b"?", "\ud800"]), L)
        self.assertEqual(caught.exception.code, "invalid_json")


    def test_ndjson_reads_only_a_bounded_prefix(self):
        # Equivalence: with any tail after max_bytes + 1, the public API gives
        # exactly what the full-input scan gives (same lines or same refusal),
        # and the tail is never copied or encoded.
        from canonprims import _compose
        from canonprims._jcs import Stop

        def full(raw, head, lim):
            try:
                return ("ok", _compose.join(_compose.ndjson_elements(raw, head, lim._args())))
            except Stop as stop:
                return (stop.code, None)

        def public(data, head, lim):
            try:
                return ("ok", canonprims.canonicalize_ndjson(data, lim, head))
            except Refusal as r:
                return (r.code, None)

        cores = [b"", b"1\n", b"1\n2\n", b"12\n3\n", b"[1]\n", b"1\r\n", b" \n1\n", b"1", b"\n", b"1\n22\n333\n"]
        tails = [b"", b"x", b"4\n", b"\n" * 3, b"9" * 5000]
        for core in cores:
            for tail in tails:
                raw = core + tail
                for m in range(0, 12):
                    lim = Limits(max_bytes=m)
                    for head in (None, 1, 2, 3):
                        for data in (raw, bytearray(raw), memoryview(raw), raw.decode("latin-1")):
                            if isinstance(data, str) and not raw.isascii():
                                continue
                            self.assertEqual(public(data, head, lim), full(raw, head, lim), (raw[:20], m, head, type(data)))
        # Strided (non-contiguous) views: same result as the scan of their bytes.
        for raw in (b"1\n2\n33\n", b"1\r\n2\n", b"12\n" + b"9" * 50):
            backing = bytearray(len(raw) * 2)
            backing[::2] = raw
            strided = memoryview(backing)[::2]
            for m in range(0, 8):
                for head in (None, 1, 2):
                    lim = Limits(max_bytes=m)
                    self.assertEqual(public(strided, head, lim), full(raw, head, lim), (raw, m, head))
        big = bytearray(b"0\n" + b"x" * (8 << 20))
        big_text = "0\n" + "x" * (8 << 20)
        big_strided = memoryview(bytearray(b"0x\nx" + b"xx" * (8 << 20)))[::2]
        tracemalloc.start()
        try:
            self.assertEqual(canonprims.canonicalize_ndjson(big, Limits(max_bytes=2), 1), b"[0]")
            self.assertEqual(canonprims.canonicalize_ndjson(big_text, Limits(max_bytes=2), 1), b"[0]")
            self.assertEqual(canonprims.canonicalize_ndjson(big_strided, Limits(max_bytes=2), 1), b"[0]")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1 << 20)


    def test_prefix_of_any_buffer_shape(self):
        # The bounded prefix equals the first n bytes of the buffer for every
        # shape, stride and format, and a strided view with large contiguous
        # native rows is copied only up to the prefix.
        import ctypes

        from canonprims import _prefix

        class Item(ctypes.Structure):
            _fields_ = [("a", ctypes.c_char * 7), ("b", ctypes.c_uint32)]

        raw = bytes(range(256)) * 40
        m = memoryview(bytearray(raw))
        views = [m, m[::2], m[::-3], m[1::5], memoryview(bytearray(0))]
        for fmt, size in (("H", 2), ("I", 4), ("Q", 8)):
            c = m[: (len(m) // size) * size].cast(fmt)
            d = memoryview(bytearray(c.tobytes())).cast(fmt, shape=[4, len(c) // 4])
            views += [c, c[::2], c[::-1], d, d[::2], d[::-1]]
        items = (Item * 50)()
        for i in range(50):
            items[i].a = bytes([i]) * 7
            items[i].b = i
        s = memoryview(items)
        views += [s, s[::2], s[::-1]]
        for v in views:
            ref = v.tobytes()
            for n in sorted({1, 2, 3, 5, 7, 8, 9, 11, 12, 13, 16, 25, 33, 100, 1000, max(len(ref) - 1, 1), len(ref), len(ref) + 1}):
                self.assertEqual(_prefix(v, n), ref[:n], (v.format, v.shape, v.strides, n))
        row = 8 << 20
        wide = memoryview(bytearray(b"0\n" + b"x" * (4 * row - 2))).cast("B", shape=[4, row])[::2]
        tracemalloc.start()
        try:
            self.assertEqual(canonprims.canonicalize_ndjson(wide, Limits(max_bytes=2), 1), b"[0]")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1 << 20)
        # A zero-dimensional buffer of a native-castable item is read in part too.

        class Big(ctypes.Structure):
            _fields_ = [("payload", ctypes.c_char * (8 << 20))]

        scalar = Big()
        scalar.payload = b"0\n"
        sv = memoryview(scalar)
        self.assertEqual(sv.ndim, 0)
        tracemalloc.start()
        try:
            self.assertEqual(canonprims.canonicalize_ndjson(sv, Limits(max_bytes=2), 1), b"[0]")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 1 << 20)


if __name__ == "__main__":
    unittest.main()
