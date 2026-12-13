"""
Tests for multi-dimensional constant array order (qemu:U165).

`int g[2][3]` was declared `int g[3][2]`: a run of constant-array
levels was spelled innermost dimension first, by full_type_repr (the
field, global and typedef declarations) and by get_underlying_type (the
token behind an anonymous enum's retyped declaration).  A constant-array
run is now spelled outermost dimension first, as C declares it; the
pointer/array interleaving around a run is unchanged, and the D31
`__typeof__` cname, which counts the levels, keeps `a[0][0]`.

Run from anywhere: python tests/test_array_dims.py (or
tests/run_tests.py, which also runs these).
"""
import os
import shutil
import tempfile
import unittest

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from test_clang_args import read_tree, run_cli

__all__ = ["ArrayDims"]

CASE_DIR = os.path.join(FIXTURES_DIR, "array_dims")
MAIN = os.path.join(CASE_DIR, "main.h")

C_PXD = """
cdef extern from "main.h":
    const int AD_A
    const int AD_B
    ctypedef struct pxdgen_anon_S_0 "__typeof__(((struct S *)0)->a[0][0])":
        int x
    struct S:
        int g[2][3]
        unsigned int e[2][3]
        pxdgen_anon_S_0 a[2][3]
    extern int m[2][3]
    ctypedef int[2][3][4] t3


"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class ArrayDims(unittest.TestCase):
    def generate(self, argv, lang="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-array-dims-")
        try:
            proc = run_cli(["-x", lang, "-o", out, "-j", "1"] + INCLUDES + argv)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertNotIn("Traceback", proc.stderr)
            return read_tree(out)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before the fix: `int g[3][2]`, `unsigned int e[3][2]`,
        # `pxdgen_anon_S_0 a[3][2]`, `extern int m[3][2]` and
        # `ctypedef int[4][3][2] t3`.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN]),
                         {"main.pxd": C_PXD})


if __name__ == "__main__":
    unittest.main()
