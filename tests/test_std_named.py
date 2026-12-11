"""
Tests for main-header declarations that reuse a standard-library name
(qemu:U102).  `struct tm;`, `typedef int sig_atomic_t;` or
`typedef unsigned int uint32_t;` at the top level of the main header are
childless roots of the walk.  Their names are in STD_IMPORTS, so
classify_leaf took them as standard-library imports (Imported 3) with no
parent; import_strings found their file among the parsed headers and
called get_import_string(None, ...), which raised AttributeError.  Since
F8b (qemu:U107) the header then failed (exit 1, no pxd); before it the
run exited 0 with no pxd.

The chosen outcome is a declaration, not a failure.  D15 makes the main
header the collector's scope: what it declares, the pxd declares
locally, and only standard-library declarations are cimported.  A
declaration in the main header is the namespace's own, whatever its
name, so it renders like any other: the record as Forward_Decl 3
(`ctypedef struct tm: pass`, as for `struct foo;`), the typedefs as the
namespace's own `ctypedef`s, with no cimport.  The same names taken from
the standard headers keep their libc cimports (the control below).

A bare tag still renders as `ctypedef struct tm`, so C code that names
tm itself needs qemu:U92; the stub below does not name it.

Run from anywhere: python tests/test_std_named.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from test_clang_args import read_tree, run_cli

__all__ = ["StdNamed"]

CASE_DIR = os.path.join(FIXTURES_DIR, "std_named")
OWN = os.path.join(CASE_DIR, "own.h")
STD = os.path.join(CASE_DIR, "std.h")

OWN_PXD = """
cdef extern from "own.h":
    ctypedef struct tm:
        pass
    ctypedef int sig_atomic_t
    ctypedef unsigned int uint32_t
    int own_use_tm(tm*)
    sig_atomic_t own_get_sig()
    uint32_t own_get_u32()


"""

STD_PXD = """from libc.time cimport tm as tm
from libc.signal cimport sig_atomic_t as sig_atomic_t
from libc.stdint cimport uint32_t as uint32_t

cdef extern from "std.h":
    int std_use_tm(tm*)
    sig_atomic_t std_get_sig()
    uint32_t std_get_u32()


"""

STUB = """# cython: language_level=3
cimport own as m

def probe():
    cdef m.sig_atomic_t s = m.own_get_sig()
    cdef m.uint32_t u = m.own_get_u32()
    return (s, u, sizeof(m.sig_atomic_t), sizeof(m.uint32_t))
"""


class StdNamed(unittest.TestCase):
    def run_pxdgen(self, out, header):
        includes = [a for d in EXTRA_INCLUDE for a in ("-I", d)]
        proc = run_cli(["-x", "c", "-p", CASE_DIR, "-o", out, "-j", "1"]
                       + includes + [header])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("Error", proc.stderr)
        return read_tree(out)

    def generate(self, header):
        out = tempfile.mkdtemp(prefix="pxdgen-std-named-")
        try:
            return self.run_pxdgen(out, header)
        finally:
            shutil.rmtree(out)

    def test_main_header_declares_locally(self):
        # Before the fix: exit 1, no pxd, AttributeError from
        # get_import_string(None, ...).
        self.assertEqual(self.generate(OWN), {"own.pxd": OWN_PXD})

    def test_standard_header_keeps_import(self):
        # Control, unchanged by the fix.
        self.assertEqual(self.generate(STD), {"std.pxd": STD_PXD})

    def test_directory_mode(self):
        # Both headers parsed, so the main header's file is among the
        # parsed headers import_strings checks: still declared locally,
        # and each pxd equals its file-mode output.
        self.assertEqual(self.generate(CASE_DIR),
                         {"own.pxd": OWN_PXD, "std.pxd": STD_PXD})

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-std-named-cy-")
        try:
            self.run_pxdgen(out, OWN)
            pyx = os.path.join(out, "use_own.pyx")
            with open(pyx, "w") as f:
                f.write(STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", CASE_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
