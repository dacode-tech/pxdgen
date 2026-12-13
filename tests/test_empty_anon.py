"""
Tests for an empty anonymous record used as a named field (qemu:U146).

`struct {} end_reset_fields;` in target/arm/cpu.h is a definition without
members.  Having no children, it reached the collector's leaf rule for a
`struct X;` forward (Forward_Decl 3), and the pxd declared it under
clang's raw spelling, `ctypedef struct struct (unnamed at <path>):`,
which Cython rejects and which leaks a host path.  The enclosing record
already declares it under its `pxdgen_anon_` name, as for an anonymous
record with members, so the leaf rule now skips it: the pxd has the
named declaration only, and it cimports.

Run from anywhere: python tests/test_empty_anon.py (or
tests/run_tests.py, which also runs these).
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

__all__ = ["EmptyAnon"]

CASE_DIR = os.path.join(FIXTURES_DIR, "empty_anon")
MAIN = os.path.join(CASE_DIR, "main.h")

MAIN_PXD = """
cdef extern from "main.h":
    ctypedef struct pxdgen_anon_S_0 "__typeof__(((S *)0)->end)":
        pass
    ctypedef struct S:
        int a
        pxdgen_anon_S_0 end
        int b
    # ctypedef S S
    ctypedef union pxdgen_anon_U_0 "__typeof__(((union U *)0)->none)":
        pass
    cdef union U:
        int x
        pxdgen_anon_U_0 none
    # ctypedef U U
    int empty_anon_get(S*, U*)


"""

STUB = """# cython: language_level=3
cimport main as m

def probe():
    cdef m.S s
    cdef m.U u
    s.a = 1
    s.b = 2
    u.x = 3
    cdef void *end = &s.end
    cdef void *none = &u.none
    return (m.empty_anon_get(&s, &u), end != NULL, none != NULL,
            sizeof(m.S), sizeof(m.U))
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class EmptyAnon(unittest.TestCase):
    def run_pxdgen(self, out, argv):
        proc = run_cli(["-x", "c", "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv):
        out = tempfile.mkdtemp(prefix="pxdgen-empty-anon-")
        try:
            return self.run_pxdgen(out, argv)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: `ctypedef struct struct (unnamed at <path>):`
        # and `cdef union union (unnamed at <path>):` before the named
        # declarations.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN]),
                         {"main.pxd": MAIN_PXD})

    def test_directory_mode(self):
        files = self.generate(["-p", CASE_DIR, "-P", CASE_DIR, "-r", "-w",
                               os.path.join(CASE_DIR, "**"), MAIN])
        self.assertEqual(files, {"main.pxd": MAIN_PXD})

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-empty-anon-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_empty_anon.pyx")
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
