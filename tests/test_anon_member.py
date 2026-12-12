"""
Tests for C11 anonymous struct and union members (qemu:U154).

A struct or union defined in a C record body without a declarator,
`struct FxS { int kind; union { int ai; float af; }; };`, is an
anonymous member: C makes `ai` and `af` members of FxS.  The pxd
declared the anonymous type under its `pxdgen_anon_` name but gave the
parent none of its members, so `&s.ai` through an `FxS *` failed Cython
(`Cannot convert 'FxS *' to Python object`).  The U7 fixture
`s07_anon_member` is that shape.

The members are now declared in the parent's body, in the anonymous
member's place, recursively through anonymous members nested in it.
The anonymous type is still declared.  A name that would be declared
twice (here only through Cython's keyword renaming, `type` -> `_type`,
since C rejects a duplicate member) leaves the whole anonymous member
commented out under an `unsupported` note.  A C++ anonymous union is
left as it was.

Run from anywhere: python tests/test_anon_member.py (or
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

__all__ = ["AnonMember"]

CASE_DIR = os.path.join(FIXTURES_DIR, "anon_member")
MAIN = os.path.join(CASE_DIR, "main.h")

MAIN_PXD = """
cdef extern from "main.h":
    cdef union pxdgen_anon_FxS_0:
        int ai
        float af
    ctypedef struct pxdgen_anon_FxS_1:
        int x
        int y
    ctypedef struct FxS:
        int kind
        int ai
        float af
        int x
        int y
    # ctypedef FxS FxS
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_0:
        int lo
        int hi
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_1:
        int px
    cdef union pxdgen_anon_Deep_0:
        int lo
        int hi
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    ctypedef struct Deep:
        int a
        int lo
        int hi
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    # ctypedef Deep Deep
    ctypedef struct pxdgen_anon_U_0:
        short h0
        short h1
    cdef union U:
        int w
        short h0
        short h1
    # ctypedef U U
    cdef union pxdgen_anon_Clash_0:
        int _type "type"
        float ftype
    ctypedef struct Clash:
        int _type
        # pxdgen: unsupported: anonymous union member pxdgen_anon_Clash_0 not hoisted: _type already declared
        #  int _type "type"
        #  float ftype
    # ctypedef Clash Clash
    int anon_member_get(FxS*, Deep*, U*, Clash*)


"""

# The same header parsed as C++: unchanged by qemu:U154, the anonymous
# members are not declared in the parent.
CXX_PXD = """
cdef extern from "main.h":
    cdef union pxdgen_anon_FxS_0:
        int ai
        float af
    ctypedef struct pxdgen_anon_FxS_1:
        int x
        int y
    ctypedef struct FxS:
        int kind
    # ctypedef FxS FxS
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_0:
        int lo
        int hi
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_1:
        int px
    cdef union pxdgen_anon_Deep_0:
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    ctypedef struct Deep:
        int a
    # ctypedef Deep Deep
    ctypedef struct pxdgen_anon_U_0:
        short h0
        short h1
    cdef union U:
        int w
    # ctypedef U U
    cdef union pxdgen_anon_Clash_0:
        int _type "type"
        float ftype
    ctypedef struct Clash:
        int _type
    # ctypedef Clash Clash
    int anon_member_get(FxS*, Deep*, U*, Clash*)


"""

# Address-of through a typed pointer forces a compile-time member
# lookup (plain attribute access on a struct value can fall back to a
# Python conversion), as the U7 s07 stub does.
STUB = """# cython: language_level=3
cimport main as m

cdef int probe(m.FxS *s, m.Deep *d, m.U *u, m.Clash *c):
    cdef int *pk = &s.kind
    cdef int *pai = &s.ai
    cdef float *paf = &s.af
    cdef int *px = &s.x
    cdef int *py = &s.y
    cdef int *plo = &d.lo
    cdef int *phi = &d.hi
    cdef long long *pboth = &d.both
    cdef int *ppx = &d.p.px
    cdef short *ph0 = &u.h0
    cdef short *ph1 = &u.h1
    cdef int *pt = &c._type
    pai[0] = pk[0] + px[0] + py[0] + plo[0] + phi[0] + ppx[0] + pt[0]
    paf[0] = <float>pboth[0] + ph0[0] + ph1[0]
    return m.anon_member_get(s, d, u, c)

def run():
    cdef m.FxS s
    cdef m.Deep d
    cdef m.U u
    cdef m.Clash c
    s.ai = 1
    d.lo = 2
    u.h1 = 3
    return probe(&s, &d, &u, &c), sizeof(m.FxS), sizeof(m.Deep), sizeof(m.U)
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class AnonMember(unittest.TestCase):
    def run_pxdgen(self, out, argv, language="c"):
        proc = run_cli(["-x", language, "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv, language="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-anon-member-")
        try:
            return self.run_pxdgen(out, argv, language)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: FxS held only `kind`, Deep only `a`, U only
        # `w`, Clash only `_type`, and pxdgen_anon_Deep_0 lacked lo/hi.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN]),
                         {"main.pxd": MAIN_PXD})

    def test_directory_mode(self):
        files = self.generate(["-p", CASE_DIR, "-P", CASE_DIR, "-r", "-w",
                               os.path.join(CASE_DIR, "**"), MAIN])
        self.assertEqual(files, {"main.pxd": MAIN_PXD})

    def test_cplusplus_unchanged(self):
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN],
                                       language="c++"),
                         {"main.pxd": CXX_PXD})

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-anon-member-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_anon_member.pyx")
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
