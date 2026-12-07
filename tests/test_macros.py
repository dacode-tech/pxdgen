"""
Tests for -f defines macro emission (the b2 policy): only object-like
macros whose body is one integer, hex or float literal become typed
constants; function-like, empty, string and expression macros are
dropped, and each drop is reported once on stderr, without -v, while a
run with -o keeps stdout empty.

Run from anywhere: python tests/test_macros.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import tempfile
import unittest

from _harness import FIXTURES_DIR
from test_clang_args import read_tree, run_cli

__all__ = ["MacroEmission"]

MACRO_DIR = os.path.join(FIXTURES_DIR, "macros")
MIXED = os.path.join(MACRO_DIR, "mixed.h")
FNONLY = os.path.join(MACRO_DIR, "fnonly.h")

MIXED_DEFINES = """
cdef extern from "mixed.h":
    const long M_INT = 42
    const long M_NEG = -7
    const long M_UNSIGNED = 10u
    const unsigned long M_HEX = 0x1F
    const double M_FLOAT = 1.5
    const double M_FLOAT_F = 2.25
    int mixed_dummy()


"""

MIXED_PLAIN = """
cdef extern from "mixed.h":
    int mixed_dummy()


"""

FNONLY_DEFINES = """
cdef extern from "fnonly.h":
    pass


"""


def report(header, entries):
    """The expected stderr report lines, in source order."""
    return [f"[PxdGen].......Dropped macro {name} ({reason}) at {header}:{line}"
            for name, reason, line in entries]


MIXED_DROPPED = [
    ("MIXED_H", "empty", 4),
    ("M_STR", "string", 11),
    ("M_CHAR", "string", 12),
    ("M_FN", "function-like", 13),
    ("M_FN0", "function-like", 14),
    ("M_EXPR", "non-numeric", 15),
    ("M_PAREN", "non-numeric", 16),
    ("M_IDENT", "non-numeric", 17),
]

FNONLY_DROPPED = [
    ("REG32", "function-like", 3),
    ("FIELD", "function-like", 4),
    ("FIELD_EX32", "function-like", 6),
]


class MacroEmission(unittest.TestCase):
    def run_case(self, header, *extra):
        out = tempfile.mkdtemp(prefix="pxdgen-macros-")
        try:
            proc = run_cli(["-x", "c", "-p", MACRO_DIR, "-o", out]
                           + list(extra) + [header])
            return proc, read_tree(out)
        finally:
            shutil.rmtree(out)

    def dropped_lines(self, stderr):
        return [line for line in stderr.splitlines() if "Dropped macro" in line]

    def assert_clean(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Error: file=", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_numeric_emitted_rest_dropped(self):
        proc, files = self.run_case(MIXED, "-j", "1", "-f", "defines")
        self.assert_clean(proc)
        self.assertEqual(files, {"mixed.pxd": MIXED_DEFINES})

    def test_each_drop_reported_once_on_stderr(self):
        proc, _ = self.run_case(MIXED, "-j", "1", "-f", "defines")
        self.assert_clean(proc)
        self.assertEqual(self.dropped_lines(proc.stderr),
                         report(MIXED, MIXED_DROPPED))

    def test_function_like_only(self):
        # registerfields.h shape: no constant survives, the pxd is a valid
        # empty extern block, and every macro is reported.
        proc, files = self.run_case(FNONLY, "-j", "1", "-f", "defines")
        self.assert_clean(proc)
        self.assertEqual(files, {"fnonly.pxd": FNONLY_DEFINES})
        self.assertEqual(self.dropped_lines(proc.stderr),
                         report(FNONLY, FNONLY_DROPPED))

    def test_report_from_pool_worker(self):
        proc, files = self.run_case(MIXED, "-j", "2", "-f", "defines")
        self.assert_clean(proc)
        self.assertEqual(files, {"mixed.pxd": MIXED_DEFINES})
        self.assertEqual(self.dropped_lines(proc.stderr),
                         report(MIXED, MIXED_DROPPED))

    def test_without_defines_flag_unchanged(self):
        # No PARSE_DETAILED_PROCESSING_RECORD: no macro cursor, no report.
        proc, files = self.run_case(MIXED, "-j", "1")
        self.assert_clean(proc)
        self.assertEqual(files, {"mixed.pxd": MIXED_PLAIN})
        self.assertEqual(self.dropped_lines(proc.stderr), [])

    def test_without_defines_flag_function_like_only(self):
        # Before b2 too, a macro-only header wrote nothing without -f defines.
        proc, files = self.run_case(FNONLY, "-j", "1")
        self.assert_clean(proc)
        self.assertEqual(files, {})
        self.assertEqual(self.dropped_lines(proc.stderr), [])


if __name__ == "__main__":
    unittest.main()
