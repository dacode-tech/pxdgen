"""
Tests for a union or enum with no tag, named by a typedef (qemu:U160).

`typedef union { int i; float f; } U;` has no `union U` in C, only the
typedef name `U`; the same holds for `typedef enum { A = 1 } E;`.  The
pxd declared them `cdef union U:` and `cdef enum E:`, which Cython
spells `union U` and `enum E`, so a stub naming them failed gcc
(`parameter has incomplete type`).  They are now declared `ctypedef
union U:` and `ctypedef enum E:`, which Cython spells `U` and `E`, as
an anonymous struct behind a typedef already was (`ctypedef struct
ST:`).  A tagged union or enum, with or without a same-name typedef,
keeps the `cdef` form: `union TaggedU`, `union TU` are C names.

qemu:U167: the D31 cname of an anonymous record field of such a union
was reached through `union UT`, which C does not have; it is now
`__typeof__(((UT *)0)->s)`.  A tagged union keeps `union U`
(test_anon_member, test_empty_anon).

C++ is unchanged.

Run from anywhere: python tests/test_anon_typedef.py (or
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

__all__ = ["AnonTypedef"]

CASE_DIR = os.path.join(FIXTURES_DIR, "anon_typedef")
MAIN = os.path.join(CASE_DIR, "main.h")

C_PXD = """
cdef extern from "main.h":
    ctypedef union U:
        int i
        float f
    # ctypedef U U
    ctypedef enum E:
        A = 1
        B = 2
    # ctypedef E E
    ctypedef struct pxdgen_anon_UT_0 "__typeof__(((UT *)0)->s)":
        int a
    ctypedef union UT:
        pxdgen_anon_UT_0 s
        int x
    # ctypedef UT UT
    ctypedef struct pxdgen_anon_ST_0 "__typeof__(((ST *)0)->s)":
        int a
    ctypedef struct ST:
        pxdgen_anon_ST_0 s
    # ctypedef ST ST
    cdef union TaggedU:
        int t
    cdef enum TaggedE:
        TA = 3
    cdef union TU:
        int q
    # ctypedef TU TU
    cdef enum TE:
        TQ = 4
    # ctypedef TE TE
    struct Holder:
        U u
        E e
        UT ut
        ST st
        TaggedU tu
        TaggedE te
        TU tu2
        TE te2
    extern U anon_u
    extern E anon_e
    U anon_get_u(U, E)
    E anon_get_e(E, UT*, ST*, TaggedU*, TaggedE, TU*, TE)


"""

# C++ is not changed by U160/U167: no cname is given there, every
# record is ctypedef'd, and unions and enums keep their headers.
CXX_PXD = """
cdef extern from "main.h":
    cdef union U:
        int i
        float f
    # ctypedef U U
    cdef enum E:
        A = 1
        B = 2
    # ctypedef E E
    ctypedef struct pxdgen_anon_UT_0:
        int a
    cdef union UT:
        pxdgen_anon_UT_0 s
        int x
    # ctypedef UT UT
    ctypedef struct pxdgen_anon_ST_0:
        int a
    ctypedef struct ST:
        pxdgen_anon_ST_0 s
    # ctypedef ST ST
    cdef union TaggedU:
        int t
    cdef enum TaggedE:
        TA = 3
    cdef union TU:
        int q
    # ctypedef TU TU
    cdef enum TE:
        TQ = 4
    # ctypedef TE TE
    ctypedef struct Holder:
        U u
        E e
        UT ut
        ST st
        TaggedU tu
        TaggedE te
        TU tu2
        TE te2
    extern U anon_u
    extern E anon_e
    U anon_get_u(U, E)
    E anon_get_e(E, UT*, ST*, TaggedU*, TaggedE, TU*, TE)


"""

# Every type by value, as a field, an extern variable, a parameter and
# a result: each one is spelled in the generated C.
STUB = """# cython: language_level=3
cimport main as m

cdef m.U pass_u(m.U u):
    return u

cdef m.E pass_e(m.E e):
    return e

cdef m.UT pass_ut(m.UT ut):
    return ut

def probe():
    cdef m.Holder h
    cdef m.U u
    cdef m.E e = m.B
    cdef m.UT ut
    cdef m.ST st
    cdef m.TaggedU tu
    cdef m.TaggedE te = m.TA
    cdef m.TU tu2
    cdef m.TE te2 = m.TQ
    u.i = 1
    u = pass_u(u)
    e = pass_e(e)
    ut.s.a = 2
    ut.x = ut.s.a
    ut = pass_ut(ut)
    st.s.a = 3
    tu.t = 4
    tu2.q = 5
    h.u = u
    h.e = e
    h.ut = ut
    h.st = st
    h.tu = tu
    h.te = te
    h.tu2 = tu2
    h.te2 = te2
    h.ut.s = ut.s
    m.anon_u = m.anon_get_u(h.u, h.e)
    m.anon_e = m.anon_get_e(m.anon_e, &h.ut, &h.st, &h.tu, h.te,
                            &h.tu2, h.te2)
    return (h.u.i, m.anon_u.f, <int>m.anon_e, h.ut.s.a, h.st.s.a,
            sizeof(m.U) + sizeof(m.E) + sizeof(m.UT) + sizeof(m.ST)
            + sizeof(m.TaggedU) + sizeof(m.TaggedE) + sizeof(m.TU)
            + sizeof(m.TE) + sizeof(m.Holder))
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class AnonTypedef(unittest.TestCase):
    def run_pxdgen(self, out, argv, lang="c"):
        proc = run_cli(["-x", lang, "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv, lang="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-anon-typedef-")
        try:
            return self.run_pxdgen(out, argv, lang)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: `cdef union U:`, `cdef enum E:`, `cdef union
        # UT:` and the cname `__typeof__(((union UT *)0)->s)`.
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
        out = tempfile.mkdtemp(prefix="pxdgen-anon-typedef-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_anon_typedef.pyx")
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
            with open(target) as f:
                c_text = f.read()
            # No synthetic name reaches C as a type, and no `union U`,
            # `enum E` or `union UT`.
            for bad in ("pxdgen_anon_UT_0 ", "pxdgen_anon_ST_0 ",
                        "union U ", "union U)", "union U;", "enum E ",
                        "enum E)", "enum E;", "union UT"):
                self.assertFalse(bad in c_text, f"{bad!r} in the C")
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
