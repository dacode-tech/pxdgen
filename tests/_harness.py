"""
Shared setup for the PxdGen test suite.

Importing this module makes `_pxdgen` and `pxdgen` importable from the
source tree, configures libclang once for the whole process and offers a
factory for the options namespace PxdGen expects.

Environment (each overrides tests/configuration.ini):

  PXDGEN_LIBCLANG_PATH  directory containing libclang.so
  PXDGEN_TEST_INCLUDE   extra include directories, os.pathsep separated
                        (for example the clang resource include directory)

The Python bindings (`clang.cindex`) must match the libclang version and
be importable, for example through PYTHONPATH.
"""
import os
import sys
from argparse import Namespace
from configparser import ConfigParser

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(TESTS_DIR)
FIXTURES_DIR = os.path.join(TESTS_DIR, "fixtures")

SOURCE_PATHS = (os.path.join(ROOT_DIR, "scripts"), os.path.join(ROOT_DIR, "src"))

for _p in SOURCE_PATHS:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import clang.cindex  # noqa: E402


def _config():
    cfg = ConfigParser()
    cfg.read(os.path.join(TESTS_DIR, "configuration.ini"))
    section = cfg["Clang"] if "Clang" in cfg else {}

    library = os.environ.get("PXDGEN_LIBCLANG_PATH", section.get("library", ""))
    include = os.environ.get("PXDGEN_TEST_INCLUDE", section.get("include", ""))
    search = section.get("search_path", "")
    split = (lambda v: [p for p in v.split(os.pathsep) if p])
    return library, split(include), split(search)


LIBCLANG_PATH, EXTRA_INCLUDE, SEARCH_PATH = _config()

# libclang's library path can be set only once per process, before first
# use; PxdGen would set it again for every instance. Set it here and keep
# `libs` empty in the options so several runs can share one process.
if LIBCLANG_PATH and not clang.cindex.Config.loaded:
    clang.cindex.Config.set_library_path(LIBCLANG_PATH)


def make_opts(**overrides) -> Namespace:
    """
    Build the options namespace PxdGen expects, with every attribute the
    command line parser would set.

    @param overrides: Attribute values to replace.
    @return: The options.
    """
    opts = Namespace(
        header='',
        output='',
        relpath='',
        recursive=False,
        whitelist=[],
        language='',
        defines=[],
        include=list(EXTRA_INCLUDE),
        include_headers=[],
        libs=None,
        project_search_path=list(SEARCH_PATH),
        verbose=True,
        flags=[],
        nproc=1,
        clang_passthrough=[],
    )
    for key, value in overrides.items():
        setattr(opts, key, value)
    return opts
