"""
Tests for the scope of a record tag first declared inside a record body
(qemu:U118).  `struct S { struct X *p; };` declares X in the enclosing
scope (the translation unit in C, the nearest namespace in C++), not in
S, but its declaration cursor has S as its lexical parent.  The type
reference must render as `X*`, never as `S.X*`, which Cython reads as a
module attribute (`'S' is not a cimported module`).  QEMU's
`CPUState.kvm_dirty_gfns` (`include/hw/core/cpu.h`) is the case that
found it; the 2025 `MachineState.NVDIMMState` hand edit is the same
shape.

A named record definition nested in a record body is hoisted to the
enclosing scope in C and kept as a member type in C++; test_nested_record
covers it (qemu:U138, qemu:U148).  A bare tag still renders as
`ctypedef struct X`, so C code that names X itself needs qemu:U92; the
stub below names only the typedef'd Holder.

Run from anywhere: python tests/test_record_scope.py (or
tests/run_tests.py, which also runs these).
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

__all__ = ["RecordScope"]

SCOPE_DIR = os.path.join(FIXTURES_DIR, "record_scope")
HOLDER = os.path.join(SCOPE_DIR, "holder.h")

HOLDER_PXD = """
cdef extern from "holder.h":
    ctypedef struct Undef:
        pass
    ctypedef struct Later:
        pass
    ctypedef struct InUnion:
        pass
    cdef union pxdgen_anon_Holder_0:
        InUnion* in_union
        long raw
    ctypedef struct Holder:
        int fd
        Undef* undef
        Later* later
        pxdgen_anon_Holder_0 u
    # ctypedef Holder Holder
    ctypedef struct Later:
        int value
    Undef* holder_undef(Holder*)


"""

CXX_HEADER = """
namespace ns {
struct Box {
    struct Inner *inner;
    int x;
};
void take(Inner *p);
}
"""

STUB = """# cython: language_level=3
cimport holder as m

def probe():
    cdef m.Holder h
    h.fd = 1
    h.undef = NULL
    h.later = NULL
    h.u.in_union = NULL
    return (sizeof(h), h.undef == NULL, h.later == NULL,
            h.u.in_union == NULL, m.holder_undef(&h) == NULL)
"""


class RecordScope(unittest.TestCase):
    def run_pxdgen(self, out, language, header, case_dir):
        proc = run_cli(["-x", language, "-p", case_dir, "-o", out,
                        "-j", "1", header])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def test_c_tag_not_dotted(self):
        out = tempfile.mkdtemp(prefix="pxdgen-record-scope-")
        try:
            tree = self.run_pxdgen(out, "c", HOLDER, SCOPE_DIR)
        finally:
            shutil.rmtree(out)
        self.assertEqual(tree, {"holder.pxd": HOLDER_PXD})

    def test_cplusplus_tag_in_namespace(self):
        # C++ declares the tag in the nearest enclosing namespace: Inner
        # is ns::Inner, a sibling of Box, not Box::Inner.
        case = tempfile.mkdtemp(prefix="pxdgen-record-scope-cxx-")
        try:
            header = os.path.join(case, "box.hpp")
            with open(header, "w") as f:
                f.write(CXX_HEADER)
            pxd = "".join(self.run_pxdgen(os.path.join(case, "out"),
                                          "c++", header, case).values())
        finally:
            shutil.rmtree(case)
        self.assertIn('cdef extern from "box.hpp" namespace "ns":\n', pxd)
        self.assertIn("    ctypedef struct Inner:\n        pass\n", pxd)
        self.assertIn("        Inner* inner\n", pxd)
        self.assertIn("    void take(Inner*)\n", pxd)
        self.assertNotIn("Box.Inner", pxd)

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-record-scope-cy-")
        try:
            self.run_pxdgen(out, "c", HOLDER, SCOPE_DIR)
            pyx = os.path.join(out, "use_holder.pyx")
            with open(pyx, "w") as f:
                f.write(STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", SCOPE_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
