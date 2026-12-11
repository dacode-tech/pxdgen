#    PxdGen - A C/C++ header conversion tool
#    Copyright (C) 2021  Eric Rowley

#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU General Public License as published by
#    the Free Software Foundation, either version 3 of the License, or
#    (at your option) any later version.

#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU General Public License for more details.

#    You should have received a copy of the GNU General Public License
#    along with this program.  If not, see <https://www.gnu.org/licenses/>.
from __future__ import annotations
import argparse
import sys
import os
import os.path
import glob
import clang.cindex
import multiprocessing
from io import StringIO
import pxdgen.utils as utils
from pxdgen.utils import TabWriter
from pxdgen.cursors import Namespace, block
from colorama import Fore, Style, init as colorama_init
from concurrent.futures import ProcessPoolExecutor, as_completed
colorama_init()


FLAG_EXTRA_DECLS = "includerefs"
FLAG_IMPORT_ALL = "importall"
FLAG_ERROR_EXIT = "safe"
FLAG_SYS_HEADER = "sys"
FLAG_PARSE_DEFINES = "defines"


SEVERITY = {
    0: '',
    1: Fore.WHITE + "Remark" + Fore.RESET,
    2: Fore.YELLOW + "Warning" + Fore.RESET,
    3: Fore.RED + "Error" + Fore.RESET,
    4: Style.BRIGHT + Fore.RED + "Fatal" + Fore.RESET
}


def px_log(*args, source: str = "PxdGen"):
    source = f"[{source}]"
    print(f"{source:.<15}", *args, sep='', file=sys.stderr)


class HeaderFailed(Exception):
    """
    A header whose clang parse reported an Error or Fatal diagnostic.

    Raised by PxdGen._parse_file_write_direct before anything is written
    for the header; the diagnostics themselves are already on stderr.
    Picklable (one string argument), so it crosses the worker pool.
    """


def _write_files(files):
    """
    Write a header's output files all or nothing.

    Each text goes to a temporary file next to its target, which then
    replaces the target (os.replace). If any step raises, the temporaries
    and the targets already replaced by this call are removed before the
    exception propagates, so no partial or partial-set output is left.

    @param files: [(path, text)] in write order.
    """
    staged = []
    done = []
    try:
        for path, text in files:
            directory = os.path.dirname(path)
            if directory and not os.path.isdir(directory):
                os.makedirs(directory, exist_ok=True)
            tmp = f"{path}.{os.getpid()}.tmp"
            staged.append(tmp)
            with open(tmp, "w") as f:
                f.write(text)
        for (path, _), tmp in zip(files, staged):
            os.replace(tmp, path)
            done.append(path)
    except BaseException:
        for p in staged[len(done):] + done:
            try:
                os.remove(p)
            except OSError:
                pass
        raise


def _mp_context():
    """
    Start method for the worker pool.

    Python 3.14 changed the Linux default from 'fork' to 'forkserver'.
    On Linux, request 'fork' again so the workers run exactly as they did
    before 3.14, with the parent's libclang configuration (-L) and Cursor
    extensions inherited. Elsewhere keep the platform default: macOS
    defaults to 'spawn' because fork is unsafe there, and Windows has no
    fork. Workers that are not forked repeat the setup in _init_worker().

    @return: A multiprocessing context, or None for the platform default.
    """
    if sys.platform.startswith("linux"):
        return multiprocessing.get_context("fork")
    return None


def _init_worker(libs):
    """
    Worker initializer: repeat the parent's libclang setup in workers that
    were not forked from it (spawn/forkserver). A no-op in effect for
    forked workers, where the library is already loaded.

    @param libs: The -L directory, or None.
    """
    if libs and not clang.cindex.Config.loaded:
        clang.cindex.Config.set_library_path(libs)
    from pxdgen.extensions import load_extensions
    load_extensions()


class PxdGen:
    def __init__(self, program_options: argparse.Namespace):
        """
        Main class for PxdGen supplementary script. CLI implementation.

        @param program_options: Options supplied to CLI.
        """
        dir_mode = os.path.isdir(program_options.header)
        file_mode = os.path.isfile(program_options.header)
        relpath = program_options.relpath or os.getcwd()

        if not dir_mode and not file_mode:
            exit(f"Unable to find input '{program_options.header}' on the file system")

        if not os.path.isdir(relpath):
            exit(f"Unable to find relative path '{relpath}'")

        if dir_mode and not program_options.output:
            request = input("Detected directory without an output location, are you sure you want to print the results to stdout? [y/n]")

            if request.lower() != 'y':
                exit("Use the `-o` flag to specify an output directory")

        if program_options.output and not os.path.isdir(program_options.output):
            os.makedirs(program_options.output)

        if program_options.libs:
            clang.cindex.Config.set_library_path(program_options.libs)

        clang_args = list()

        if program_options.include:
            for i in program_options.include:
                clang_args.append("-I")
                clang_args.append(i)

        if program_options.project_search_path:
            for i in program_options.project_search_path:
                clang_args.append("-I")
                clang_args.append(i)

        if program_options.include_headers:
            for i in program_options.include_headers:
                clang_args.append("-include")
                clang_args.append(i)

        if program_options.defines:
            for d in program_options.defines:
                clang_args.append("-D")
                clang_args.append(d)

        if program_options.language:
            clang_args += ["-x", program_options.language]

        # --clang-arg: passed verbatim, in command-line order, after every
        # argument mapped above. Callers building the options namespace by
        # hand may omit the attribute.
        clang_args += getattr(program_options, "clang_passthrough", None) or []

        self.clang_args = clang_args
        self.opts = program_options
        self.dir_mode = dir_mode
        self.file_mode = file_mode
        self.relpath = relpath
        self.flags = set(program_options.flags)
        if not self.opts.output:
            self.opts.nproc = 1

        from pxdgen.extensions import load_extensions
        load_extensions()

    def run(self):
        """
        Run the program with parameters supplied in constructor.

        A header whose parse reports a clang Error or Fatal diagnostic, or
        whose processing raises, gets no pxd and no stdout output; the
        other headers are still handled (all of them; with -f safe and -j 1
        none after the first failure, with a pool all already dispatched,
        normally every header).

        @return: 0 if every header succeeded, 1 otherwise.
        """
        if self.opts.recursive and FLAG_EXTRA_DECLS in self.flags:
            exit(f"Recursion (-r) and extra declarations (-f{FLAG_EXTRA_DECLS}) should not be enabled simultaneously")

        to_parse = list()

        # Get the headers to parse
        if self.file_mode:
            to_parse.append(os.path.abspath(self.opts.header))
        elif self.dir_mode:
            for glob_term in ("**/*.h", "**/*.hpp"):
                for header in glob.glob(os.path.join(self.opts.header, glob_term), recursive=True):
                    to_parse.append(os.path.abspath(header))

        # Start the valid headers as what was specified
        valid_headers = set(to_parse)

        if self.opts.verbose:
            px_log(f"PxDGen in {'file mode' if self.file_mode else 'directory mode'} parsing the following header{'s' if len(valid_headers) > 1 else ''}:")

            for h in valid_headers:
                px_log(h)
            px_log()

        # Handle whitelist
        if self.opts.recursive and self.opts.whitelist:
            for w in self.opts.whitelist:
                valid_headers |= set(os.path.abspath(f) for f in glob.glob(w, recursive=True))

        # Context which contains a mapping of namespace->IOStream
        # The IOStream has the text for the __init__.pxd of each
        # namespace
        ctx = dict()
        parse_opts = clang.cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD if FLAG_PARSE_DEFINES in self.flags else 0

        search_paths = self.opts.project_search_path + [self.relpath]
        search_paths = sorted(set(search_paths), reverse=True)

        namespace_aggregator = {}
        # Headers that failed: a clang Error/Fatal diagnostic or a per-file
        # exception. No pxd is written for them, and the run reports a
        # non-zero status once every other header has been handled.
        failed = []
        safe = FLAG_ERROR_EXIT in self.flags

        def merge(file, get_result):
            """
            Merge one header's aggregator lines; record a failure.

            @return: True if the header succeeded.
            """
            try:
                # Each worker returns aggregator info for the namespaces in that file
                per_file_agg = get_result()
            except HeaderFailed as exc:
                failed.append(file)
                px_log(f"Failed: {file}: {exc}; no pxd written")
                return False
            except Exception as exc:
                failed.append(file)
                import traceback
                traceback.print_exception(type(exc), exc, exc.__traceback__)
                px_log(f"Error: file={file}, exc={exc}")
                return False
            # Merge aggregator lines into our global aggregator
            for ns, lines in per_file_agg.items():
                if ns not in namespace_aggregator:
                    namespace_aggregator[ns] = set()
                namespace_aggregator[ns].update(lines)
            return True

        # -f safe: stop at the first failed header. In process (-j 1) the
        # remaining headers are not parsed. The pool normally has every
        # header dispatched already: those finish and write their pxds, and
        # only futures still queued are cancelled.
        skipped = 0

        # In-process path for -j 1: no worker processes, so the parent's
        # libclang configuration and extensions apply directly and tests can
        # call the generator without a process pool.
        if self.opts.nproc == 1:
            for i, file in enumerate(to_parse):
                ok = merge(file, lambda: self._parse_file_write_direct(
                    file, valid_headers, parse_opts, search_paths))
                if not ok and safe:
                    skipped = len(to_parse) - i - 1
                    break
        else:
            with ProcessPoolExecutor(max_workers=self.opts.nproc,
                                     mp_context=_mp_context(),
                                     initializer=_init_worker,
                                     initargs=(self.opts.libs,)) as executor:
                futures = {}
                for file in to_parse:
                    futures[executor.submit(self._parse_file_write_direct,
                                            file, valid_headers, parse_opts, search_paths)] = file

                for fut in as_completed(futures):
                    if fut.cancelled():
                        skipped += 1
                        continue
                    if not merge(futures[fut], fut.result) and safe:
                        for other in futures:
                            other.cancel()

        if skipped:
            px_log(f"Stopped at the first failure (-f {FLAG_ERROR_EXIT}): "
                   f"{skipped} header{'s' if skipped > 1 else ''} not parsed")

        # If output is specified, write out __init__.pxd files for each namespace
        if self.opts.output:
            for space_name, lines in namespace_aggregator.items():
                # skip top-level global c-namespace
                if not space_name:
                    continue
                out_path = os.path.join(self.opts.output, space_name.replace("::", os.path.sep))
                init_file = os.path.join(out_path, "__init__.pxd")

                if not os.path.isdir(out_path):
                    os.makedirs(out_path)

                _write_files([(init_file, "".join(line + '\n' for line in sorted(lines)))])

        if failed:
            px_log(f"{len(failed)} header{'s' if len(failed) > 1 else ''} failed")
            return 1
        return 0

    def _parse_file_write_direct(self, file: str, valid_headers: set, parse_opts: int, search_paths: list[str]):
        """
        Worker function that parses a single file with clang, 
        then writes directly to .pxd on disk (if output is specified),
        or prints to stdout if no output is set.

        Returns a dict { namespace_str: set_of_aggregator_lines }
        so that the main process can generate __init__.pxd aggregator files.
        """
        # Create a local clang Index in each process or in each serial call
        try:
            index = clang.cindex.Index.create()
        except clang.cindex.LibclangError as e:
            if "set_library_path" in msg:
                exit("Unable to find libclang.[so|dylib|dll]. Specify the path to PxdGen with `-L`")
            msg = str(e)
            exit(msg)
            return {}

        px_log(f"Parsing {file}...", source="PxdGen")
        tu = index.parse(file, self.clang_args, options=parse_opts)

        # Diagnostics. Every one is reported; an Error or Fatal fails the
        # header, which then writes and prints nothing (contract 8).
        aggregator_data = {}
        errors = 0
        for d in tu.diagnostics:
            if d.severity >= 3:  # Error or Fatal
                px_log(f"{SEVERITY[d.severity]}: {d.location} {d.spelling}", source="Clang")
                errors += 1
            elif d.severity == 2 and self.opts.verbose:
                px_log(f"{SEVERITY[d.severity]}: {d.location} {d.spelling}", source="Clang")
        if errors:
            raise HeaderFailed(f"{errors} clang error{'s' if errors > 1 else ''}")

        # Output is staged and committed only once the whole header has
        # been processed, so an exception part way leaves no pxd and no
        # partial stdout for it.
        pending_files = []
        stdout_text = StringIO()

        # Identify namespaces
        namespaces = utils.find_namespaces(tu.cursor, valid_headers, self.opts.recursive,
                                            verbose=self.opts.verbose)
        # The top-level 'C' namespace
        namespaces[''] = [tu.cursor]

        for space_name, cursors in namespaces.items():
            pxspace = Namespace(
                cursors,
                self.opts.recursive,
                bool(self.opts.whitelist),
                file,
                valid_headers,
                search_paths,
                verbose=self.opts.verbose,
                clang_args=self.clang_args
            )

            if not pxspace.has_declarations:
                continue

            imports = list()
            fwd_code = TabWriter()
            body_code = TabWriter()

            # if -f includerefs in flags and not recursive
            if FLAG_EXTRA_DECLS in self.flags and not self.opts.recursive:
                fwd_decls = sorted(pxspace.forward_decls, key=lambda v: len(Namespace._get_all_assoc(v.cursor)))
                if fwd_decls:
                    for line in block(fwd_decls, "toplevel", "cdef extern from *:", False):
                        fwd_code.writeline(line)
            else:
                # normal imports if we are actually writing .pxd
                if self.opts.output or not self.opts.recursive or (self.opts.recursive and self.opts.whitelist):
                    imports = pxspace.import_strings(FLAG_IMPORT_ALL in self.flags or self.opts.recursive)

            # Figure out correct pxd path
            try:
                header_path, module_path = utils.get_module_path_from_file(file, search_paths)
            except FileNotFoundError:
                # If we can't find it, skip
                px_log(f"{SEVERITY[2]}:Could not find module path for {file}", source="PxdGen")
                continue

            # -f defines: macros without a typed constant declaration
            # (D14) are not emitted. Report each one as a warning on
            # stderr, independent of -v, only for a namespace that is
            # written (a skipped file reports none). Plain text, one fixed
            # prefix, so the line is stable for grep whatever the terminal.
            for macro, reason, mfile, mline in pxspace.dropped_macros:
                print(f"[PxdGen] warning: dropped macro {macro} ({reason}) "
                      f"at {mfile}:{mline}", file=sys.stderr)

            # Build lines for the "body" of the .pxd
            for line in pxspace.lines(header_path, FLAG_SYS_HEADER in self.flags):
                body_code.writeline(line)
            body_code.writeline('')

            # If no --output, print to stdout in this process (serial anyway if no output).
            if not self.opts.output:
                # In "stdout mode," there's no aggregator for __init__ files,
                # but let's still handle it consistently. We'll return empty aggregator lines.
                # NOTE: Do not sort imports while import order matter for dependant types
                for imp in imports:
                    print(imp, file=stdout_text)
                print(file=stdout_text)
                if FLAG_EXTRA_DECLS in self.flags:
                    print(fwd_code.getvalue(), file=stdout_text)
                print(body_code.getvalue(), file=stdout_text)
                print(file=stdout_text)
                continue

            # Otherwise, we are definitely writing to disk, 
            # so let this process handle the actual .pxd writing:
            pxd_name = os.path.splitext(header_path)[0] + ".pxd"
            out_path = os.path.join(self.opts.output, space_name.replace("::", os.path.sep))
            out_file = os.path.join(out_path, pxd_name.replace("-", "_"))

            # Stage the .pxd; it is written after the last namespace.
            # NOTE: Do not sort imports while import order matter for dependant types
            text = "".join(imp + "\n" for imp in imports) + "\n"
            if FLAG_EXTRA_DECLS in self.flags:
                text += fwd_code.getvalue() + "\n"
            text += body_code.getvalue() + "\n"
            pending_files.append((out_file, text))

            # Also gather aggregator lines so main process can create __init__.pxd
            # For each namespace, we usually do: 'from {init_import} cimport *'
            # E.g.: from some_path.some_module cimport *
            init_import = os.path.relpath(out_file, self.opts.output)
            init_import = init_import.replace(os.path.sep, ".").replace(".pxd", "")
            agg_line = f"from {init_import} cimport *"

            aggregator_data.setdefault(space_name, set()).add(agg_line)

        # Commit: the header succeeded.
        _write_files(pending_files)
        if stdout_text.getvalue():
            sys.stdout.write(stdout_text.getvalue())
            sys.stdout.flush()

        return aggregator_data


CLANG_ARG = "--clang-arg"


def normalize_clang_args(args: list[str]) -> list[str]:
    """
    Join each `--clang-arg VALUE` pair into `--clang-arg=VALUE`.

    argparse refuses a separate value that starts with '-' (for example
    `--clang-arg -isystem`), which is the common case for compiler flags.
    The joined form is accepted as is, so both spellings work.

    @param args: Command line arguments, without the program name.
    @return: The arguments with every separate --clang-arg value joined.
    """
    out = list()
    i = 0
    while i < len(args):
        if args[i] == "--":
            out += args[i:]
            break
        if args[i] == CLANG_ARG and i + 1 < len(args):
            out.append(f"{CLANG_ARG}={args[i + 1]}")
            i += 2
            continue
        out.append(args[i])
        i += 1
    return out


def build_parser() -> argparse.ArgumentParser:
    """
    Build the PxdGen command line parser.

    @return: The parser.
    """
    argp = argparse.ArgumentParser(description="A tool that converts C/C++ headers to pxd files")
    argp.add_argument("header",
                      help="Path to C/C++ header file or project directory to parse")
    argp.add_argument("-o", "--output",
                      help="Path to output file or directory (defaults to stdout)")
    argp.add_argument("-p", "--relpath",
                      help="Relative path to parse from (defaults to pwd)")
    argp.add_argument("-r", "--recursive",
                      action="store_true",
                      help="Include declarations from all nested headers")
    argp.add_argument("-w", "--whitelist-add",
                      action="append",
                      dest="whitelist",
                      default=[],
                      help="Add to a whitelist to tune the recursive option")
    argp.add_argument("-x", "--language",
                      help="Force Clang to use the specified language for interpretation")
    argp.add_argument("-D",
                      dest="defines",
                      action="append",
                      help="Add a define to Clang's preprocessor")
    argp.add_argument("-I", "--include",
                      action="append",
                      help="Add a directory to Clang's include path")
    argp.add_argument("-i",
                      dest="include_headers",
                      action="append",
                      help="Include file by Clang before parsing (clang's -include option)")
    argp.add_argument("-L", "--libclang-path",
                      dest="libs",
                      help="Specify the path to a directory containing libclang and its dependencies")
    argp.add_argument("-P", "--project-search-path",
                      action="append",
                      default=[],
                      help="Project search path for header files")
    argp.add_argument("-v", "--verbose",
                      action="store_true",
                      help="Print the status of the application to stdout")
    argp.add_argument("-f", "--flag",
                      action="append",
                      dest="flags",
                      default=[],
                      help="Set a flag to further tune the program output")
    argp.add_argument("-j", "--nproc",
                      type=int,
                      default=multiprocessing.cpu_count(),
                      help="Number of parallel processes to use for parsing headers "
                           "(1 parses in-process, without a worker pool)")
    argp.add_argument(CLANG_ARG,
                      dest="clang_passthrough",
                      metavar="ARG",
                      action="append",
                      default=[],
                      help="Pass ARG to Clang verbatim; repeatable, kept in order and "
                           "appended after the arguments built from -I/-P/-i/-D/-x. "
                           "Give each token of a multi-token option separately, e.g. "
                           "--clang-arg=-isystem --clang-arg=/usr/include")
    return argp


def parse_args(args: list[str]) -> argparse.Namespace:
    """
    Parse PxdGen command line arguments.

    @param args: Command line arguments, without the program name.
    @return: The parsed options.
    """
    return build_parser().parse_args(normalize_clang_args(args))


def main():
    """
    Entry point for PxdGen CLI.

    A failed header ends the process with exit status 1 (sys.exit, so an
    in-process caller that ignores the return value still sees it).

    @return: None on success.
    """
    opts = parse_args(sys.argv[1:])
    proc = PxdGen(opts)
    if proc.run():
        sys.exit(1)
