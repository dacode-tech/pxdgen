"""
Tests for the clang argument mapping: the repeatable --clang-arg
passthrough and the pinned behaviour of -I/-D/-i/-x/-P.

Run from anywhere: python tests/test_clang_args.py (or tests/run_tests.py,
which also runs these).
"""
import multiprocessing
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO

from _harness import FIXTURES_DIR, LIBCLANG_PATH, SOURCE_PATHS, make_opts
from _pxdgen import PxdGen, parse_args, normalize_clang_args

__all__ = ["NormalizeArgv", "ArgvToClangArgs", "PassthroughEffect", "LegacyArgs",
           "PoolPath", "SafeFlag"]

X86_64 = platform.machine().lower() in ("x86_64", "amd64")

PROBE_DIR = os.path.join(FIXTURES_DIR, "clang_args")
PROBE = os.path.join(PROBE_DIR, "probe.h")
LEGACY_DIR = os.path.join(FIXTURES_DIR, "legacy_args")
LEGACY = os.path.join(LEGACY_DIR, "legacy.h")


def clang_args_for(argv):
    """The clang argv PxdGen builds for a command line (no parse is run)."""
    return PxdGen(parse_args(argv)).clang_args


def read_tree(root):
    """{relative path: text} for every file under root."""
    result = {}
    for base, _, files in os.walk(root):
        for name in files:
            path = os.path.join(base, name)
            with open(path) as f:
                result[os.path.relpath(path, root)] = f.read()
    return result


# Runs the real CLI entry point in a fresh interpreter. argv[1] optionally
# replaces the pool's start method, to exercise workers that are not forked.
CLI_CODE = """
import multiprocessing, sys
import _pxdgen
if sys.argv[1]:
    ctx = multiprocessing.get_context(sys.argv[1])
    _pxdgen._mp_context = lambda: ctx
sys.argv = ["pxdgen"] + sys.argv[2:]
_pxdgen.main()
"""


def run_cli(argv, start_method=""):
    """
    Run pxdgen as a separate process, with -L from the harness.

    @return: subprocess.CompletedProcess with text stdout/stderr.
    """
    paths = list(SOURCE_PATHS)
    if os.environ.get("PYTHONPATH"):
        paths.append(os.environ["PYTHONPATH"])
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1")
    lib = ["-L", LIBCLANG_PATH] if LIBCLANG_PATH else []
    return subprocess.run([sys.executable, "-c", CLI_CODE, start_method] + lib + argv,
                          env=env, capture_output=True, text=True, timeout=300)


def generate(argv, cwd=None):
    """
    Run the CLI options in-process (-j 1) into a temporary directory.

    @return: {relative pxd path: text}
    """
    out = tempfile.mkdtemp(prefix="pxdgen-test-")
    save = os.getcwd()
    try:
        if cwd:
            os.chdir(cwd)
        with redirect_stderr(StringIO()):
            PxdGen(parse_args(argv + ["-j", "1", "-o", out])).run()
        return read_tree(out)
    finally:
        os.chdir(save)
        shutil.rmtree(out)


class NormalizeArgv(unittest.TestCase):
    def test_separate_value_is_joined(self):
        self.assertEqual(normalize_clang_args(["--clang-arg", "-isystem", "--clang-arg", "/x"]),
                         ["--clang-arg=-isystem", "--clang-arg=/x"])

    def test_joined_value_is_kept(self):
        self.assertEqual(normalize_clang_args(["--clang-arg=-O2"]), ["--clang-arg=-O2"])

    def test_other_arguments_untouched(self):
        argv = ["-I", "a", "-D", "X=1", "-ifoo.h", "-x", "c", "h.h"]
        self.assertEqual(normalize_clang_args(argv), argv)

    def test_after_double_dash_untouched(self):
        argv = ["--", "--clang-arg", "-O2"]
        self.assertEqual(normalize_clang_args(argv), argv)

    def test_trailing_flag_left_for_argparse(self):
        self.assertEqual(normalize_clang_args(["h.h", "--clang-arg"]), ["h.h", "--clang-arg"])

    def test_abbreviation_joined_only(self):
        # Only the full spelling is joined. argparse still accepts the
        # abbreviation `--clang=VALUE`, but `--clang VALUE` with a VALUE
        # starting with '-' is rejected (documented in README.md).
        self.assertEqual(parse_args([PROBE, "--clang=-O2"]).clang_passthrough, ["-O2"])
        self.assertEqual(normalize_clang_args(["--clang", "-O2"]), ["--clang", "-O2"])
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            parse_args([PROBE, "--clang", "-O2"])


class ArgvToClangArgs(unittest.TestCase):
    """--clang-arg values reach clang verbatim, in order, after the mapped arguments."""

    def check(self, passthrough_argv, expected_tail):
        args = clang_args_for([PROBE, "-x", "c"] + passthrough_argv)
        self.assertEqual(args, ["-x", "c"] + expected_tail)

    def test_isystem_separate(self):
        self.check(["--clang-arg", "-isystem", "--clang-arg", "/x"], ["-isystem", "/x"])

    def test_isystem_joined(self):
        self.check(["--clang-arg=-isystem/x"], ["-isystem/x"])

    def test_include(self):
        self.check(["--clang-arg=-include", "--clang-arg=a.h"], ["-include", "a.h"])

    def test_std(self):
        self.check(["--clang-arg=-std=gnu11"], ["-std=gnu11"])

    def test_optimize(self):
        self.check(["--clang-arg", "-O2"], ["-O2"])

    def test_m64(self):
        self.check(["--clang-arg=-m64"], ["-m64"])

    def test_pthread(self):
        self.check(["--clang-arg=-pthread"], ["-pthread"])

    def test_undef(self):
        self.check(["--clang-arg=-U", "--clang-arg=X", "--clang-arg=-UY"], ["-U", "X", "-UY"])

    def test_repeated_define(self):
        self.check(["--clang-arg=-DA", "--clang-arg", "-DB=2", "--clang-arg=-DA"],
                   ["-DA", "-DB=2", "-DA"])

    def test_value_with_spaces_and_quotes(self):
        self.check(['--clang-arg=-DCONFIG_TARGET="a b.h"'], ['-DCONFIG_TARGET="a b.h"'])

    def test_after_every_mapped_argument(self):
        args = clang_args_for([PROBE, "--clang-arg=-O2", "-I", "i", "-D", "D",
                               "-i", "h.h", "-P", "p", "-x", "c", "--clang-arg=-m64"])
        self.assertEqual(args, ["-I", "i", "-I", "p", "-include", "h.h", "-D", "D",
                                "-x", "c", "-O2", "-m64"])

    def test_unused_adds_nothing(self):
        self.assertEqual(clang_args_for([PROBE, "-x", "c"]), ["-x", "c"])

    def test_namespace_without_attribute(self):
        opts = make_opts(header=PROBE, language="c", include=[], project_search_path=[])
        del opts.clang_passthrough
        self.assertEqual(PxdGen(opts).clang_args, ["-x", "c"])


class PassthroughEffect(unittest.TestCase):
    """Each passthrough argument changes what clang parses."""

    def declarations(self, *passthrough):
        argv = [PROBE, "-x", "c", "-p", PROBE_DIR]
        for arg in passthrough:
            argv.append(f"--clang-arg={arg}")
        files = generate(argv)
        self.assertEqual(list(files), ["probe.pxd"])
        return files["probe.pxd"]

    def assertEffect(self, marker, *passthrough):
        self.assertNotIn(marker + "(", self.declarations())
        self.assertIn(marker + "(", self.declarations(*passthrough))

    def test_isystem(self):
        self.assertEffect("ok_isystem", "-isystem", os.path.join(PROBE_DIR, "sysinc"))

    def test_isystem_joined(self):
        self.assertEffect("ok_isystem_joined", "-isystem" + os.path.join(PROBE_DIR, "joined"))

    def test_include(self):
        self.assertEffect("ok_include", "-include", os.path.join(PROBE_DIR, "forced.h"))

    def test_std_gnu11(self):
        self.assertEffect("ok_std_gnu11", "-std=gnu11")
        self.assertNotIn("bad_strict_ansi(", self.declarations("-std=gnu11"))

    def test_optimize(self):
        self.assertEffect("ok_optimize", "-O2")

    @unittest.skipUnless(X86_64, "-m64/-m32 effect is checked on x86_64 hosts only")
    def test_m64(self):
        # The x86_64 default is 64-bit; -m64 must keep it, and -m32 proves
        # the architecture flag reaches clang at all.
        self.assertIn("ok_lp64(", self.declarations("-m64"))
        self.assertNotIn("ok_ilp32(", self.declarations("-m64"))
        self.assertIn("ok_ilp32(", self.declarations("-m32"))

    def test_pthread(self):
        self.assertEffect("ok_reentrant", "-pthread")

    def test_undef_after_mapped_define(self):
        on = generate([PROBE, "-x", "c", "-p", PROBE_DIR, "-D", "PXD_UNDEF"])["probe.pxd"]
        off = generate([PROBE, "-x", "c", "-p", PROBE_DIR, "-D", "PXD_UNDEF",
                        "--clang-arg=-UPXD_UNDEF"])["probe.pxd"]
        self.assertIn("ok_not_undefined(", on)
        self.assertNotIn("ok_not_undefined(", off)

    def test_repeated_define(self):
        text = self.declarations("-DPXD_A", "-DPXD_B=1", "-UPXD_B", "-DPXD_B=2")
        self.assertIn("ok_define_a(", text)
        self.assertIn("ok_define_b(", text)


class LegacyArgs(unittest.TestCase):
    """
    Pins -I/-D/-i/-x/-P and their argparse traps as they were before
    --clang-arg. The golden pxd was generated by the unmodified driver
    (fork @ 246b7af + the cursors.py `# F:` edit) with libclang 23.1.7.
    """

    ARGV = ["-x", "c", "-I", "fixtures/legacy_args/inc", "-P", "fixtures/legacy_args",
            "-i", "forced_legacy.h", "-D", "LEGACY_A", "-D", "LEGACY_B=3",
            "fixtures/legacy_args/legacy.h"]

    def test_mapping(self):
        save = os.getcwd()
        os.chdir(os.path.dirname(FIXTURES_DIR))
        try:
            args = clang_args_for(self.ARGV)
        finally:
            os.chdir(save)
        self.assertEqual(args, ["-I", "fixtures/legacy_args/inc", "-I", "fixtures/legacy_args",
                                "-include", "forced_legacy.h",
                                "-D", "LEGACY_A", "-D", "LEGACY_B=3", "-x", "c"])

    def test_golden_output(self):
        with open(os.path.join(LEGACY_DIR, "legacy.pxd.golden")) as f:
            golden = f.read()
        files = generate(list(self.ARGV), cwd=os.path.dirname(FIXTURES_DIR))
        self.assertEqual(files, {"legacy.pxd": golden})

    def test_trap_pthread_is_relpath(self):
        # Unchanged: `-pthread` is still read as `-p thread`.
        self.assertEqual(parse_args([LEGACY, "-pthread"]).relpath, "thread")

    def test_trap_joined_isystem_is_forced_include(self):
        # Unchanged: `-isystem/x` is still read as `-i system/x`.
        opts = parse_args([LEGACY, "-isystem/x"])
        self.assertEqual(opts.include_headers, ["system/x"])
        self.assertEqual(opts.clang_passthrough, [])

    def test_trap_separate_isystem_rejected(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            parse_args([LEGACY, "-isystem", "/x"])

    def test_trap_std_rejected(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            parse_args([LEGACY, "-std=gnu11"])


class PoolPath(unittest.TestCase):
    """
    -j 2 runs the worker pool. Before R1, on Python 3.14 the default
    'forkserver' workers lost the libclang setup and wrote nothing.
    """

    ARGV = ["-x", "c", "-p", os.path.join(FIXTURES_DIR, "pool"), os.path.join(FIXTURES_DIR, "pool")]

    @classmethod
    def setUpClass(cls):
        cls.expected = generate(list(cls.ARGV))

    def check(self, start_method=""):
        out = tempfile.mkdtemp(prefix="pxdgen-pool-")
        try:
            proc = run_cli(self.ARGV + ["-j", "2", "-o", out], start_method)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Error", proc.stderr)
            self.assertEqual(read_tree(out), self.expected)
        finally:
            shutil.rmtree(out)

    def test_in_process_reference(self):
        self.assertEqual(sorted(self.expected),
                         ["a.pxd", "b.pxd", "c.pxd", os.path.join("sub", "d.pxd")])
        self.assertIn("pool_d_t pool_d()", self.expected[os.path.join("sub", "d.pxd")])

    def test_default_start_method(self):
        self.check()

    @unittest.skipUnless("spawn" in multiprocessing.get_all_start_methods(), "no spawn")
    def test_spawn(self):
        self.check("spawn")

    @unittest.skipUnless("forkserver" in multiprocessing.get_all_start_methods(), "no forkserver")
    def test_forkserver(self):
        self.check("forkserver")


class SafeFlag(unittest.TestCase):
    """
    Pins the pre-R1 exit status of -f safe: a clang error ends the worker
    with os._exit(1), no pxd is written, and the run still exits 0. -j 1
    keeps the worker pool for -f safe so this holds. F8 is expected to
    change the status to non-zero; this test changes with it.
    """

    HEADER = os.path.join(FIXTURES_DIR, "safe", "error.h")

    def run_case(self, *extra):
        out = tempfile.mkdtemp(prefix="pxdgen-safe-")
        try:
            proc = run_cli(["-x", "c", "-p", os.path.dirname(self.HEADER), "-o", out]
                           + list(extra) + [self.HEADER])
            return proc, read_tree(out)
        finally:
            shutil.rmtree(out)

    def test_safe_j1(self):
        proc, files = self.run_case("-j", "1", "-f", "safe")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Error", proc.stderr)
        self.assertEqual(files, {})

    def test_safe_j2(self):
        proc, files = self.run_case("-j", "2", "-f", "safe")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Error", proc.stderr)
        self.assertEqual(files, {})

    def test_without_safe_writes(self):
        proc, files = self.run_case("-j", "1")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Error", proc.stderr)
        self.assertEqual(list(files), ["error.pxd"])
        self.assertIn("ok_before(", files["error.pxd"])


if __name__ == "__main__":
    unittest.main()
