"""
Tests for -f defines macro emission (D14, qemu:U83): an object-like
macro that is a valid constant expression becomes a typed declaration
without an initializer, `const <canonical C type> NAME`, the type read
from a `__typeof__(NAME)` probe (`static const` in C, `static
constexpr` in C++); function-like, empty, non-constant (overflowing
included), non-narrow string, unsupported-type, redefined, redeclared
and probe-failed macros are dropped, and each drop is reported once as
a warning on stderr, without -v, while a run with -o keeps stdout empty.

Run from anywhere: python tests/test_macros.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from contextlib import redirect_stderr
from io import StringIO
from unittest import mock

from _harness import FIXTURES_DIR
from _pxdgen import PxdGen, parse_args
from pxdgen import cursors
from pxdgen.cursors import Macro
from test_clang_args import generate, read_tree, run_cli

__all__ = ["MacroEmission"]

MACRO_DIR = os.path.join(FIXTURES_DIR, "macros")
MIXED = os.path.join(MACRO_DIR, "mixed.h")
TYPES = os.path.join(MACRO_DIR, "types.h")
CXX = os.path.join(MACRO_DIR, "cxx.hpp")
FNONLY = os.path.join(MACRO_DIR, "fnonly.h")

MIXED_DEFINES = """
cdef extern from "mixed.h":
    const int M_INT
    const int M_NEG
    const unsigned int M_UNSIGNED
    const int M_HEX
    const double M_FLOAT
    const float M_FLOAT_F
    const char* M_STR
    const int M_CHAR
    const int M_EXPR
    const int M_PAREN
    const int M_IDENT
    const long M_L
    const unsigned long M_UL
    const unsigned long M_LU
    const long long M_LL
    const unsigned long long M_ULL
    const unsigned long long M_LLU
    const unsigned long M_HEX_UL
    const long M_HEX_L
    const unsigned long long M_HEX_ULL
    const long long M_HEX_LL
    const int M_OCT
    const int M_NEG_HEX
    const unsigned long long M_NEG_HEX_ULL
    const unsigned int M_NEG_U
    const double M_EXP
    const double M_EXP_NEG
    const double M_DOT_LEAD
    const double M_DOT_TRAIL
    const long double M_FLOAT_L
    const float M_EXP_F
    const int M_PAREN_NEG
    const int M_PAREN2
    const int M_PAREN_HEX_NEG
    const unsigned long long M_PAREN_HEX
    const float M_PAREN_FLOAT
    const int M_PLUS
    const int M_PLUS_HEX
    const int M_PAREN_SPLIT
    const unsigned long long M_NOT
    const int M_OR
    const int M_SIGN2
    const int M_DSIGN
    const int M_PAREN_IDENT
    const int M_PAREN_COMMENT
    const int M_PAREN_COMMENT_AFTER
    const int M_PLUS_PAREN
    const char* M_PAREN_STR
    const int M_SPACED_NEG
    const int M_SPACED_PLUS
    int mixed_dummy()


"""

TYPES_DEFINES = """
cdef extern from "types.h":
    const char T_CHAR
    const signed char T_SCHAR
    const unsigned char T_UCHAR
    const short T_SHORT
    const unsigned short T_USHORT
    const bint T_BOOL
    const int T_ENUM_CONST
    const unsigned int T_ENUM_CAST
    const char* T_STR_PTR
    const char* T_STR_CAT
    const unsigned int T_AFTER
    const int T_SIGN_BIT
    const unsigned long long T_REDEF
    cdef enum t_color:
        T_RED = 0
        T_GREEN = 5
    ctypedef struct t_rec:
        int a
    extern int t_var
    int t_fn()
    int types_dummy()


"""

CXX_DEFINES = """
cdef extern from "cxx.hpp":
    const int CXX_CONSTEXPR
    const unsigned int CXX_PLAIN
    const char* CXX_STR
    const char* CXX_STR_PTR
    const unsigned int CXX_BIT
    const unsigned long CXX_CAST
    int cxx_dyn()
    int cxx_const()
    cdef enum CxxScoped:
        ONE = 1
    cdef enum CxxPlain:
        CXX_TWO = 2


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
    ("M_FN", "function-like", 14),
    ("M_FN0", "function-like", 15),
    ("M_BAD_SUFFIX_MIX", "non-constant", 39),
    ("M_BAD_FLOAT", "non-constant", 40),
    ("M_PAREN_EMPTY", "empty", 48),
    ("M_PAREN_UNBAL", "non-constant", 49),
    ("M_COMMENT_ONLY", "empty", 58),
    ("M_PAREN_NONE", "empty", 59),
    ("M_DNEG", "non-constant", 60),
    ("M_TWO_LITERALS", "non-constant", 63),
    ("M_PAREN_TWO", "non-constant", 64),
]

TYPES_DROPPED = [
    ("TYPES_H", "empty", 8),
    ("T_WIDE", "string", 23),
    ("T_U32", "string", 24),
    ("T_NULL", "unsupported-type", 25),
    ("T_ADDR", "unsupported-type", 26),
    ("T_INT128", "unsupported-type", 27),
    ("T_VAR", "non-constant", 28),
    ("T_FN", "non-constant", 29),
    ("T_TYPE", "non-constant", 30),
    ("T_STRUCT", "non-constant", 31),
    ("T_STATIC", "non-constant", 32),
    ("T_TYPEDEF", "non-constant", 33),
    ("T_DECL", "non-constant", 34),
    ("T_COMMA", "non-constant", 35),
    ("T_UNDECLARED", "non-constant", 36),
    ("T_STMT", "non-constant", 37),
    ("T_BRACKET", "non-constant", 38),
    ("T_POISON", "non-constant", 39),
    ("T_OVERFLOW", "non-constant", 41),
    ("T_SHIFT_COUNT", "non-constant", 42),
    ("T_SHIFT_OVERFLOW", "non-constant", 43),
    ("T_RED", "redeclared", 45),
    ("T_REDEF", "redefined", 46),
    ("T_GONE", "non-constant", 49),
]

CXX_DROPPED = [
    ("CXX_HPP", "empty", 5),
    ("CXX_DYN", "non-constant", 10),
    ("CXX_SCOPED", "unsupported-type", 12),
    ("CXX_OVERFLOW", "non-constant", 18),
]

FNONLY_DROPPED = [
    ("REG32", "function-like", 3),
    ("FIELD", "function-like", 4),
    ("FIELD_EX32", "function-like", 6),
]


class MacroEmission(unittest.TestCase):
    def run_case(self, header, *extra, relpath=MACRO_DIR, language="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-macros-")
        try:
            proc = run_cli(["-x", language, "-p", relpath, "-o", out]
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

    def test_typed_emitted_rest_dropped(self):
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

    def compile_constants(self, header, defines, *extra, cplus=False):
        """
        Cythonize a stub that reads every declared constant of `header`
        through a cimport, then compile the C (C++) output against the
        header: the declaration has no initializer, so the compiler
        evaluates each macro body.  Skipped without a compiler.
        """
        names = ("c++", "g++") if cplus else ("cc", "gcc")
        cc = next(filter(None, map(shutil.which, names)), None)
        if not cc:
            self.skipTest(f"no {' or '.join(names)} on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-macros-cy-")
        try:
            proc = run_cli(["-x", "c++" if cplus else "c", "-p", MACRO_DIR,
                            "-o", out, "-j", "1", "-f", "defines"]
                           + list(extra) + [header])
            self.assert_clean(proc)
            module = os.path.splitext(os.path.basename(header))[0]
            names = [line.split()[-1] for line in defines.splitlines()
                     if line.strip().startswith("const ")]
            self.assertTrue(names)
            pyx = os.path.join(out, f"use_{module}.pyx")
            with open(pyx, "w") as f:
                f.write(f"# cython: language_level=3\ncimport {module} as m\n")
                for name in names:
                    f.write(f"print(m.{name})\n")
            target = pyx[:-len(".pyx")] + (".cpp" if cplus else ".c")
            cy = subprocess.run([sys.executable, "-m", "cython", "-3", "-I", out]
                                + (["--cplus"] if cplus else [])
                                + ["-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", MACRO_DIR,
                                "-I", sysconfig.get_paths()["include"], target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)

    def test_emitted_constants_cythonize(self):
        # Every emitted form (suffixes, negated hex, exponent, bare dot,
        # parentheses, comments, unary +, expressions, aliases, strings)
        # must be accepted by Cython in a cimported pxd and by the C
        # compiler.
        self.compile_constants(MIXED, MIXED_DEFINES)

    def test_probed_types(self):
        # Char/short/_Bool/enum/long double types, string pointers and
        # concatenations are declared; pointers, __int128, wide strings,
        # type names, statements, declarations, variables, functions,
        # undeclared names, #undef'd macros, overflowing bodies and names the
        # header already declares are not.  --clang-arg=-Werror must not
        # reject a constant that only warns (T_SIGN_BIT): the probe adds
        # -Wno-error before its targeted -Werror= flags.
        proc, files = self.run_case(TYPES, "-j", "1", "-f", "defines",
                                    "--clang-arg=-Werror")
        self.assert_clean(proc)
        self.assertEqual(files, {"types.pxd": TYPES_DEFINES})
        self.assertEqual(self.dropped_lines(proc.stderr),
                         report(TYPES, TYPES_DROPPED))

    def test_probed_types_compile(self):
        self.compile_constants(TYPES, TYPES_DEFINES)

    def test_redefined_declared_once(self):
        # The probe types the definition in force after the header; the
        # earlier definition is dropped, never declared twice.
        proc, files = self.run_case(TYPES, "-j", "1", "-f", "defines")
        self.assert_clean(proc)
        lines = files["types.pxd"].splitlines()
        self.assertEqual([l for l in lines if "T_REDEF" in l],
                         ["    const unsigned long long T_REDEF"])

    def test_no_candidate_no_probe(self):
        # registerfields.h shape: only function-like and empty macros, so
        # no probe parse runs at all.
        calls = []
        real = cursors.probe_macro_types

        def counting(*a, **kw):
            calls.append(a[2])
            return real(*a, **kw)

        with mock.patch.object(cursors, "probe_macro_types", counting):
            self.assertEqual(generate(["-x", "c", "-p", MACRO_DIR, "-f", "defines", FNONLY]),
                             {"fnonly.pxd": FNONLY_DEFINES})
            self.assertEqual(calls, [])
            generate(["-x", "c", "-p", MACRO_DIR, "-f", "defines", MIXED])
        self.assertEqual(len(calls), 1)
        self.assertIn("M_EXPR", calls[0])
        self.assertNotIn("M_FN", calls[0])
        self.assertNotIn("MIXED_H", calls[0])

    def test_probe_is_a_type_query_only(self):
        # The probe parse changes nothing but the macro lines: with every
        # probe failing, the other declarations, the forward declarations
        # and the imports are the same.
        def failing(main_header, clang_args, names):
            return dict.fromkeys(names)

        probed = generate(["-x", "c", "-p", MACRO_DIR, "-f", "defines", TYPES])
        with mock.patch.object(cursors, "probe_macro_types", failing):
            unprobed = generate(["-x", "c", "-p", MACRO_DIR, "-f", "defines", TYPES])
        keep = (lambda t: [l for l in t.splitlines()
                           if not l.strip().startswith("const ")])
        self.assertEqual(keep(probed["types.pxd"]), keep(unprobed["types.pxd"]))
        self.assertNotIn("const ", unprobed["types.pxd"])

    def test_probe_reparses_after_a_failure(self):
        # A rejected probe may disturb the probes after it, so the accepted
        # names are parsed again on their own, and each rejected name is
        # parsed once alone.
        seen = []
        real = cursors._probe_once

        def counting(main_header, clang_args, names):
            seen.append(list(names))
            return real(main_header, clang_args, names)

        with mock.patch.object(cursors, "_probe_once", counting):
            types = cursors.probe_macro_types(
                TYPES, ["-x", "c"], ["T_DECL", "T_STATIC", "T_AFTER", "T_STR_CAT"])
        self.assertEqual(seen, [["T_DECL", "T_STATIC", "T_AFTER", "T_STR_CAT"],
                                ["T_AFTER", "T_STR_CAT"],
                                ["T_DECL"], ["T_STATIC"]])
        self.assertIsNone(types["T_DECL"])
        self.assertIsNone(types["T_STATIC"])
        self.assertEqual(types["T_AFTER"].spelling, "const unsigned int")
        self.assertEqual(Macro.cython_type(types["T_STR_CAT"]), "char*")

    def test_probe_disturbed_by_poison_recovers(self):
        # T_POISON poisons the probe's own declaration macro, so every probe
        # line after it fails in the shared parse; the solo parse of each
        # rejected name restores the valid ones.
        seen = []
        real = cursors._probe_once

        def counting(main_header, clang_args, names):
            got = real(main_header, clang_args, names)
            seen.append((list(names), [t is not None for t in got]))
            return got

        with mock.patch.object(cursors, "_probe_once", counting):
            types = cursors.probe_macro_types(
                TYPES, ["-x", "c"], ["T_POISON", "T_AFTER", "T_BOOL"])
        self.assertEqual(seen[0], (["T_POISON", "T_AFTER", "T_BOOL"],
                                   [False, False, False]))
        self.assertIsNone(types["T_POISON"])
        self.assertEqual(types["T_AFTER"].spelling, "const unsigned int")
        self.assertEqual(Macro.cython_type(types["T_BOOL"]), "bint")

    def test_probe_load_failure_reported(self):
        # A probe libclang cannot load is reported once; its candidates are
        # dropped as probe-failed, never silently.
        def broken(main_header, clang_args, names):
            raise cursors.ProbeError("boom")

        err = StringIO()
        with mock.patch.object(cursors, "_probe_once", broken), \
                redirect_stderr(err):
            out = tempfile.mkdtemp(prefix="pxdgen-macros-")
            try:
                PxdGen(parse_args(["-x", "c", "-p", MACRO_DIR, "-f", "defines",
                                   "-j", "1", "-o", out, MIXED])).run()
                files = read_tree(out)
            finally:
                shutil.rmtree(out)
        self.assertNotIn("const ", files["mixed.pxd"])
        lines = err.getvalue().splitlines()
        self.assertEqual(len([l for l in lines if "macro type probe failed" in l
                              and "boom" in l]), 1)
        self.assertIn(f"[PxdGen] warning: dropped macro M_INT (probe-failed) "
                      f"at {MIXED}:6", lines)
        self.assertIn(f"[PxdGen] warning: dropped macro M_FN (function-like) "
                      f"at {MIXED}:14", lines)

    def test_cplusplus_constexpr_probe(self):
        # C++: `static const` would accept the dynamic CXX_DYN; the
        # constexpr probe rejects it, keeps constexpr calls, strings and
        # casts, and a scoped enumeration has no implicit integer type.
        proc, files = self.run_case(CXX, "-j", "1", "-f", "defines",
                                    language="c++")
        self.assert_clean(proc)
        self.assertEqual(files, {"cxx.pxd": CXX_DEFINES})
        self.assertEqual(self.dropped_lines(proc.stderr),
                         report(CXX, CXX_DROPPED))

    def test_cplusplus_constants_compile(self):
        self.compile_constants(CXX, CXX_DEFINES, cplus=True)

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
