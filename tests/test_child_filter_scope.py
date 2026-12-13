"""
Tests for qemu:U169: Namespace.__init__ tests a top-level cursor's file
before Namespace._child_filter, which specialises the cursor.  About 99 %
of a translation unit's top-level cursors lie outside the main header
and are dropped by the file test anyway, so they must not reach the
filter.  The namespace's children are unchanged.

Run from anywhere: python tests/test_child_filter_scope.py (or
tests/run_tests.py, which also runs these).
"""
import os
import unittest

import clang.cindex

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from pxdgen.cursors import Namespace
from pxdgen.extensions import load_extensions

__all__ = ["ChildFilterScope"]

SCOPE_DIR = os.path.join(FIXTURES_DIR, "child_filter")
MAIN = os.path.join(SCOPE_DIR, "main.h")
OTHER = os.path.join(SCOPE_DIR, "other.h")


def file_of(cursor):
    return os.path.abspath(cursor.location.file.name) if cursor.location.file else None


class ChildFilterScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_extensions()
        args = ["-x", "c", "-I", SCOPE_DIR] + [a for d in EXTRA_INCLUDE for a in ("-I", d)]
        cls.tu = clang.cindex.Index.create().parse(MAIN, args)
        errors = [d.spelling for d in cls.tu.diagnostics if d.severity >= 3]
        if errors:
            raise AssertionError(errors)

        cls.filtered = []
        original = Namespace._child_filter

        def spy(self, child):
            cls.filtered.append(child)
            return original(self, child)

        Namespace._child_filter = spy
        try:
            cls.space = Namespace([cls.tu.cursor], False, False, MAIN, {MAIN}, [])
        finally:
            Namespace._child_filter = original

    def test_fixture_has_outside_cursors(self):
        # The test can fail only if the TU has top-level cursors elsewhere.
        files = {file_of(c) for c in self.tu.cursor.get_children()}
        self.assertIn(OTHER, files)

    def test_filter_sees_only_main_header(self):
        self.assertTrue(self.filtered)
        outside = [(c.spelling, file_of(c)) for c in self.filtered if file_of(c) != MAIN]
        self.assertEqual(outside, [])

    def test_children_unchanged(self):
        self.assertEqual(sorted(c.spelling for c in self.space.children),
                         ["Inner", "Outer", "main_fn"])


if __name__ == "__main__":
    unittest.main()
