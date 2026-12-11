"""
Tests for the host 128-bit integer mapping (qemu:U119).  Cython has no
128-bit integer type and rejects `__int128` (`'__int128' is not a type
identifier`).  A typedef whose underlying type is `__int128` or
`unsigned __int128` -- the compiler's builtin `__int128_t` and
`__uint128_t`, or a header's own typedef -- renders as
`ctypedef long long X` or `ctypedef unsigned long long X`.  Inside a
`cdef extern` block only the general kind of a ctypedef matters: the C
code Cython generates names the typedef, so the C compiler keeps the
real 128-bit size, alignment and calling convention.  QEMU's
`typedef __int128_t Int128;` (`include/qemu/int128.h`), used by value
in `include/system/memory.h`, is the case.

The keyword spelled without a typedef (a field, parameter, result,
pointer, array or function-pointer parameter) cannot be named in
Cython, and a narrower stand-in would truncate the values Cython
copies, so those declarations are rejected (commented out).

Run from anywhere: python tests/test_int128.py (or tests/run_tests.py,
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

__all__ = ["Int128Mapping"]

INT128_DIR = os.path.join(FIXTURES_DIR, "int128")
INT128 = os.path.join(INT128_DIR, "int128.h")
RAW = os.path.join(INT128_DIR, "raw.h")

INT128_PXD = """
cdef extern from "int128.h":
    ctypedef long long __int128_t
    ctypedef unsigned long long __uint128_t
    ctypedef __int128_t Int128
    ctypedef __uint128_t UInt128
    ctypedef unsigned long long Wide
    ctypedef struct Span:
        Int128 start
        UInt128 mask
        Wide bits
    # ctypedef Span Span
    Int128 span_len(Span, Int128)
    ctypedef int (*span_cb)(Int128, Int128, void*)


"""

RAW_PXD = """
cdef extern from "raw.h":
    ctypedef long long Ok
    #  ctypedef __int128 * RawPtr
    #  ctypedef void (*)(unsigned __int128) raw_cb
    ctypedef struct Raw:
        Ok ok
        #  __int128 value
        #  unsigned __int128[2] arr
    # ctypedef Raw Raw
    #  unsigned __int128 raw_fn(__int128)
    Ok ok_fn(Ok)


"""

STUB = """# cython: language_level=3
cimport int128 as m

cdef int visit(m.Int128 start, m.Int128 length, void *opaque) noexcept:
    return start == length

def probe(object a, object b):
    cdef m.Span s
    cdef m.span_cb cb = visit
    s.start = a
    s.mask = b
    s.bits = b
    return (m.span_len(s, a), s.mask, s.bits, sizeof(m.Int128),
            sizeof(m.__uint128_t), cb(s.start, s.start, NULL))
"""

RAW_STUB = """# cython: language_level=3
cimport raw as m

def probe(object a):
    cdef m.Raw r
    r.ok = a
    return m.ok_fn(r.ok)
"""


def code_lines(pxd):
    """The pxd lines that are not comments."""
    return [line for line in pxd.splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


class Int128Mapping(unittest.TestCase):
    def run_pxdgen(self, out, header):
        proc = run_cli(["-x", "c", "-p", INT128_DIR, "-o", out,
                        "-j", "1", header])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, header):
        out = tempfile.mkdtemp(prefix="pxdgen-int128-")
        try:
            return self.run_pxdgen(out, header)
        finally:
            shutil.rmtree(out)

    def test_typedefs_map(self):
        tree = self.generate(INT128)
        self.assertEqual(tree, {"int128.pxd": INT128_PXD})
        self.assertNotIn("__int128 ", tree["int128.pxd"])
        self.assertNotIn("__int128\n", tree["int128.pxd"])

    def test_raw_keyword_rejected(self):
        tree = self.generate(RAW)
        self.assertEqual(tree, {"raw.pxd": RAW_PXD})
        for line in code_lines(tree["raw.pxd"]):
            self.assertNotIn("__int128", line)

    def cythonize_and_compile(self, header, module, stub):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-int128-cy-")
        try:
            self.run_pxdgen(out, header)
            pyx = os.path.join(out, f"use_{module}.pyx")
            with open(pyx, "w") as f:
                f.write(stub)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-Werror=overflow",
                                "-I", INT128_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)

    def test_stub_compiles(self):
        self.cythonize_and_compile(INT128, "int128", STUB)

    def test_raw_stub_compiles(self):
        self.cythonize_and_compile(RAW, "raw", RAW_STUB)


if __name__ == "__main__":
    unittest.main()
