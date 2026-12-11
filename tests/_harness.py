"""
Shared setup for the PxdGen test suite.

Importing this module makes `_pxdgen` and `pxdgen` importable from the
source tree, configures libclang once for the whole process and offers a
factory for the options namespace PxdGen expects.

Environment (each overrides tests/configuration.ini):

  PXDGEN_LIBCLANG_PATH  directory containing libclang.so
  PXDGEN_TEST_INCLUDE   extra include directories, os.pathsep separated
                        (for example the clang resource include directory)

When no include directory is configured (PXDGEN_TEST_INCLUDE unset or
empty and configuration.ini `include` empty) and a libclang directory is,
the clang resource include directory next to libclang
(`<libclang dir>/clang/<version>/include`) is added, if it exists. A
libclang loaded through the Python bindings does not find it by itself,
so without it every header that reaches <stddef.h> fails with a Fatal
diagnostic and, since F8b, gets no pxd.

The Python bindings (`clang.cindex`) must match the libclang version and
be importable, for example through PYTHONPATH.
"""
import glob
import os
import re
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
    include = split(include)
    if not include and library:
        include = _resource_include(library)
    return library, include, split(search)


def _resource_include(library):
    """
    The clang resource include directory shipped beside libclang.

    @param library: The directory containing libclang.
    @return: [directory] for the highest `clang/<version>/include` that
             exists under it, or [] if there is none.
    """
    def version(path):
        name = os.path.basename(os.path.dirname(path))
        return [int(n) for n in re.findall(r"\d+", name)]

    found = [d for d in glob.glob(os.path.join(library, "clang", "*", "include"))
             if os.path.isdir(d)]
    return [max(found, key=version)] if found else []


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
