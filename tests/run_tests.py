import sys
import unittest
from os import chdir, getcwd, unlink
from os.path import join, isfile, isdir
from subprocess import run, STDOUT, PIPE
from typing import List, Tuple

from _harness import TESTS_DIR, make_opts
from _pxdgen import PxdGen
from test_clang_args import *  # noqa: F401,F403 - one command runs every suite
from test_classify import *  # noqa: F401,F403
from test_utils_loops import *  # noqa: F401,F403
from test_macros import *  # noqa: F401,F403
from test_diagnostics import *  # noqa: F401,F403
from test_anon_enum import *  # noqa: F401,F403
from test_record_scope import *  # noqa: F401,F403
from test_int128 import *  # noqa: F401,F403
from test_std_named import *  # noqa: F401,F403
from test_std_import_decl import *  # noqa: F401,F403
from test_empty_anon import *  # noqa: F401,F403
from test_nested_record import *  # noqa: F401,F403
from test_anon_member import *  # noqa: F401,F403
from test_bare_struct import *  # noqa: F401,F403
from test_child_filter_scope import *  # noqa: F401,F403
from test_array_dims import *  # noqa: F401,F403
from test_anon_typedef import *  # noqa: F401,F403


TEST_CODE = """{}
cdef extern from "<stdio.h>":
    int puts(const char* s)

def foo():
    puts("Hello world!")
"""

TEST_PYX = "unittest.pyx"


def cythonize(base: str, imports: List[Tuple[str, List[str]]], use_cpp: bool = False) -> Tuple[int, str]:
    save = getcwd()
    imports = '\n'.join(f"from {pxd} cimport {', '.join(values)}" for pxd, values in imports)
    cython = TEST_CODE.format(imports)
    chdir(join('.', "output", base))

    if use_cpp:
        cython = "# distutils: language = c++\n\n" + cython

    try:
        with open(TEST_PYX, 'w') as file:
            file.write(cython)
        # The plain compiler needs only Cython; the `cythonize` front end
        # also needs distutils/setuptools, which Python >= 3.12 lacks.
        cmd = [sys.executable, "-m", "cython", "-3"]
        if use_cpp:
            cmd.append("--cplus")
        proc = run(cmd + [TEST_PYX], stdout=PIPE, stderr=STDOUT, text=True)
        return proc.returncode, proc.stdout
    finally:
        for generated in ("unittest.c", "unittest.cpp"):
            if isfile(generated):
                unlink(generated)
        chdir(save)


def setUpModule():
    global _saved_cwd
    _saved_cwd = getcwd()
    chdir(TESTS_DIR)


def tearDownModule():
    chdir(_saved_cwd)


# Generator defects present before R1 (fork @ 246b7af + the cursors.py
# `# F:` edit, libclang 23.1.7). R1 does not change generated output, so
# these stay expected failures until a fix stage turns them green; an
# unexpected success then fails the run.
#   B1: C++ class templates abort rendering with NotImplementedError
#       ("Abstract method `lines` ... TEMPLATE_TYPE_PARAMETER"); most .pxd
#       files are never written.
#   B2: C recursive mode (-r -w) on cxml writes cxml/cxml.pxd without
#       cxml_parse_xml and no package __init__.pxd for the C namespace, so
#       `from cxml cimport cxml_parse_xml` cannot resolve.
DEFECT_B1 = "B1: C++ template parameter rendering raises NotImplementedError"
DEFECT_B2 = "B2: cxml recursive C output lacks cxml_parse_xml and __init__.pxd"


class TestHarnessIncludes(unittest.TestCase):
    """
    The include directories make_opts provides resolve <stddef.h>.

    Without the clang resource include directory every header reaching
    <stddef.h> fails with a Fatal diagnostic and, since F8b, gets no pxd;
    the TestHeaders expected failures would then fail on that instead of
    on DEFECT_B1/B2. This test is not an expected failure, so a lost
    resource directory fails loudly here.
    """

    def test_stddef_resolves(self):
        out = join(TESTS_DIR, "output", "harness")
        opts = make_opts(header=join(TESTS_DIR, "fixtures", "harness", "uses_stddef.h"),
                         relpath=join(TESTS_DIR, "fixtures", "harness"),
                         output=out, language="c")
        self.assertEqual(0, PxdGen(opts).run(),
                         "<stddef.h> not found: set PXDGEN_TEST_INCLUDE to the clang "
                         "resource include directory")
        self.assertTrue(isfile(join(out, "uses_stddef.pxd")))


class TestHeaders(unittest.TestCase):
    def setUp(self):
        self.opts = make_opts()

    @unittest.expectedFailure  # DEFECT_B1
    def test_basic_cplusplus(self):
        self.opts.header = "./cplusplus.hpp"
        self.opts.output = "./output/cplusplus"
        self.opts.language = "c++"
        self.opts.flags.append("defines")
        PxdGen(self.opts).run()
        rc, out = cythonize("cplusplus",
                            [("Foo", ["A", "Action", "SizedRef"]),
                             ("Bar", ["BarInt"]),
                             ("Bar.Baz", ["get_dataset"])], True)
        print(out)
        self.assertEqual(0, rc)

    @unittest.expectedFailure  # DEFECT_B1
    def test_gzip(self):
        self.opts.relpath = "./gzip/include"
        self.opts.include.append("./gzip/include")
        self.opts.header = "./gzip/include/gzip"
        self.opts.output = "./output/gzip"
        self.opts.language = "c++"
        PxdGen(self.opts).run()
        rc, out = cythonize("gzip", [("gzip", ["Compressor", "Decompressor", "is_compressed"])], True)
        print(out)
        self.assertEqual(0, rc)

    @unittest.expectedFailure  # DEFECT_B2
    def test_cxml(self):
        self.opts.relpath = "./cxml"
        self.opts.include.append("./cxml")
        self.opts.header = "./cxml/cxml/cxml.h"
        self.opts.output = "./output/cxml"
        self.opts.recursive = True
        self.opts.whitelist.append("./cxml/**/*")
        PxdGen(self.opts).run()
        rc, out = cythonize("cxml", [("cxml", ["cxml_parse_xml"])])
        print(out)
        self.assertEqual(0, rc)

    @unittest.skipUnless(isdir(join(TESTS_DIR, "openssl")), "tests/openssl not checked out")
    def test_openssl(self):
        self.opts.relpath = "./openssl"
        self.opts.include.append("./openssl")

        self.opts.header = "./openssl/openssl"
        self.opts.output = "./output/openssl/openssl"
        PxdGen(self.opts).run()

        self.opts.header = "./openssl/internal"
        self.opts.output = "./output/openssl/internal"
        PxdGen(self.opts).run()

        self.opts.header = "./openssl/crypto"
        self.opts.output = "./output/openssl/crypto"
        PxdGen(self.opts).run()

    @unittest.skipUnless(isdir(join(TESTS_DIR, "eigen")), "tests/eigen not checked out")
    def test_eigen(self):
        self.opts.relpath = "./eigen"
        self.opts.include.append("./eigen")
        self.opts.header = "./eigen/Jacobi"
        self.opts.output = "./output/eigen"
        self.opts.recursive = True
        self.opts.language = "c++"
        self.opts.whitelist.append("./eigen/src/Jacobi/*")
        PxdGen(self.opts).run()


if __name__ == "__main__":
    unittest.main()
