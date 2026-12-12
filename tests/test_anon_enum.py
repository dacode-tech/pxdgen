"""
Tests for anonymous enum constants (qemu:U64, D24 amended): the
constants of a namespace-level anonymous enum that no declaration names
as its type are declared `const <C type> NAME`, typed like a D14 macro
(int, or the enum's underlying type when the value does not fit int),
instead of members of a synthesised `cdef enum pxdgen_anon_toplevel_N`.
Cython typed an expression on such a member as the synthesised enum, a
type C does not have, so a `def` returning one failed to compile.

An anonymous enum that a variable or field names (qemu:U108, D24
amended 2026-12-12, route a) is rendered the same way, and the variable
or field is declared with the enum's underlying integer type.  That is
layout-compatible, not type-identical: in C the enum is compatible with
its underlying type, so `&var` converts cleanly; in C++ it is a distinct
type, so taking the address or assigning through Cython does not
compile.  A C++ member enumerator (`S::X`) is commented out as
unsupported, as is an enum whose underlying type has no Cython spelling.
A struct-scope anonymous enum nothing names and a named enum keep the
enum block.

Run from anywhere: python tests/test_anon_enum.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from _harness import FIXTURES_DIR
from test_clang_args import read_tree, run_cli

__all__ = ["AnonEnumConstants"]

ENUM_DIR = os.path.join(FIXTURES_DIR, "anon_enum")
REGS = os.path.join(ENUM_DIR, "regs.h")

REGS_C = """
cdef extern from "regs.h":
    const int A_CTRL
    const int R_CTRL
    const int R_CTRL_EN_SHIFT
    const int R_CTRL_EN_LENGTH
    const int R_CTRL_EN_MASK
    const int R_CTRL_BUSY_SHIFT
    const int R_CTRL_BUSY_LENGTH
    const unsigned int R_CTRL_BUSY_MASK
    const int A_WIDE
    const int R_WIDE
    const int R_WIDE_HI_SHIFT
    const int R_WIDE_HI_LENGTH
    const unsigned long R_WIDE_HI_MASK
    const int E_ONE
    const int E_TWO
    const int E_NEG
    const int REF_A
    extern unsigned int ref_var
    const int INNER
    ctypedef struct Holder:
        unsigned int kind
    cdef enum Named:
        NAMED_A = 1
        NAMED_B = 2


"""

# A def returning a constant makes Cython convert it through the
# expression's C type; the C asserts pin the values the declarations
# omit.
STUB = """# cython: language_level=3
cimport regs as m

cdef extern from *:
    \"\"\"
    #include "regs.h"
    _Static_assert(A_CTRL == 4, "A_CTRL");
    _Static_assert(R_CTRL == 1, "R_CTRL");
    _Static_assert(R_CTRL_BUSY_MASK == 0x80000000u, "BUSY mask");
    _Static_assert(R_WIDE_HI_MASK == 0xffffffff00000000ULL, "HI mask");
    _Static_assert(sizeof(R_WIDE_HI_MASK) == 8, "HI mask width");
    _Static_assert(E_NEG == -1, "E_NEG");
    _Static_assert(REF_A == 7, "REF_A");
    _Static_assert(INNER == 5, "INNER");
    _Static_assert(sizeof(ref_var) == sizeof(unsigned int), "ref_var");
    /* The pxd declares the tag `struct Holder` as `ctypedef struct
     * Holder`, so the generated C names it bare. */
    typedef struct Holder Holder;
    \"\"\"

def a_ctrl():
    return m.A_CTRL

def busy_mask():
    return m.R_CTRL_BUSY_MASK

def hi_mask():
    return m.R_WIDE_HI_MASK

def e_neg():
    return m.E_NEG

def ref_a():
    return m.REF_A

def inner():
    return m.INNER

def ref_var_value():
    return m.ref_var

def holder_kind():
    cdef m.Holder h
    h.kind = m.INNER
    return h.kind

# The underlying type is the enum's compatible type in C, so the
# addresses convert without a diagnostic (-Werror below).
def addresses():
    cdef m.Holder h
    h.kind = m.INNER
    cdef unsigned int* p = &m.ref_var
    cdef unsigned int* q = &h.kind
    return p[0] + q[0]
"""


class AnonEnumConstants(unittest.TestCase):
    def generate(self, out, language="c"):
        proc = run_cli(["-x", language, "-p", ENUM_DIR, "-o", out,
                        "-j", "1", REGS])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def test_typed_constants(self):
        out = tempfile.mkdtemp(prefix="pxdgen-anon-enum-")
        try:
            self.assertEqual(self.generate(out), {"regs.pxd": REGS_C})
        finally:
            shutil.rmtree(out)

    def test_cplusplus_underlying_types(self):
        # In C++ an enumerator has the enum type; it is declared as the
        # enum's underlying integer type.
        out = tempfile.mkdtemp(prefix="pxdgen-anon-enum-")
        try:
            pxd = self.generate(out, "c++")["regs.pxd"]
        finally:
            shutil.rmtree(out)
        self.assertIn("    const unsigned int A_CTRL\n", pxd)
        self.assertIn("    const unsigned long R_WIDE_HI_MASK\n", pxd)
        self.assertIn("    const int E_NEG\n", pxd)
        self.assertNotIn("cdef enum pxdgen_anon_toplevel_1", pxd)

    def test_cplusplus_referenced(self):
        # qemu:U108: a referenced anonymous enum at namespace scope gives
        # typed constants and an underlying-typed variable in C++ too.  A
        # struct-scope one's enumerators are members (Holder::INNER), not
        # namespace-scope names: they are commented out as unsupported,
        # never declared as file-scope constants.  An underlying type
        # with no Cython spelling (wchar_t) comments out the constants
        # and the variable instead of a synthesised enum.
        out = tempfile.mkdtemp(prefix="pxdgen-anon-enum-")
        try:
            pxd = self.generate(out, "c++")["regs.pxd"]
        finally:
            shutil.rmtree(out)
        self.assertNotIn("pxdgen_anon_", pxd)
        self.assertIn("    const unsigned int REF_A\n", pxd)
        self.assertIn("    extern unsigned int ref_var\n", pxd)
        self.assertIn("    # pxdgen: unsupported: C++ member enumerators of "
                      "Holder cannot be declared at namespace scope\n"
                      "    #  const unsigned int INNER\n"
                      "    ctypedef struct Holder:\n"
                      "        unsigned int kind\n", pxd)
        self.assertNotIn("    const unsigned int INNER\n", pxd)
        self.assertIn("    # pxdgen: unsupported: anonymous enum underlying "
                      "type wchar_t has no Cython spelling\n"
                      "    #  W_A = 1\n", pxd)
        self.assertIn("    #  wchar_t wide_var\n", pxd)
        self.assertNotIn("    const wchar_t W_A", pxd)

    def test_def_return_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-anon-enum-cy-")
        try:
            self.generate(out)
            pyx = os.path.join(out, "use_regs.pyx")
            with open(pyx, "w") as f:
                f.write(STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only",
                                "-Werror=incompatible-pointer-types",
                                "-Werror=pointer-sign", "-I", ENUM_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
