"""
Tests for -f defines macro emission (the b2 policy, best effort since
U74): object-like macros whose body is one integer, hex or float
literal, optionally with one unary +/- and wrapped in any number of
balanced parentheses, become typed constants; function-like, empty,
string and expression macros are dropped, and each drop is reported once
as a warning on stderr, without -v, while a run with -o keeps stdout
empty.

Run from anywhere: python tests/test_macros.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import FIXTURES_DIR
from unittest import mock

from pxdgen.cursors import Macro
from test_clang_args import generate, read_tree, run_cli

__all__ = ["MacroEmission"]

MACRO_DIR = os.path.join(FIXTURES_DIR, "macros")
MIXED = os.path.join(MACRO_DIR, "mixed.h")
FNONLY = os.path.join(MACRO_DIR, "fnonly.h")

MIXED_DEFINES = """
cdef extern from "mixed.h":
    const long M_INT = 42
    const long M_NEG = -7
    const unsigned long M_UNSIGNED = 10u
    const unsigned long M_HEX = 0x1F
    const double M_FLOAT = 1.5
    const double M_FLOAT_F = 2.25
    const long M_PAREN = 5
    const long M_L = 5L
    const unsigned long M_UL = 1UL
    const unsigned long M_LU = 2lu
    const long long M_LL = 3LL
    const unsigned long long M_ULL = 1ULL
    const unsigned long long M_LLU = 4llu
    const unsigned long M_HEX_UL = 0xFFUL
    const long M_HEX_L = 0x10L
    const unsigned long long M_HEX_ULL = 0xFFFFFFFFFFFFFFFFULL
    const long long M_HEX_LL = 0x7fLL
    const long M_OCT = 010
    const long M_NEG_HEX = -0x1
    const long long M_NEG_HEX_ULL = -0x1ULL
    const long M_NEG_U = -3u
    const double M_EXP = 1e3
    const double M_EXP_NEG = 1E-3
    const double M_DOT_LEAD = .5
    const double M_DOT_TRAIL = 1.
    const double M_FLOAT_L = 1.5
    const double M_EXP_F = 2.5e+2
    const long M_PAREN_NEG = -5
    const long M_PAREN2 = 5
    const long M_PAREN_HEX_NEG = -0x1F
    const unsigned long long M_PAREN_HEX = 0x1FULL
    const double M_PAREN_FLOAT = -1.5e3
    const long M_PLUS = 5
    const unsigned long M_PLUS_HEX = 0x10
    const long M_PAREN_COMMENT = 5
    const long M_PAREN_COMMENT_AFTER = 5
    const long M_SPACED_NEG = -5
    const unsigned long M_SPACED_PLUS = 0x10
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
    return [f"[PxdGen] warning: dropped macro {name} ({reason}) "
            f"at {header}:{line}"
            for name, reason, line in entries]


MIXED_DROPPED = [
    ("MIXED_H", "empty", 5),
    ("M_STR", "string", 12),
    ("M_CHAR", "string", 13),
    ("M_FN", "function-like", 14),
    ("M_FN0", "function-like", 15),
    ("M_EXPR", "non-numeric", 16),
    ("M_IDENT", "non-numeric", 18),
    ("M_BAD_SUFFIX_MIX", "non-numeric", 39),
    ("M_BAD_FLOAT", "non-numeric", 40),
    ("M_PAREN_EMPTY", "empty", 48),
    ("M_PAREN_UNBAL", "non-numeric", 49),
    ("M_PAREN_SPLIT", "non-numeric", 50),
    ("M_NOT", "non-numeric", 51),
    ("M_OR", "non-numeric", 52),
    ("M_SIGN2", "non-numeric", 53),
    ("M_DSIGN", "non-numeric", 54),
    ("M_PAREN_IDENT", "non-numeric", 55),
    ("M_COMMENT_ONLY", "empty", 58),
    ("M_PAREN_NONE", "empty", 59),
    ("M_DNEG", "non-numeric", 60),
    ("M_PLUS_PAREN", "non-numeric", 61),
    ("M_PAREN_STR", "string", 62),
    ("M_TWO_LITERALS", "non-numeric", 63),
    ("M_PAREN_TWO", "non-numeric", 64),
]

FNONLY_DROPPED = [
    ("REG32", "function-like", 3),
    ("FIELD", "function-like", 4),
    ("FIELD_EX32", "function-like", 6),
]


class MacroEmission(unittest.TestCase):
    def run_case(self, header, *extra, relpath=MACRO_DIR):
        out = tempfile.mkdtemp(prefix="pxdgen-macros-")
        try:
            proc = run_cli(["-x", "c", "-p", relpath, "-o", out]
                           + list(extra) + [header])
            return proc, read_tree(out)
        finally:
            shutil.rmtree(out)

    def dropped_lines(self, stderr):
        return [line for line in stderr.splitlines()
                if "dropped macro" in line]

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
        # Warning level only: the pre-U74 report spelling is gone.
        self.assertNotIn("Dropped macro", proc.stderr)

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

    def test_emitted_constants_cythonize(self):
        # Every emitted value form (suffixes, negated hex, exponent, bare
        # dot, stripped parentheses and comments, unary +) must be
        # accepted by Cython in a cimported pxd.
        out = tempfile.mkdtemp(prefix="pxdgen-macros-cy-")
        try:
            proc = run_cli(["-x", "c", "-p", MACRO_DIR, "-o", out, "-j", "1",
                            "-f", "defines", MIXED])
            self.assert_clean(proc)
            names = [line.split()[-3] for line in MIXED_DEFINES.splitlines()
                     if line.strip().startswith("const ")]
            pyx = os.path.join(out, "use_mixed.pyx")
            with open(pyx, "w") as f:
                f.write("# cython: language_level=3\ncimport mixed as m\n")
                for name in names:
                    f.write(f"print(m.{name})\n")
            cy = subprocess.run([sys.executable, "-m", "cython", "-3", "-I", out, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
        finally:
            shutil.rmtree(out)

    def test_skipped_file_reports_nothing(self):
        # No module path (the header is outside -p/-P): the namespace is
        # skipped, so its macros are not reported either.
        proc, files = self.run_case(MIXED, "-j", "1", "-f", "defines",
                                    relpath=os.path.join(FIXTURES_DIR, "classify"))
        self.assert_clean(proc)
        self.assertEqual(files, {})
        self.assertIn("Could not find module path", proc.stderr)
        self.assertEqual(self.dropped_lines(proc.stderr), [])

    def test_each_macro_classified_once(self):
        # lines() and dropped_macros share one Macro per cursor.
        calls = []
        real = Macro._evaluate

        def counting(macro):
            calls.append(macro.cursor.spelling)
            return real(macro)

        with mock.patch.object(Macro, "_evaluate", counting):
            files = generate(["-x", "c", "-p", MACRO_DIR, "-f", "defines", MIXED])
        self.assertEqual(files, {"mixed.pxd": MIXED_DEFINES})
        own = [c for c in calls if c.startswith(("M_", "MIXED_H"))]
        self.assertEqual(len(own), len(set(own)), own)
        self.assertEqual(len(own), 62)  # every #define in mixed.h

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
