"""
Tests for a C struct known by its tag only (qemu:U92).

`struct ClockPortInitElem { ... };` in include/hw/core/qdev-clock.h has
no same-name typedef, so C has `struct ClockPortInitElem` but no
`ClockPortInitElem`.  Every struct was declared `ctypedef struct X:`,
which Cython spells `X` in C, so a stub naming the struct failed the C
compile (`'ClockPortInitElem' undeclared`).  A C struct with no
same-name typedef in the translation unit, defined or only forwarded,
is now declared `struct X:`, which Cython spells `struct X`; a struct
with `typedef struct X X;` before or after its definition, an anonymous
struct behind a typedef and any C++ struct keep `ctypedef struct X:`.

Run from anywhere: python tests/test_bare_struct.py (or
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

__all__ = ["BareStruct"]

CASE_DIR = os.path.join(FIXTURES_DIR, "bare_struct")
MAIN = os.path.join(CASE_DIR, "main.h")

C_PXD = """
cdef extern from "main.h":
    struct BFld:
        pass
    struct BHolder:
        BFld* f
        int n
    struct BUser:
        BHolder h
        BHolder* hp
    ctypedef BHolder[] BHolderArray
    # ctypedef BTyped BTyped
    ctypedef struct BTyped:
        BHolder* h
    ctypedef struct BLate:
        int y
    # ctypedef BLate BLate
    ctypedef struct BAfter:
        int z
    # ctypedef BAfter BAfter
    ctypedef struct BAnon:
        int w
    # ctypedef BAnon BAnon
    struct BTag:
        int v
    ctypedef BTag BOther
    int bare_get(BHolder*, BUser*, BTyped*, BLate*, BAfter*, BAnon*, BOther*)


"""

# C++ gives every struct its own name: nothing is bare.
CXX_PXD = (C_PXD.replace("    struct ", "    ctypedef struct "))

STUB = """# cython: language_level=3
cimport main as m

def probe():
    cdef m.BHolder h
    cdef m.BUser u
    cdef m.BTyped t
    cdef m.BLate l
    cdef m.BAfter a
    cdef m.BAnon n
    cdef m.BOther o
    cdef m.BTag g
    h.f = NULL
    h.n = 1
    u.h = h
    u.hp = &h
    t.h = &u.h
    l.y = 2
    a.z = 3
    n.w = 4
    o.v = 5
    g = o
    return (m.bare_get(&h, &u, &t, &l, &a, &n, &o),
            sizeof(m.BHolder) + sizeof(m.BUser) + sizeof(m.BTag)
            + sizeof(m.BTyped) + sizeof(m.BLate) + sizeof(m.BAfter)
            + sizeof(m.BAnon) + sizeof(m.BOther), g.v)
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class BareStruct(unittest.TestCase):
    def run_pxdgen(self, out, argv, lang="c"):
        proc = run_cli(["-x", lang, "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv, lang="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-bare-struct-")
        try:
            return self.run_pxdgen(out, argv, lang)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: `ctypedef struct BFld:`, `ctypedef struct
        # BHolder:`, `ctypedef struct BUser:` and `ctypedef struct BTag:`.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN]),
                         {"main.pxd": C_PXD})

    def test_directory_mode(self):
        files = self.generate(["-p", CASE_DIR, "-P", CASE_DIR, "-r", "-w",
                               os.path.join(CASE_DIR, "**"), MAIN])
        self.assertEqual(files, {"main.pxd": C_PXD})

    def test_cxx_unchanged(self):
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN],
                                       lang="c++"),
                         {"main.pxd": CXX_PXD})

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-bare-struct-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_bare_struct.pyx")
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
