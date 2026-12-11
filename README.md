# PxdGen

PxdGen is a tool which uses Clang to convert C/C++ header files to Cython pxd files. It has two modes of operation: single-file mode and directory mode. Single file mode is well suited for C/C++ libraries that consolodate all definitions into a single header, while directory mode is better suited for large projects with many independent headers. There are some examples which use PxdGen on C/C++ libraries in the tests folder.

## Installation

    pip install pxdgen
    
## Requirements

+ [Clang](https://releases.llvm.org/download.html) - The version of libclang.(dll/so/dylib) on your system should match the version of the Python bindings to Clang. If it is not found by the standard library search path on your system, PxdGen allows you to point it to the library with -L.

## Bugs/Limitations

 + Experimental C++ support

## Usage

    usage: pxdgen [-h] [-o OUTPUT] [-p RELPATH] [-r] [-w WHITELIST] [-x LANGUAGE] [-D DEFINES]
                  [-I INCLUDE] [-i INCLUDE_HEADERS] [-L LIBS] [-P PROJECT_SEARCH_PATH] [-v] [-f FLAGS]
                  [-j NPROC] [--clang-arg ARG]
                  header

    A tool that converts C/C++ headers to pxd files

    positional arguments:
      header                Path to C/C++ header file or project directory to parse

    options:
      -h, --help            show this help message and exit
      -o, --output OUTPUT   Path to output file or directory (defaults to stdout)
      -p, --relpath RELPATH
                            Relative path to parse from (defaults to pwd)
      -r, --recursive       Include declarations from all nested headers
      -w, --whitelist-add WHITELIST
                            Add to a whitelist to tune the recursive option
      -x, --language LANGUAGE
                            Force Clang to use the specified language for interpretation
      -D DEFINES            Add a define to Clang's preprocessor
      -I, --include INCLUDE
                            Add a directory to Clang's include path
      -i INCLUDE_HEADERS    Include file by Clang before parsing (clang's -include option)
      -L, --libclang-path LIBS
                            Specify the path to a directory containing libclang and its dependencies
      -P, --project-search-path PROJECT_SEARCH_PATH
                            Project search path for header files
      -v, --verbose         Print the status of the application to stdout
      -f, --flag FLAGS      Set a flag to further tune the program output
      -j, --nproc NPROC     Number of parallel processes to use for parsing headers (1 parses in-
                            process, without a worker pool)
      --clang-arg ARG       Pass ARG to Clang verbatim; repeatable, kept in order and appended after
                            the arguments built from -I/-P/-i/-D/-x. Give each token of a multi-token
                            option separately, e.g. --clang-arg=-isystem --clang-arg=/usr/include

### Passing arbitrary Clang arguments

`-I`, `-P`, `-i`, `-D` and `-x` are mapped to Clang arguments in that order.
Anything else goes through `--clang-arg`, once per argv token:

    pxdgen --clang-arg=-isystem --clang-arg=/opt/include \
           --clang-arg=-std=gnu11 --clang-arg=-pthread --clang-arg=-UNDEBUG header.h

- Each value is passed to Clang unchanged; no shell-style splitting or
  quoting is applied. `--clang-arg=-isystem/opt/include` (one token) and
  `--clang-arg=-isystem --clang-arg=/opt/include` (two tokens) are both valid.
- `--clang-arg VALUE` and `--clang-arg=VALUE` are equivalent, including when
  VALUE starts with `-`. Only the full option name gets this treatment: an
  abbreviation works joined (`--clang=-O2`), but `--clang -O2` is rejected.
- The values follow every mapped argument, in command-line order, so for
  example `-D FOO --clang-arg=-UFOO` leaves `FOO` undefined.
- `--clang-arg` include directories are not project search paths: module
  paths of generated files still come from `-p` and `-P` only.
- Do not pass compiler flags directly. argparse reads them as PxdGen options:
  `-pthread` becomes `-p thread`, `-isystem/x` becomes `-i system/x`, and
  `-std=...`, `-O2`, `-m64` or `-isystem X` are rejected.

### Macros (`-f defines`)

`-f defines` parses the macros of the input header and emits, at best
effort, every object-like macro whose body is a numeric literal as a typed
constant with its value. Any number of balanced parentheses that wrap the
whole body are stripped first, and the literal may carry one leading unary
`+` or `-` (`5`, `-7`, `(5)`, `(-5)`, `((5))`, `(((-0x1F)))`, `+5`).
Comments in the body are ignored (`( /* c */ 5 )`). After the sign
exactly one literal token must remain. The emitted value has no
parentheses, no comments and no unary `+`. The literal is:

- a decimal, octal or hex integer with an optional `u`/`U` and
  `l`/`L`/`ll`/`LL` suffix in either order (`42`, `010`, `0x1F`, `5L`,
  `1UL`, `3LL`, `1ULL`, `0xFFUL`): `const long long` with `ll`/`LL`,
  else `const long`, made `unsigned` by a `u`/`U` suffix or for an
  unsuffixed hex literal, but never when the literal is negated;
- a decimal float with a dot and/or an exponent and an optional
  `f`/`F`/`l`/`L` suffix (`1.5`, `1.`, `.5`, `1e3`, `1E-3`, `2.25f`,
  `1.5L`): `const double`, suffix stripped.

General constant expressions are not evaluated. Every other macro is
dropped: function-like, empty (also a comment-only body, and `()` once
the parentheses are stripped), a string or character literal, an
identifier, several literals (`1 2`), any other operator
(`(M_INT << 2)`, `(~0ULL)`, `(1 | 2)`, `-(5)`, `+(5)`, `+-5`, `--5`),
unbalanced or non-wrapping parentheses (`((5)`, `(1) + (2)`), or an
invalid literal such as `123f`. No macro is dropped silently: each one is
reported as a warning on stderr, independent of `-v`, once per macro in
source order:

    [PxdGen] warning: dropped macro NAME (REASON) at FILE:LINE

REASON is `function-like`, `empty`, `string` or `non-numeric`. With `-o`
nothing is written to stdout. A header whose macros are all dropped still
gets a pxd with an empty `cdef extern` block. A header that is skipped
(no module path under `-p`/`-P`) reports nothing. Without `-f defines` no
macro is parsed and nothing is reported.

### Errors and exit status

A header whose Clang parse reports an Error or Fatal diagnostic (a missing
include, a syntax error) fails: the diagnostic is printed on stderr, no
pxd is written for it and nothing is printed for it on stdout. An
exception while processing a header fails it the same way, with the
traceback on stderr. The other headers are still processed, and the run
then exits with status 1. A pxd is written to a temporary file and moved
into place only when its header succeeds, so a failure leaves no partial
file. With `-f safe` and `-j 1` the run stops at the first failed header
and the remaining headers are not parsed. With a pool (`-j` above 1) every
header is normally dispatched to the workers up front: those finish and
write their own pxds, and only work still queued is cancelled. Either way
the failed header gets no pxd and the run exits with status 1.

### Worker processes

With `-j` above 1, headers are parsed in a process pool.
On Linux the pool uses the `fork` start method, as it did by default before
Python 3.14. Other platforms keep their default (`spawn` on macOS), and each
worker repeats the `-L` libclang setup.

## Tests

The suite needs libclang and Python bindings of the same version, and Cython:

    PYTHONPATH=<llvm>/python \
    PXDGEN_LIBCLANG_PATH=<llvm>/lib \
    PXDGEN_TEST_INCLUDE=<llvm>/lib/clang/<major>/include \
    python tests/run_tests.py

`PXDGEN_LIBCLANG_PATH` and `PXDGEN_TEST_INCLUDE` override `library` and
`include` in `tests/configuration.ini`. When no include directory is
configured, the clang resource include directory beside libclang
(`<libclang dir>/clang/<version>/include`) is used if it exists, so
`PXDGEN_TEST_INCLUDE` is needed only for another layout;
`TestHarnessIncludes` fails if `<stddef.h>` still does not resolve. `tests/test_clang_args.py` runs the
argument tests alone. The `openssl` and `eigen` cases are skipped unless
those trees are checked out under `tests/`.
