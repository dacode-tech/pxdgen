"""
Tests for a standard-library name declared in a parsed header that has no
module path (qemu:U103).

`-r -w ../ext.h` with `-p`/`-P mod/` parses ext.h, which lies outside
every search path.  ext.h declares `typedef int sig_atomic_t`, a name in
STD_IMPORTS, so the collector requires it as a standard import.  Because
ext.h is a parsed header, import_strings resolved it against ext.h's own
pxd; ext.h has no module path, so get_import_string warned and wrote no
import.  A typedef (`typedef sig_atomic_t counter_t`), a struct field or a
variable naming the type then left Cython an unknown identifier: the
cimport failed with `'sig_atomic_t' is not a type identifier`.

The chosen outcome (user decision, option (a)) is a declaration or an
import, not a failure.  File mode cimports the same declaration from libc
(ext.h not parsed), and D15 says a `-r`/`-w` run declares what file mode
declares, so the header without a module path takes the libc cimport too:
the `-r -w` output equals the file-mode output.

The direct use `void direct_set(sig_atomic_t)` loaded before the fix
(Cython accepts an unknown extern parameter type and the C includes the
header); it is pinned loadable, not rejected.

The guards: a name the namespace already declares (the U54 closure's
`ctypedef int sig_atomic_t`, the U66 `no_module` and `same_file` shapes)
gets no libc cimport beside it, and a header with a module path keeps its
cimport from its own pxd.

A pointer typedef forwarded from a parsed sibling that has a module path
(`typedef sig_atomic_t *counter_p;` beside `typedef int sig_atomic_t;`,
qemu:U147) resolves the import against its importer in the same file:
get_import_string writes none, and the namespace does not declare the
name either.  The same libc cimport is written, under the same guards.

Run from anywhere: python tests/test_std_import_decl.py (or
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

__all__ = ["StdImportDecl"]

CASE_DIR = os.path.join(FIXTURES_DIR, "std_import_decl")
MOD_DIR = os.path.join(CASE_DIR, "mod")
EXT = os.path.join(CASE_DIR, "ext.h")
POSITIONS = os.path.join(MOD_DIR, "positions.h")
DIRECT = os.path.join(MOD_DIR, "direct.h")
DIAG_DIR = os.path.join(FIXTURES_DIR, "diagnostics")
SAME_DIR = os.path.join(CASE_DIR, "same_file")
SAME_MAIN = os.path.join(SAME_DIR, "main.h")

SAME_PXD = """from libc.signal cimport sig_atomic_t as sig_atomic_t

cdef extern from "main.h":
    ctypedef sig_atomic_t* counter_p
    void same_file_set(counter_p)


"""

SAME_STUB = """# cython: language_level=3
cimport main as m

def probe():
    cdef m.sig_atomic_t v = 1
    cdef m.counter_p p = &v
    m.same_file_set(p)
    return (p[0], sizeof(m.counter_p))
"""

POSITIONS_PXD = """from libc.signal cimport sig_atomic_t as sig_atomic_t

cdef extern from "positions.h":
    ctypedef sig_atomic_t counter_t
    ctypedef struct Holder:
        sig_atomic_t x
    # ctypedef Holder Holder
    extern sig_atomic_t pos_flag
    counter_t pos_get(Holder*)


"""

DIRECT_PXD = """from libc.signal cimport sig_atomic_t as sig_atomic_t

cdef extern from "direct.h":
    void direct_set(sig_atomic_t)


"""

STUB = """# cython: language_level=3
cimport positions as m
cimport direct as d

def probe():
    cdef m.counter_t c = m.pos_get(NULL)
    cdef m.Holder h
    h.x = m.pos_flag
    d.direct_set(h.x)
    return (c, h.x, sizeof(m.counter_t))
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class StdImportDecl(unittest.TestCase):
    def run_pxdgen(self, out, argv, silent=True):
        proc = run_cli(["-x", "c", "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        if silent:
            # Before the fix: WARN: Could not find module path for .../ext.h
            self.assertNotIn("WARN", proc.stderr)
        return read_tree(out)

    def generate(self, argv, silent=True):
        out = tempfile.mkdtemp(prefix="pxdgen-std-import-decl-")
        try:
            return self.run_pxdgen(out, argv, silent)
        finally:
            shutil.rmtree(out)

    @staticmethod
    def rw(header):
        return ["-p", MOD_DIR, "-P", MOD_DIR, "-r", "-w", EXT, header]

    @staticmethod
    def file_mode(header):
        return ["-p", MOD_DIR, "-P", MOD_DIR, header]

    def test_resolved_positions_import(self):
        # Before the fix: no import line, and the typedef, the field and
        # the variable named an undeclared sig_atomic_t.
        self.assertEqual(self.generate(self.rw(POSITIONS)),
                         {"positions.pxd": POSITIONS_PXD})

    def test_direct_parameter_control(self):
        self.assertEqual(self.generate(self.rw(DIRECT)),
                         {"direct.pxd": DIRECT_PXD})

    def test_equals_file_mode(self):
        # D15: -r -w changes which files are generated, not what each
        # one declares.
        for header in (POSITIONS, DIRECT):
            with self.subTest(header=os.path.basename(header)):
                self.assertEqual(self.generate(self.rw(header)),
                                 self.generate(self.file_mode(header)))

    def test_module_path_keeps_own_import(self):
        # Control: with -P over the case directory ext.h has a module
        # path, and the import names its own pxd, as before.
        files = self.generate(["-p", CASE_DIR, "-P", CASE_DIR,
                               "-r", "-w", EXT, POSITIONS])
        pxd = files[os.path.join("mod", "positions.pxd")]
        self.assertTrue(pxd.startswith("from ext cimport sig_atomic_t\n"), pxd)
        self.assertNotIn("libc", pxd)

    def test_declared_name_not_imported(self):
        # The U66 shapes: the closure of counter_t declares sig_atomic_t
        # itself (Forward_Decl 2.2), so no libc cimport is added beside
        # it.  no_module: ext.h has no module path (its warning is kept);
        # same_file: it has one, and the same-file import is not written.
        mod = os.path.join(DIAG_DIR, "no_module", "mod")
        same = os.path.join(DIAG_DIR, "same_file")
        cases = {
            "no_module": ["-p", mod, "-P", mod, "-r", "-w",
                          os.path.join(DIAG_DIR, "no_module", "ext.h"),
                          os.path.join(mod, "main.h")],
            "same_file": ["-p", same, "-P", same, "-r", "-w",
                          os.path.join(same, "**"), os.path.join(same, "main.h")],
        }
        for name, argv in cases.items():
            with self.subTest(case=name):
                pxd = self.generate(argv, silent=False)["main.pxd"]
                self.assertIn("    ctypedef int sig_atomic_t\n"
                              "    ctypedef sig_atomic_t counter_t\n", pxd)
                self.assertNotIn("cimport", pxd)

    @staticmethod
    def same_file(header=SAME_MAIN):
        return ["-p", SAME_DIR, "-P", SAME_DIR, "-r", "-w",
                os.path.join(SAME_DIR, "**"), header]

    def test_same_file_pointer_alias_import(self):
        # qemu:U147.  Before the fix: no import line, and counter_p named
        # an undeclared sig_atomic_t.  The same-file warning of
        # get_import_string is kept (stderr only).
        self.assertEqual(self.generate(self.same_file(), silent=False),
                         {"main.pxd": SAME_PXD})

    def test_same_file_equals_file_mode(self):
        self.assertEqual(self.generate(self.same_file(), silent=False),
                         self.generate(["-p", SAME_DIR, "-P", SAME_DIR,
                                        SAME_MAIN]))

    def test_same_file_stub_compiles(self):
        self.compile_stub(self.same_file(), SAME_STUB, SAME_DIR)

    def compile_stub(self, argv, stub, include):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-std-import-decl-cy-")
        try:
            self.run_pxdgen(out, argv, silent=False)
            pyx = os.path.join(out, "use_std_import_decl.pyx")
            with open(pyx, "w") as f:
                f.write(stub)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", include,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-std-import-decl-cy-")
        try:
            # Not silent: the check is that the output loads.
            self.run_pxdgen(out, self.rw(POSITIONS), silent=False)
            self.run_pxdgen(out, self.rw(DIRECT), silent=False)
            pyx = os.path.join(out, "use_std_import_decl.pyx")
            with open(pyx, "w") as f:
                f.write(STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", MOD_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
