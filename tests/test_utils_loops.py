"""
Tests for the R7 loop conversions in pxdgen.utils.utils:
get_underlying_type and find_namespaces.

Each test pins the expected result directly and also compares it with a
verbatim copy of the pre-R7 recursive implementation (the oracle), so a
divergence shows up both as a wrong value and as a mismatch.  The one
deviation from verbatim is the qemu:U165 fix, applied to both forms: a
constant-array run is spelled outermost dimension first (`[2][3]` for
`int a[2][3]`), where the pre-R7 code reversed it; the oracle keeps the
pre-R7 structure otherwise.

Run from anywhere: python tests/test_utils_loops.py (or tests/run_tests.py,
which also runs these).
"""
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO

import clang.cindex

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from pxdgen.constants import SPACE_KINDS
from pxdgen.utils import utils
from pxdgen.utils.utils import find_namespaces, get_underlying_type, is_cppclass, walk_pointer

__all__ = ["UnderlyingTypeLoop", "FindNamespacesLoop"]

LOOPS_DIR = os.path.join(FIXTURES_DIR, "utils_loops")

K = clang.cindex.CursorKind
T = clang.cindex.TypeKind


# -- oracles: the pre-R7 recursive implementations, verbatim ----------------
# (old_get_underlying_type carries the qemu:U165 run-order fix, see above)

def old_get_underlying_type(ctype):
    if ctype.kind == clang.cindex.TypeKind.POINTER:
        ndim, t = walk_pointer(ctype)
        t, tok = old_get_underlying_type(t)
        return t, tok + ('*' * ndim)
    elif ctype.kind == clang.cindex.TypeKind.LVALUEREFERENCE:
        t, tok = old_get_underlying_type(ctype.get_pointee())
        return t, tok + '&'
    elif ctype.kind == clang.cindex.TypeKind.RVALUEREFERENCE:
        t, tok = old_get_underlying_type(ctype.get_pointee())
        return t, tok + "&&"
    elif ctype.kind in (clang.cindex.TypeKind.INCOMPLETEARRAY, clang.cindex.TypeKind.VARIABLEARRAY):
        t, tok = old_get_underlying_type(ctype.get_array_element_type())
        return t, tok + "[]"
    elif ctype.kind == clang.cindex.TypeKind.CONSTANTARRAY:
        parts = list()

        while ctype.kind == clang.cindex.TypeKind.CONSTANTARRAY:
            parts.append(ctype.get_array_size())
            ctype = ctype.get_array_element_type()

        # qemu:U165: no parts.reverse(); the run is outermost first.
        token = ''

        for t in parts:
            token += f"[{t}]"

        ctype, tok = old_get_underlying_type(ctype)

        return ctype, tok + token

    return ctype, ''


def old_find_namespaces(cursor, valid_headers, recursive, **kwargs):
    def _update(d1, d2):
        for key in d2:
            ns_list = d1.get(key)
            if ns_list is None:
                ns_list = list()
                d1[key] = ns_list
            ns_list += d2[key]

    ret = dict()
    namespaces = list()
    curr_name = kwargs.get("curr_name", '')

    for child in cursor.get_children():
        if child.location.file is None:
            continue
        add_cond = all((
            child.kind == clang.cindex.CursorKind.NAMESPACE or is_cppclass(child),
            recursive or os.path.abspath(child.location.file.name) in valid_headers
        ))
        if child.kind == clang.cindex.CursorKind.NAMESPACE or is_cppclass(child):
            print(f"Namespace: {child.spelling}")
        if add_cond:
            namespaces.append(child)

    for namespace in namespaces:
        _update(ret, old_find_namespaces(namespace, valid_headers, recursive,
                                         curr_name=curr_name + "::" + namespace.spelling))

    if cursor.kind in SPACE_KINDS:
        _update(ret, {curr_name.strip("::"): [cursor]})

    return ret


def parse(name, language):
    path = os.path.join(LOOPS_DIR, name)
    args = ["-x", language, "-I", LOOPS_DIR] + [a for d in EXTRA_INCLUDE for a in ("-I", d)]
    tu = clang.cindex.Index.create().parse(path, args)
    errors = [d.spelling for d in tu.diagnostics if d.severity >= 3]
    if errors:
        raise AssertionError(f"{name}: {errors}")
    return tu


def typedefs(cursor):
    """Every TYPEDEF_DECL under cursor, depth first, by name."""
    out = {}
    for c in cursor.walk_preorder():
        if c.kind == K.TYPEDEF_DECL:
            out[c.spelling] = c
    return out


# -- get_underlying_type -----------------------------------------------------

# typedef name -> (underlying type kind, underlying spelling, token)
C_MATRIX = {
    "t_int": (T.INT, "int", ""),
    "t_p1": (T.INT, "int", "*"),
    "t_p2": (T.INT, "int", "**"),
    "t_p3": (T.INT, "int", "***"),
    "t_cpc": (T.INT, "const int", "**"),
    "t_inc": (T.INT, "int", "[]"),
    "t_c1": (T.INT, "int", "[4]"),
    # A CONSTANTARRAY run is emitted outermost dimension first, as C
    # declares it (qemu:U165); the wrappers around it stay innermost first.
    "t_c23": (T.INT, "int", "[2][3]"),
    "t_c234": (T.INT, "int", "[2][3][4]"),
    "t_ap": (T.INT, "int", "*[4]"),
    "t_ap23": (T.INT, "int", "*[2][3]"),
    "t_pa": (T.INT, "int", "[3]*"),
    "t_ppa": (T.INT, "int", "[3]**"),
    "t_pinc": (T.INT, "int", "*[]*"),
    "t_papa": (T.INT, "int", "[3]*[2]*"),
    "t_fp": (T.FUNCTIONPROTO, "int (int)", "*"),
    # libclang >= 22: no ELABORATED sugar; a typedef or tag stops the walk.
    "t_typedef_ptr": (T.TYPEDEF, "t_p1", "*"),
    "t_typedef_arr": (T.TYPEDEF, "t_c1", "[5]"),
    "t_sp": (T.RECORD, "struct s", "*[2]"),
    "t_v": (T.INT, "int", "[]"),
    "t_vp": (T.INT, "int", "*[]"),
    "t_pv": (T.INT, "int", "[]*"),
    "t_v2": (T.INT, "int", "[2][]"),
    # An array of a VLA is itself variably modified: both levels are "[]".
    "t_2v": (T.INT, "int", "[][]"),
    "t_pvp": (T.INT, "int", "*[]*"),
}

CXX_MATRIX = {
    "t_lref": (T.INT, "int", "&"),
    "t_rref": (T.INT, "int", "&&"),
    "t_plref": (T.INT, "int", "*&"),
    "t_pprref": (T.INT, "int", "**&&"),
    "t_lref_arr": (T.INT, "int", "[5]&"),
    "t_rref_arr": (T.INT, "int", "[2][3]&&"),
    "t_lref_pa": (T.INT, "int", "[3]*&"),
    "t_lref_ap": (T.INT, "int", "*[4]&"),
    "t_lref_inc": (T.INT, "int", "[]&"),
    "t_cplref": (T.INT, "const int", "*&"),
}


class FakeType:
    """A minimal clang Type stand-in: kind, pointee/element, size."""

    def __init__(self, kind, inner=None, size=None):
        self.kind = kind
        self._inner = inner
        self._size = size

    def get_pointee(self):
        return self._inner

    def get_array_element_type(self):
        return self._inner

    def get_array_size(self):
        return self._size


class UnderlyingTypeLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c_tu = parse("types.h", "c")
        cls.cxx_tu = parse("refs.hpp", "c++")

    def check_matrix(self, tu, matrix):
        found = typedefs(tu.cursor)
        self.assertEqual(set(found), set(matrix))
        for name, (kind, spelling, token) in matrix.items():
            with self.subTest(typedef=name):
                utt = found[name].underlying_typedef_type
                ut, tok = get_underlying_type(utt)
                self.assertEqual((ut.kind, ut.spelling, tok), (kind, spelling, token))
                old_ut, old_tok = old_get_underlying_type(utt)
                self.assertEqual(tok, old_tok)
                self.assertEqual(ut, old_ut)

    def test_c_pointers_and_arrays(self):
        self.check_matrix(self.c_tu, C_MATRIX)

    def test_cxx_references(self):
        self.check_matrix(self.cxx_tu, CXX_MATRIX)

    def test_every_declared_type_matches_oracle(self):
        # Beyond the typedef matrix: every typed cursor in both fixtures.
        for tu in (self.c_tu, self.cxx_tu):
            for c in tu.cursor.walk_preorder():
                if c.location.file is None or c.type.kind == T.INVALID:
                    continue
                with self.subTest(cursor=c.spelling, kind=c.kind):
                    new = get_underlying_type(c.type)
                    old = old_get_underlying_type(c.type)
                    self.assertEqual(new[1], old[1])
                    self.assertEqual(new[0], old[0])

    def test_fake_mixed_wrappers(self):
        leaf = FakeType(T.INT)
        # &&( * [7] [] ( * * & leaf ))  built inside out
        t = FakeType(T.LVALUEREFERENCE, leaf)
        t = FakeType(T.POINTER, FakeType(T.POINTER, t))
        t = FakeType(T.INCOMPLETEARRAY, t)
        t = FakeType(T.CONSTANTARRAY, FakeType(T.CONSTANTARRAY, t, 9), 7)
        t = FakeType(T.VARIABLEARRAY, t)
        t = FakeType(T.POINTER, t)
        t = FakeType(T.RVALUEREFERENCE, t)
        ut, tok = get_underlying_type(t)
        self.assertIs(ut, leaf)
        self.assertEqual(tok, "&**[][7][9][]*&&")
        self.assertEqual((ut, tok), old_get_underlying_type(t))

    def test_depth_beyond_recursion_limit(self):
        # The loop does not grow the Python stack; the recursive form
        # raised RecursionError here.
        depth = sys.getrecursionlimit() + 100
        leaf = FakeType(T.INT)
        t = leaf
        for i in range(depth):
            t = FakeType(T.INCOMPLETEARRAY if i % 2 else T.LVALUEREFERENCE, t)
        ut, tok = get_underlying_type(t)
        self.assertIs(ut, leaf)
        self.assertEqual(tok, "&[]" * (depth // 2) + ("&" if depth % 2 else ""))


# -- find_namespaces ---------------------------------------------------------

def describe(result):
    """[(key, [(kind, spelling, header basename), ...]), ...] in dict order."""
    return [(key, [(c.kind, c.spelling, os.path.basename(c.location.file.name)) for c in cursors])
            for key, cursors in result.items()]


MAIN = [
    ("a::b::C::CInner", [(K.CLASS_DECL, "CInner", "main.hpp")]),
    ("a::b::C", [(K.CLASS_DECL, "C", "main.hpp")]),
    ("a::b", [(K.NAMESPACE, "b", "main.hpp"), (K.NAMESPACE, "b", "main.hpp")]),
    ("a::D", [(K.CLASS_DECL, "D", "main.hpp")]),
    ("a::b::E", [(K.CLASS_DECL, "E", "main.hpp")]),
    ("a::TC", [(K.CLASS_TEMPLATE, "TC", "main.hpp")]),
    ("a", [(K.NAMESPACE, "a", "main.hpp")]),
    ("shared::FromMain", [(K.CLASS_DECL, "FromMain", "main.hpp")]),
    ("shared", [(K.NAMESPACE, "shared", "main.hpp")]),
    ("Top::Inner::Innermost", [(K.CLASS_DECL, "Innermost", "main.hpp")]),
    ("Top::Inner", [(K.CLASS_DECL, "Inner", "main.hpp")]),
    ("Top", [(K.CLASS_DECL, "Top", "main.hpp")]),
]

OTHER = [
    ("other::OC", [(K.CLASS_DECL, "OC", "other.hpp")]),
    ("other::deep::DC", [(K.CLASS_DECL, "DC", "other.hpp")]),
    ("other::deep", [(K.NAMESPACE, "deep", "other.hpp")]),
    ("other", [(K.NAMESPACE, "other", "other.hpp")]),
    ("shared::FromOther", [(K.CLASS_DECL, "FromOther", "other.hpp")]),
]

# Only the main header is valid: other.hpp's top-level spaces are filtered.
EXPECTED_VALID = MAIN

# recursive=True keeps other.hpp's spaces; the TU sees them first. The two
# `shared` namespaces share one key, in TU order.
EXPECTED_RECURSIVE = OTHER[:4] + [
    ("shared::FromOther", [(K.CLASS_DECL, "FromOther", "other.hpp")]),
    ("shared", [(K.NAMESPACE, "shared", "other.hpp"), (K.NAMESPACE, "shared", "main.hpp")]),
] + MAIN[:7] + [("shared::FromMain", [(K.CLASS_DECL, "FromMain", "main.hpp")])] + MAIN[9:]

# Every namespace/class child the walk scans is printed, filtered or not,
# in scan order (a level's children before any of their own children).
STDOUT_VALID = [
    "other", "shared",            # TU level, other.hpp (filtered out)
    "a", "shared", "Top",         # TU level, main.hpp
    "b", "D", "b", "TC",          # in a
    "C",                          # in a::b
    "CInner",                     # in a::b::C
    "E",                          # in the reopened a::b
    "FromMain",                   # in shared
    "Inner",                      # in Top
    "Innermost",                  # in Top::Inner
]

STDOUT_RECURSIVE = [
    "other", "shared", "a", "shared", "Top",
    "OC", "deep",                 # in other
    "DC",                         # in other::deep
    "FromOther",                  # in shared (other.hpp)
    "b", "D", "b", "TC", "C", "CInner", "E",
    "FromMain", "Inner", "Innermost",
]


class FindNamespacesLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tu = parse("main.hpp", "c++")
        cls.main = os.path.join(LOOPS_DIR, "main.hpp")

    def run_both(self, cursor, valid, recursive, **kwargs):
        """
        Run the loop with verbose=True against the oracle (which always
        printed) and once more with the default, which must print nothing
        (qemu:U66) and return the same result.
        """
        new_out, old_out, quiet_out = StringIO(), StringIO(), StringIO()
        with redirect_stdout(new_out):
            new = find_namespaces(cursor, valid, recursive, verbose=True, **kwargs)
        with redirect_stdout(old_out):
            old = old_find_namespaces(cursor, valid, recursive, **kwargs)
        with redirect_stdout(quiet_out):
            quiet = find_namespaces(cursor, valid, recursive, **kwargs)
        self.assertEqual(describe(new), describe(old))
        for key in new:
            self.assertEqual(new[key], old[key])
        self.assertEqual(new_out.getvalue(), old_out.getvalue())
        self.assertEqual(describe(quiet), describe(new))
        self.assertEqual(quiet_out.getvalue(), "")
        return new, new_out.getvalue()

    @staticmethod
    def printed(names):
        return "".join(f"Namespace: {n}\n" for n in names)

    def test_valid_headers_filter(self):
        result, out = self.run_both(self.tu.cursor, {self.main}, False)
        self.assertEqual(describe(result), EXPECTED_VALID)
        self.assertEqual(out, self.printed(STDOUT_VALID))

    def test_recursive(self):
        result, out = self.run_both(self.tu.cursor, {self.main}, True)
        self.assertEqual(describe(result), EXPECTED_RECURSIVE)
        self.assertEqual(out, self.printed(STDOUT_RECURSIVE))

    def test_recursive_ignores_valid_headers(self):
        result, _ = self.run_both(self.tu.cursor, set(), True)
        self.assertEqual(describe(result), EXPECTED_RECURSIVE)

    def test_no_valid_headers(self):
        result, out = self.run_both(self.tu.cursor, set(), False)
        self.assertEqual(result, {})
        self.assertEqual(out, self.printed(["other", "shared", "a", "shared", "Top"]))

    def test_self_entry_and_curr_name(self):
        # A SPACE_KINDS root adds itself under curr_name stripped of "::".
        a = next(c for c in self.tu.cursor.get_children() if c.spelling == "a")
        result, _ = self.run_both(a, {self.main}, False)
        self.assertEqual([k for k in result], ["b::C::CInner", "b::C", "b", "D", "b::E", "TC", ""])
        result, _ = self.run_both(a, {self.main}, False, curr_name="::x")
        self.assertEqual([k for k in result],
                         ["x::b::C::CInner", "x::b::C", "x::b", "x::D", "x::b::E", "x::TC", "x"])
        self.assertEqual(result["x"], [a])

    def test_cursor_without_spaces(self):
        plain = next(c for c in self.tu.cursor.get_children() if c.spelling == "PlainStruct")
        result, out = self.run_both(plain, {self.main}, False)
        # PlainStruct is a STRUCT_DECL root: only its self entry. Its
        # nested class is printed and walked, as before.
        self.assertEqual(list(result), ["Hidden", ""])
        self.assertEqual(out, self.printed(["Hidden"]))

    def test_dump_only_when_verbose(self):
        # qemu:U66: the namespace/class dump is opt-in through -v. The
        # default and an explicit verbose=False print nothing; verbose=True
        # prints exactly the lines the pre-U66 walk printed unconditionally.
        for kwargs in ({}, {"verbose": False}):
            out = StringIO()
            with redirect_stdout(out):
                result = find_namespaces(self.tu.cursor, {self.main}, False, **kwargs)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(describe(result), EXPECTED_VALID)
        out = StringIO()
        with redirect_stdout(out):
            find_namespaces(self.tu.cursor, {self.main}, True, verbose=True)
        self.assertEqual(out.getvalue(), self.printed(STDOUT_RECURSIVE))

    def test_deep_nesting_beyond_recursion_limit(self):
        # Fake cursors: a namespace chain deeper than the recursion limit.
        depth = sys.getrecursionlimit() + 100

        class Loc:
            def __init__(self, name):
                self.file = type("F", (), {"name": name})()

        class FakeCursor:
            def __init__(self, name, children):
                self.kind = K.NAMESPACE
                self.spelling = name
                self.location = Loc(self.main_path)
                self._children = children

            def get_children(self):
                return iter(self._children)

        FakeCursor.main_path = self.main
        node = FakeCursor("n0", [])
        for i in range(1, depth):
            node = FakeCursor(f"n{i}", [node])
        root = FakeCursor("root", [node])
        with redirect_stdout(StringIO()):
            result = find_namespaces(root, {self.main}, False)
        keys = list(result)
        self.assertEqual(len(keys), depth + 1)
        self.assertEqual(keys[-1], "")
        self.assertEqual(keys[-2], f"n{depth - 1}")
        self.assertTrue(keys[0].endswith("::n0"))


if __name__ == "__main__":
    unittest.main()
