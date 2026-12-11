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
pointer, array, `_Atomic`, or a function pointer's parameter or result,
with or without a prototype) cannot be named in Cython, and a narrower
stand-in would truncate the values Cython copies, so those declarations
are rejected (commented out).

The mapping is declaration-layer only: Cython's arithmetic conversions
rank the typedef as `long long`, so `x + <uint64_t>y` is typed
`uint64_t` and its Python conversion truncates the 128-bit sum.  The
safe idiom casts the other operand to the 128-bit typedef
(`x + <Int128>y`); ARITH_STUB pins it, built and run.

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
        #  __int128 (*)() knr
        #  _Atomic(__int128) atomic
    # ctypedef Raw Raw
    #  unsigned __int128 raw_fn(__int128)
    #  __int128 (*)() raw_knr
    #  ctypedef __int128 (*)() raw_knr_t
    #  _Atomic(__int128) raw_atomic
    #  _Atomic(unsigned __int128) * raw_atomic_ptr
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

# The safe mixed-width idiom: the 64-bit operand is cast to the 128-bit
# typedef, so Cython types each expression as Int128/UInt128 and converts
# the full result.  Only types are used, so the module links without the
# header's functions.
ARITH_STUB = """# cython: language_level=3
from libc.stdint cimport int64_t, uint64_t
cimport int128 as m

def add(object a, uint64_t u, int64_t s):
    cdef m.Int128 x = a
    return x + <m.Int128>u, x + <m.Int128>s, x - <m.Int128>u

def uadd(object a, uint64_t u):
    cdef m.UInt128 x = a
    return x + <m.UInt128>u

def width():
    return sizeof(m.Int128), sizeof(m.UInt128), sizeof(m.Wide)
"""

ARITH_CHECK = """
import use_arith as t
big = 2 ** 100
assert t.add(big, 1, -1) == (big + 1, big - 1, big - 1), t.add(big, 1, -1)
assert t.add(-big, 2 ** 64 - 1, 5) == (-big + 2 ** 64 - 1, -big + 5,
                                       -big - 2 ** 64 + 1)
assert t.uadd(2 ** 127, 2 ** 63) == 2 ** 127 + 2 ** 63
assert t.width() == (16, 16, 16), t.width()
print("ok")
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

    def test_arith_cast_round_trip(self):
        # Builds and imports the stub with the host compiler and Python
        # headers only (no new dependency); a >64-bit value must survive.
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-int128-arith-")
        try:
            self.run_pxdgen(out, INT128)
            pyx = os.path.join(out, "use_arith.pyx")
            with open(pyx, "w") as f:
                f.write(ARITH_STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            ext = os.path.join(out, "use_arith" +
                               sysconfig.get_config_var("EXT_SUFFIX"))
            c = subprocess.run([cc, "-shared", "-fPIC", "-O1",
                                "-I", INT128_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                "-o", ext, target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            run = subprocess.run([sys.executable, "-c", ARITH_CHECK],
                                 cwd=out, capture_output=True, text=True,
                                 timeout=300)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout, "ok\n")
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
