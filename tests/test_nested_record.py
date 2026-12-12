"""
Tests for a named record definition nested in a record body (qemu:U138,
qemu:U148).

C puts the tag of `struct S { struct X {...} x; };` in the scope
enclosing S: X is a file-scope type, and clang makes the translation
unit its semantic parent.  The pxd emitted X as a `ctypedef` inside S's
body and named the field `S.X`; Cython rejects both (`Syntax error in C
variable declaration`, `'S' is not a cimported module`).  QEMU's
`struct ARMISARegisters { ... } isar;` inside `struct ArchCPU`
(target/arm/cpu.h), with a file-scope `typedef struct ARMISARegisters
ARMISARegisters;` before it, is the case that found it; that typedef
also made the collector forward the tag, so the pxd declared it twice.

The definition is now hoisted: the namespace declares it under its own
tag, after the definitions nested in it and before the record that
contains it, the record's body keeps only the field, and no forward is
taken.  The nested union, enum, the definition reached through an
anonymous record and the definition without a declarator are the same
case.

A C++ member type (`S::X`) is a different scope: Cython can nest a
declaration in a `cppclass`, which keeps working, but not in a struct
or union body.  There the definition and every declaration naming the
type are commented out with an `unsupported` note.

Run from anywhere: python tests/test_nested_record.py (or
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

__all__ = ["NestedRecord"]

CASE_DIR = os.path.join(FIXTURES_DIR, "nested_record")
MAIN = os.path.join(CASE_DIR, "main.h")

MAIN_PXD = """
cdef extern from "main.h":
    # ctypedef Isar Isar
    ctypedef struct Inner:
        int x
    ctypedef struct Isar:
        unsigned int mvfr0
        unsigned long long idregs[4]
    ctypedef struct Deeper:
        int d
    ctypedef struct Deep:
        Deeper deeper
        int e
    cdef union NU:
        int i
        float f
    cdef enum Mode:
        MODE_A = 0
        MODE_B = 4
    ctypedef struct InAnon:
        int q
    ctypedef struct pxdgen_anon_Outer_0:
        InAnon ia
    ctypedef struct Outer:
        int a
        Inner inner
        Isar isar
        Deep deep
        NU nu
        Mode mode
        pxdgen_anon_Outer_0 anon
        Inner* ip
    # ctypedef Outer Outer
    # ctypedef Inner Inner
    ctypedef struct Lone:
        int l
    ctypedef struct Bare:
        int b
    # ctypedef Bare Bare
    int nested_get(Outer*, Inner*, Isar*, Lone*, Bare*)


"""

# The cppclass case keeps its nested declaration and dotted name; the
# struct case is commented out.  The opaque top-level `In`/`Q` forwards
# predate qemu:U148 and are not pinned here.
CXX_HEADER = """
class C {
public:
    struct In { int z; };
    In in;
    void m();
};
namespace ns {
struct P {
    struct Q { int z; } q;
    int y;
};
void usep(P::Q *q);
}
"""

CXX_STUB = """# distutils: language = c++
# cython: language_level=3
cimport box as m

def probe():
    cdef m.C c
    cdef m.C.In w
    c._in.z = 1
    w.z = 2
    return c._in.z + w.z
"""

STUB = """# cython: language_level=3
cimport main as m

def probe():
    cdef m.Outer o
    cdef m.Inner i
    cdef m.Isar s
    cdef m.Bare b
    o.a = 1
    o.inner.x = 2
    o.isar.mvfr0 = 3
    o.isar.idregs[3] = 4
    o.deep.deeper.d = 5
    o.deep.e = 6
    o.nu.i = 7
    o.mode = m.MODE_B
    o.anon.ia.q = 8
    o.ip = &o.inner
    i.x = 9
    s = o.isar
    b.b = 10
    return (m.nested_get(&o, &i, &s, NULL, &b), o.ip.x, s.idregs[3],
            sizeof(m.Outer), sizeof(m.Inner), sizeof(m.Isar))
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class NestedRecord(unittest.TestCase):
    def run_pxdgen(self, out, argv, language="c"):
        proc = run_cli(["-x", language, "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv):
        out = tempfile.mkdtemp(prefix="pxdgen-nested-record-")
        try:
            return self.run_pxdgen(out, argv)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: opaque top-level forwards of Isar, Inner and
        # Lone, the definitions as `ctypedef` blocks inside Outer, Bare
        # and the anonymous record, and the fields, the typedef and the
        # prototype naming `Outer.Inner`, `Outer.Deep.Deeper`,
        # `Bare.Lone` and `Outer.struct (unnamed at <path>).InAnon`.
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
        out = tempfile.mkdtemp(prefix="pxdgen-nested-record-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_nested_record.pyx")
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

    def cxx_pxd(self, case):
        header = os.path.join(case, "box.hpp")
        with open(header, "w") as f:
            f.write(CXX_HEADER)
        out = os.path.join(case, "out")
        tree = self.run_pxdgen(out, ["-p", case, header], language="c++")
        return out, tree

    def test_cplusplus_member_type(self):
        case = tempfile.mkdtemp(prefix="pxdgen-nested-record-cxx-")
        try:
            _, tree = self.cxx_pxd(case)
        finally:
            shutil.rmtree(case)
        top = tree["box.pxd"]
        ns = tree[os.path.join("ns", "box.pxd")]
        # A cppclass may nest a declaration and Cython names it C.In.
        self.assertIn("    cppclass C:\n"
                      "        ctypedef struct In:\n"
                      "            int z\n"
                      "        C.In _in \"in\"\n", top)
        # A struct may not: the member type is declared nowhere, and the
        # declarations naming it are commented out.
        self.assertIn("    ctypedef struct P:\n"
                      "        # pxdgen: unsupported: C++ member type ns::P::Q"
                      " cannot be declared inside a Cython struct or union\n"
                      "        #  ctypedef struct Q:\n"
                      "        #      int z\n"
                      "        #  struct Q q\n"
                      "        int y\n", ns)
        self.assertIn("    #  void usep(P.Q*)\n", ns)
        for pxd in (top, ns):
            self.assertNotIn("P.Q q", pxd)
            self.assertNotIn("\n        ctypedef struct Q:", pxd)

    def test_cplusplus_cppclass_member_compiles(self):
        case = tempfile.mkdtemp(prefix="pxdgen-nested-record-cxx-cy-")
        try:
            out, _ = self.cxx_pxd(case)
            pyx = os.path.join(out, "use_box.pyx")
            with open(pyx, "w") as f:
                f.write(CXX_STUB)
            cy = subprocess.run([sys.executable, "-m", "cython", "-3", "--cplus",
                                 "-I", out, "-o", pyx[:-len(".pyx")] + ".cpp", pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
        finally:
            shutil.rmtree(case)


if __name__ == "__main__":
    unittest.main()
