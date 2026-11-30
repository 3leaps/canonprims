# SPDX-License-Identifier: MIT OR Apache-2.0
"""The composition helpers (docs/spec/jcs-rfc8785.md, "Composition
helpers"). Agreement with Rust on generated input is in
scripts/python-check.sh; these pin the Python surface and the spec's
edge cases."""

import hashlib
import unittest

import canonprims
from canonprims import Limits, Refusal

L = Limits()


class Compose(unittest.TestCase):
    def refused(self, fn, *args):
        with self.assertRaises(Refusal) as cm:
            fn(*args)
        return cm.exception.code

    def test_vector(self):
        v = canonprims.vector(b'{"b":1,"a":"x"}', L)
        self.assertEqual(v.canonical, b'{"a":"x","b":1}')
        self.assertEqual(v.byte_length, 15)
        self.assertEqual(v.scheme, "jcs/rfc8785")
        self.assertEqual(v.digest, "sha256:" + hashlib.sha256(v.canonical).hexdigest())
        self.assertEqual(
            v.to_json(),
            b'{"byte_length":15,"canonical":"{\\"a\\":\\"x\\",\\"b\\":1}","digest":"'
            + v.digest.encode()
            + b'","scheme":"jcs/rfc8785"}',
        )
        # The vector's JSON is itself canonical.
        self.assertIsNone(canonprims.check(v.to_json(), L))
        self.assertEqual(self.refused(canonprims.vector, b"[", L), "invalid_json")

    def test_vector_of_canonical(self):
        self.assertEqual(canonprims.vector_of_canonical(b"[1]", L), canonprims.vector(b" [1] ", L))
        self.assertEqual(self.refused(canonprims.vector_of_canonical, b" [1]", L), "not_canonical")
        self.assertEqual(self.refused(canonprims.vector_of_canonical, b"[1,]", L), "invalid_json")

    def test_vector_is_made_only_by_the_helpers(self):
        with self.assertRaises(TypeError):
            canonprims.Vector(b"[1]", "sha256:00")  # type: ignore[call-arg]

    def test_ndjson(self):
        data = b'{"b":1,"a":2}\n[ 1 ]\n"x"\n'
        self.assertEqual(canonprims.canonicalize_ndjson(data, L), b'[{"a":2,"b":1},[1],"x"]')
        self.assertEqual(canonprims.canonicalize_ndjson(data, L, 2), b'[{"a":2,"b":1},[1]]')
        self.assertEqual(canonprims.ndjson_elements(data, L, 1), [b'{"a":2,"b":1}'])
        # Bytes after the selected lines are never examined.
        self.assertEqual(canonprims.canonicalize_ndjson(b"1\n\xff", L, 1), b"[1]")
        for bad in (b"", b"1", b"1\r\n", b"1\n\n", b" \t\n", b"1\n2"):
            with self.subTest(data=bad):
                self.assertEqual(self.refused(canonprims.canonicalize_ndjson, bad, L), "invalid_json")
        self.assertEqual(self.refused(canonprims.canonicalize_ndjson, b"1\n", L, 2), "invalid_json")
        self.assertEqual(self.refused(canonprims.canonicalize_ndjson, b"1\n", Limits(max_depth=0)), "too_deep")
        # Each line is an element: one level shallower.
        self.assertEqual(self.refused(canonprims.canonicalize_ndjson, b"[1]\n", Limits(max_depth=1)), "too_deep")
        self.assertEqual(self.refused(canonprims.canonicalize_ndjson, b"12\n", Limits(max_bytes=2)), "too_large")
        self.assertEqual(canonprims.canonicalize_ndjson(b"12\n", Limits(max_bytes=3)), b"[12]")
        with self.assertRaises(Refusal) as cm:
            canonprims.canonicalize_ndjson(b"1\n[1,]\n", L)
        self.assertEqual((cm.exception.code, cm.exception.offset), ("invalid_json", 5))

    def test_ndjson_head_is_checked(self):
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                canonprims.canonicalize_ndjson(b"1\n", L, bad)
        for bad in (True, 1.0, "1"):
            with self.assertRaises(TypeError):
                canonprims.canonicalize_ndjson(b"1\n", L, bad)  # type: ignore[arg-type]

    def test_sort_canonical_set(self):
        self.assertEqual(canonprims.sort_canonical_set(b'[3,"a",{"b":1},1]', L), b'["a",1,3,{"b":1}]')
        self.assertEqual(canonprims.sort_canonical_set(b"[]", L), b"[]")
        # Commas and brackets inside strings do not split elements.
        self.assertEqual(canonprims.sort_canonical_set(b'["a,b",[1,2],"]"]', L), b'["]","a,b",[1,2]]')
        self.assertEqual(self.refused(canonprims.sort_canonical_set, b'{"a":1}', L), "not_an_array")
        self.assertEqual(self.refused(canonprims.sort_canonical_set, b"1", L), "not_an_array")
        # Equal after canonicalization: member order and number spelling.
        for dup in (b'[{"a":1,"b":2},{"b":2,"a":1}]', b"[1,1.0]", b'["\\u0041","A"]'):
            with self.subTest(data=dup):
                self.assertEqual(self.refused(canonprims.sort_canonical_set, dup, L), "duplicate_set_element")
        self.assertEqual(self.refused(canonprims.sort_canonical_set, b"[", L), "invalid_json")

    def test_check_canonical_set(self):
        self.assertIsNone(canonprims.check_canonical_set(b'["a",1]', L))
        self.assertEqual(self.refused(canonprims.check_canonical_set, b'[1,"a"]', L), "not_canonical")
        self.assertEqual(self.refused(canonprims.check_canonical_set, b"[1,1]", L), "duplicate_set_element")

    def test_assemble_canonical_set(self):
        self.assertEqual(canonprims.assemble_canonical_set([b"3", "1", bytearray(b'"a"')], L), b'["a",1,3]')
        self.assertEqual(canonprims.assemble_canonical_set([], L), b"[]")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [], Limits(max_bytes=1)), "too_large")
        self.assertEqual(canonprims.assemble_canonical_set([b"1"], Limits(max_bytes=3)), b"[1]")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [b"1", b"2"], Limits(max_bytes=4)), "too_large")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [b" 1"], L), "not_canonical")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [b"[1]"], Limits(max_depth=1)), "too_deep")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [b"1"], Limits(max_depth=0)), "too_deep")
        self.assertEqual(self.refused(canonprims.assemble_canonical_set, [b"1", b"1"], L), "duplicate_set_element")

    def test_limits_are_required(self):
        for fn in (
            canonprims.vector,
            canonprims.vector_of_canonical,
            canonprims.canonicalize_ndjson,
            canonprims.ndjson_elements,
            canonprims.sort_canonical_set,
            canonprims.check_canonical_set,
        ):
            with self.subTest(fn=fn.__name__), self.assertRaises(TypeError):
                fn(b"[1]\n", None)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            canonprims.assemble_canonical_set([b"1"], None)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
