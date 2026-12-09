"""
Tests for qemu:U66: no diagnostic outside the collector reaches stdout
unless it was asked for.

- find_namespaces' namespace/class dump prints only under -v (the unit
  tests are in test_utils_loops.py; here the -v threading through the
  command line).
- The import-resolution warnings of utils.get_import_string go to stderr:
  the same-file and module-path cases end to end from headers, the
  no-file case with fake cursors (no header gives a cursor without a file
  on that path).
- Namespace._child_filter's "SKIP attr error" goes to stderr and does not
  re-raise the AttributeError it reports.

Run from anywhere: python tests/test_diagnostics.py (or tests/run_tests.py,
which also runs these).
"""
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from types import SimpleNamespace

import clang.cindex

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from _pxdgen import PxdGen, parse_args
import pxdgen.cursors as cursors
from pxdgen.cursors import Namespace
from pxdgen.extensions import load_extensions
from pxdgen.utils import utils

__all__ = ["NamespaceDumpVerbose", "ImportWarnings", "ChildFilterDiagnostic"]

DIAG_DIR = os.path.join(FIXTURES_DIR, "diagnostics")
NS_DIR = os.path.join(DIAG_DIR, "ns_dump")
SAME_DIR = os.path.join(DIAG_DIR, "same_file")
NOMOD_DIR = os.path.join(DIAG_DIR, "no_module")

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


def run_pxdgen(argv, output=True):
    """Run PxdGen in-process; return (stdout, stderr, {relpath: text})."""
    out_dir = tempfile.mkdtemp(prefix="pxdgen-u66-") if output else None
    stdout, stderr = StringIO(), StringIO()
    try:
        args = INCLUDES + ["-j", "1"] + (["-o", out_dir] if output else []) + argv
        with redirect_stdout(stdout), redirect_stderr(stderr):
            PxdGen(parse_args(args)).run()
        files = {}
        if output:
            for d, _, fs in os.walk(out_dir):
                for f in fs:
                    p = os.path.join(d, f)
                    with open(p) as fh:
                        files[os.path.relpath(p, out_dir)] = fh.read()
        return stdout.getvalue(), stderr.getvalue(), files
    finally:
        if out_dir:
            shutil.rmtree(out_dir)


def namespace_lines(text):
    return [l for l in text.splitlines() if l.startswith("Namespace: ")]


class NamespaceDumpVerbose(unittest.TestCase):
    MAIN = os.path.join(NS_DIR, "main.hpp")
    ARGV = ["-x", "c++", "-p", NS_DIR, "-P", NS_DIR, MAIN]
    DUMP = ["Namespace: outer", "Namespace: inner", "Namespace: Widget"]

    def test_silent_with_output(self):
        stdout, stderr, files = run_pxdgen(self.ARGV)
        self.assertEqual(stdout, "")
        self.assertIn("main.pxd", files)
        self.assertNotIn("Namespace: ", stderr)

    def test_dump_under_verbose(self):
        stdout, _, files = run_pxdgen(["-v"] + self.ARGV)
        self.assertEqual(namespace_lines(stdout), self.DUMP)
        self.assertIn("main.pxd", files)

    def test_no_dump_on_stdout_pxd(self):
        # Without -o the pxd is the stdout; it carries no dump line.
        stdout, _, _ = run_pxdgen(self.ARGV, output=False)
        self.assertIn("int top_fn(int)", stdout)
        self.assertEqual(namespace_lines(stdout), [])


class ImportWarnings(unittest.TestCase):
    def test_same_file(self):
        main = os.path.join(SAME_DIR, "main.h")
        ext = os.path.join(SAME_DIR, "ext.h")
        stdout, stderr, files = run_pxdgen(
            ["-x", "c", "-p", SAME_DIR, "-P", SAME_DIR,
             "-r", "-w", os.path.join(SAME_DIR, "**"), main])
        self.assertEqual(stdout, "")
        self.assertIn(f"Warning: sig_atomic_t <SourceLocation file '{ext}', line 4, column 22> == "
                      f"<SourceLocation file '{ext}', line 3, column 13>",
                      stderr.splitlines())
        self.assertIn("ctypedef sig_atomic_t counter_t", files["main.pxd"])

    def test_module_path_not_found(self):
        mod = os.path.join(NOMOD_DIR, "mod")
        main = os.path.join(mod, "main.h")
        stdout, stderr, files = run_pxdgen(
            ["-x", "c", "-p", mod, "-P", mod,
             "-r", "-w", os.path.join(NOMOD_DIR, "ext.h"), main])
        self.assertEqual(stdout, "")
        self.assertIn("WARN: Could not find module path for "
                      f"{os.path.join(mod, '..', 'ext.h')}", stderr.splitlines())
        self.assertIn("ctypedef int sig_atomic_t\n    ctypedef sig_atomic_t counter_t",
                      files["main.pxd"])

    def test_no_file(self):
        class Loc:
            file = None

            def __str__(self):
                return "<no file>"

        class Fake:
            def __init__(self, name, location):
                self.spelling = name
                self.kind = clang.cindex.CursorKind.TYPEDEF_DECL
                self.location = location
                self.lexical_parent = None

        class File:
            name = "/x/ext.h"

        class FileLoc(Loc):
            file = File()

            def __str__(self):
                return "<ext.h>"

        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            res = utils.get_import_string(Fake("user", Loc()), Fake("sig_atomic_t", FileLoc()),
                                          False, [], None)
        self.assertIsNone(res)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "Warning: No file found for <no file> or <ext.h>\n")


class ChildFilterDiagnostic(unittest.TestCase):
    """The AttributeError path cannot be reached from a header: a real
    cursor's location always has a `file` attribute.  A proxy over a real
    FUNCTION_DECL whose location raises stands in for it."""

    @classmethod
    def setUpClass(cls):
        load_extensions()
        main = os.path.join(NS_DIR, "main.hpp")
        tu = clang.cindex.Index.create().parse(main, ["-x", "c++"] + INCLUDES)
        cls.fn = next(c for c in tu.cursor.get_children() if c.spelling == "top_fn")

    def proxy(self):
        real = self.fn

        class BadLocation:
            @property
            def file(self):
                raise AttributeError("no file here")

        class Proxy:
            location = BadLocation()

            def __getattr__(self, name):
                return getattr(real, name)

        return Proxy()

    def test_attr_error_to_stderr(self):
        stdout, stderr = StringIO(), StringIO()
        fake_self = SimpleNamespace(class_space=False)
        with redirect_stdout(stdout), redirect_stderr(stderr):
            kept = Namespace._child_filter(fake_self, self.proxy())
        self.assertFalse(kept)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(),
                         "SKIP attr error top_fn CursorKind.FUNCTION_DECL: no file here\n")

    def test_safe_attr(self):
        # The diagnostic's attribute reader never raises: an attribute that
        # raises is rendered by name and exception type.
        class Bad:
            spelling = "ok"

            @property
            def kind(self):
                raise ValueError("unknown kind")

        self.assertEqual(cursors._safe_attr(Bad(), "spelling"), "ok")
        self.assertEqual(cursors._safe_attr(Bad(), "kind"), "<kind: ValueError>")
        self.assertEqual(cursors._safe_attr(Bad(), "location"), "<location: AttributeError>")


if __name__ == "__main__":
    unittest.main()
