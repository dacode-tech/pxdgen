"""
Tests for the declaration classification seam (cursors.classify_*): one
fixture per decision label of the DeclCollector walk.

Each fixture is a small header under tests/fixtures/classify/<case>/. The
test parses it, runs the namespace's declaration collection and asserts the
(mode, label) the classification took, recorded at the seam, and, when the
decision records a Requirement, the declaration it names. No pxd text is
compared.

Run from anywhere: python tests/test_classify.py (or tests/run_tests.py,
which also runs these).
"""
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO

import clang.cindex

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
import pxdgen.cursors as cursors
from pxdgen.cursors import Classification, Namespace, RequirementMode as M
from pxdgen.extensions import load_extensions

__all__ = ["ClassifyFixtures", "ClassifyPure"]

CLASSIFY_DIR = os.path.join(FIXTURES_DIR, "classify")
SEAM = ("classify_context", "classify_typedef_record", "classify_opaque_typedef_record",
        "classify_type_ref", "classify_leaf", "classify_finish", "classify_record")

K = clang.cindex.CursorKind


class Collected:
    """The outcome of collecting one fixture's namespace."""

    def __init__(self, case, valid_extra=(), language="c", verbose=False):
        load_extensions()
        case_dir = os.path.join(CLASSIFY_DIR, case)
        self.main = os.path.join(case_dir, "main.h")
        valid = {self.main} | {os.path.join(case_dir, h) for h in valid_extra}
        args = ["-x", language, "-I", case_dir] + [a for d in EXTRA_INCLUDE for a in ("-I", d)]
        tu = clang.cindex.Index.create().parse(self.main, args)
        errors = [d.spelling for d in tu.diagnostics if d.severity >= 3]
        if errors:
            raise AssertionError(f"{case}: {errors}")

        self.decisions = []
        saved = {name: getattr(cursors, name) for name in SEAM}

        def spy(fn):
            def wrapper(*a, **kw):
                result = fn(*a, **kw)
                for d in (result if isinstance(result, tuple) and not isinstance(result, Classification)
                          else (result,)):
                    if d is not None:
                        self.decisions.append((d.mode, d.label))
                return result
            return wrapper

        self.stdout = StringIO()
        try:
            for name, fn in saved.items():
                setattr(cursors, name, spy(fn))
            with redirect_stdout(self.stdout):
                self.space = Namespace([tu.cursor], False, False, self.main, valid, [],
                                       verbose=verbose)
        finally:
            for name, fn in saved.items():
                setattr(cursors, name, fn)
        # Keep the TU alive as long as the cursors held by the requirements.
        self.tu = tu

    @property
    def requirements(self):
        """[(mode, label, kind, name)] in decision order."""
        return [(r.mode, r.label, r.decl.cursor.kind, r.decl.cursor.spelling)
                for r in self.space.collector.requirements]


class ClassifyFixtures(unittest.TestCase):
    def check(self, got, mode, label, kind=None, name=None):
        self.assertIn((mode, label), got.decisions)
        if kind is not None:
            self.assertIn((mode, label, kind, name), got.requirements)

    def test_forward_decl_0(self):
        got = Collected("fd0_fd2")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "Obj")

    def test_underlying_resolves_to_definition(self):
        # F1: `typedef struct Obj Obj;` precedes the definition.  libclang >= 22
        # names the forward declaration as the underlying type's declaration;
        # the collector must record the definition, not the opaque forward.
        got = Collected("fd0_fd2")
        recs = [r for r in got.space.collector.requirements if r.label == "Forward_Decl 0"]
        self.assertEqual(len(recs), 1)
        self.assertTrue(recs[0].decl.cursor.is_definition())
        self.assertEqual(recs[0].decl.cursor.location.line, 3)

    def test_underlying_definition_in_main_header(self):
        # F1, qom/object.h shape: the definition is a namespace child.  No
        # opaque forward shadows it, and its members are still walked.
        got = Collected("f1_child")
        self.assertNotIn("Forward_Decl 0", [r[1] for r in got.requirements])
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Obj")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Dep")

    def test_underlying_definition_nested_in_main_header(self):
        # F1: the definition is nested in a main-header record, so it is not
        # a namespace child but is still walked through its parent.  The
        # typedef path must not visit it first (that would mark it seen and
        # lose its member's requirement).  Typedef header outside, then inside
        # the parsed headers.
        for extra in ((), ("other.h",)):
            with self.subTest(valid_extra=extra):
                got = Collected("f1_nested", valid_extra=extra)
                self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Dep")
                labels = [r[1] for r in got.requirements]
                self.assertNotIn("Forward_Decl 0", labels)
                self.assertNotIn("Skip 2", labels)
        got = Collected("f1_nested")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Inner")

    def test_underlying_typedef_definition_in_main_header(self):
        # F1: only record definitions skip the typedef-path visit.  N::T is a
        # main-header typedef that no root of the C namespace reaches; it is
        # still visited from U, so the requirement for Dep is kept.
        got = Collected("f1_cxx_typedef", language="c++")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Dep")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "T")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "U")

    def test_underlying_definition_in_valid_header(self):
        # F1: a definition in a parsed header other than the main one is still
        # visited (Skip 2) and the typedef is satisfied through it (Imported 2,
        # for the record).  Before F1 the forward in fwd.h gave Forward_Decl 0
        # and Forward_Decl 2, which also rendered a `# ctypedef S S` comment.
        got = Collected("f1_valid_def", valid_extra=["def.h"])
        self.assertEqual([(r[0], r[1], r[2], r[3]) for r in got.requirements],
                         [(M.DROP, "Skip 2", K.STRUCT_DECL, "S"),
                          (M.FORWARD_OPAQUE, "Imported 2", K.STRUCT_DECL, "S")])
        self.assertTrue(got.space.collector.requirements[1].decl.cursor.is_definition())
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'cdef extern from "main.h":\n'
                               '    ctypedef struct S:\n'
                               '        pass\n'
                               '    void use(S*)')

    def test_forward_decl_0_5(self):
        # F2, monitor/monitor.h shape: `typedef struct Opaque Opaque;` repeated
        # in the main header, with no definition anywhere.  The record is
        # forwarded once, so the cimported typedef is usable; Local, an
        # incomplete main-header record, keeps Forward_Decl 3.
        got = Collected("fd05_opaque")
        self.assertEqual([r for r in got.requirements if r[0] is not M.DROP],
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "Opaque"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Local")])
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'cdef extern from "main.h":\n'
                               '    ctypedef struct Opaque:\n'
                               '        pass\n'
                               '    ctypedef struct Local:\n'
                               '        pass\n'
                               '    # ctypedef Opaque Opaque\n'
                               '    # ctypedef Local Local\n'
                               '    void use(Opaque*, Local*)')

    def test_forward_decl_1_5(self):
        got = Collected("fd15")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Ext")

    def test_forward_decl_2(self):
        got = Collected("fd0_fd2")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Obj")

    def test_forward_decl_2_2(self):
        got = Collected("fd22")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "A_t")
        self.check(got, M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "B_t")
        # 2.2 (the underlying typedef) is taken before 2 (the typedef).
        labels = [r[1] for r in got.requirements]
        self.assertLess(labels.index("Forward_Decl 2.2"), labels.index("Forward_Decl 2"))

    def test_forward_decl_3(self):
        got = Collected("fd3")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Fwd")

    def test_forward_decl_4(self):
        got = Collected("fd4_skip1")
        self.check(got, M.FORWARD_OPAQUE, "Forward_Decl 4", K.STRUCT_DECL, "Inner")

    def test_imported_2_std(self):
        got = Collected("imp2_std")
        self.check(got, M.STD_IMPORT, "Imported 2", K.TYPEDEF_DECL, "uint32_t")
        self.assertIn("uint32_t", [t.name for t in got.space.project_imports])

    def test_imported_2_forward(self):
        # The requirement is for the underlying typedef, S_t, not for W.
        got = Collected("imp2_fwd", valid_extra=["types.h"])
        self.check(got, M.FORWARD_TYPEDEF, "Imported 2", K.TYPEDEF_DECL, "S_t")

    def test_imported_3_forward(self):
        got = Collected("imp3", valid_extra=["other.h"])
        self.check(got, M.FORWARD_OPAQUE, "Imported 3", K.STRUCT_DECL, "Opaque")

    def test_imported_3_std(self):
        got = Collected("imp3_std")
        self.check(got, M.STD_IMPORT, "Imported 3", K.TYPEDEF_DECL, "uint32_t")

    def test_import_1_5_std(self):
        got = Collected("imp15_std")
        self.check(got, M.STD_IMPORT, "Import 1.5", K.TYPEDEF_DECL, "uint32_t")

    def test_import_1_5_forward(self):
        got = Collected("fd15", valid_extra=["other.h"])
        self.check(got, M.FORWARD_OPAQUE, "Import 1.5", K.STRUCT_DECL, "Ext")

    def test_skip_1(self):
        # Skip 1 records no Requirement (as before R4); only the seam sees it.
        got = Collected("fd4_skip1")
        self.check(got, M.DROP, "Skip 1")
        self.assertNotIn("Skip 1", [r[1] for r in got.requirements])

    def test_skip_2(self):
        got = Collected("skip2", valid_extra=["types.h"])
        self.check(got, M.DROP, "Skip 2", K.STRUCT_DECL, "S")

    def test_skip_3(self):
        got = Collected("skip3")
        self.check(got, M.STD_IMPORT, "Import 1.5", K.STRUCT_DECL, "lconv")
        self.check(got, M.DROP, "Skip 3", K.STRUCT_DECL, "lconv")

    def test_skip_in_imports(self):
        got = Collected("skip_in_imports")
        self.check(got, M.DROP, "Skip in_imports", K.STRUCT_DECL, "Obj")
        # F8a: a normal run is silent.
        self.assertEqual(got.stdout.getvalue(), "")
        # The debug trace, with the line, comes back only when verbose.
        loud = Collected("skip_in_imports", verbose=True)
        self.check(loud, M.DROP, "Skip in_imports", K.STRUCT_DECL, "Obj")
        lines = [line.strip() for line in loud.stdout.getvalue().splitlines()]
        self.assertEqual(lines.count("Skip in_imports=False in_fwd=True no_decl=True"), 1)

    def test_seen_keyed_by_cursor(self):
        # R6: two TYPE_REF sites naming one record share clang_hashCursor but
        # are unequal under clang_equalCursors.  The Cursor-keyed `seen` visits
        # both: the first requires Ext, the second finds it forwarded and drops.
        # An int (hash) key would skip the second site.
        got = Collected("seen_type_ref")
        refs = [c for c in got.tu.cursor.walk_preorder()
                if c.kind == K.TYPE_REF and c.spelling == "struct Ext"]
        self.assertEqual(len(refs), 2)
        self.assertEqual(hash(refs[0]), hash(refs[1]))
        self.assertNotEqual(refs[0], refs[1])
        self.assertEqual(len({refs[0], refs[1]}), 2)
        self.assertEqual([(r[0], r[1], r[2], r[3]) for r in got.requirements],
                         [(M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Ext"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ext")])
        self.assertTrue(all(r in got.space.collector.seen for r in refs))
        # The output index is unchanged: Ext once.
        self.assertEqual([t.name for t in got.space.forward_declarations], ["Ext"])

    def test_seen_underlying_duplicate(self):
        # R6: a typedef use makes the Finish record the underlying struct.
        # A second use of the typedef reaches the same struct through a
        # different spec; _record must keep the first insertion and record
        # the repeat as a DROP.
        got = Collected("seen_type_ref_typedef", valid_extra=["other.h"])
        reqs = got.requirements
        self.assertIn((M.DROP, "Skip in_imports", K.STRUCT_DECL, "E"), reqs)
        self.assertEqual([r for r in reqs if r[0] is not M.DROP],
                         [(M.FORWARD_OPAQUE, "Imported 2", K.STRUCT_DECL, "E")])
        # The seam took Imported 2 twice; the DROP is _record's guard.
        self.assertEqual(got.decisions.count((M.FORWARD_OPAQUE, "Imported 2")), 2)
        self.assertNotIn((M.DROP, "Skip in_imports"), got.decisions)
        self.assertEqual([t.name for t in got.space.forward_declarations], ["E"])
        self.assertEqual(got.stdout.getvalue(), "")


class ClassifyPure(unittest.TestCase):
    """The seam alone: plain facts in, (mode, label) out, nothing parsed."""

    MAIN = "/h/main.h"
    VALID = frozenset({"/h/main.h", "/h/valid.h"})

    def ml(self, c):
        return None if c is None else (c.mode, c.label)

    def test_context(self):
        f = cursors.classify_context
        self.assertEqual(self.ml(f(True, "/x/other.h", K.STRUCT_DECL, self.VALID)), (M.DROP, "Skip 1"))
        self.assertIsNone(f(True, "/h/valid.h", K.STRUCT_DECL, self.VALID))
        self.assertIsNone(f(True, "/x/other.h", K.FUNCTION_DECL, self.VALID))
        self.assertIsNone(f(False, None, None, self.VALID))

    def test_typedef_record(self):
        f = cursors.classify_typedef_record
        self.assertEqual(self.ml(f("/h/valid.h", K.STRUCT_DECL, True, self.VALID)), (M.DROP, "Skip 2"))
        self.assertEqual(self.ml(f("/x/o.h", K.STRUCT_DECL, False, self.VALID)), (M.FORWARD_OPAQUE, "Forward_Decl 0"))
        self.assertEqual(self.ml(f("/x/o.h", K.STRUCT_DECL, True, self.VALID)), (M.DROP, "Skip 3"))

    def test_opaque_typedef_record(self):
        def f(file="/x/o.h", kind=K.STRUCT_DECL, self_named=True, std=False, in_imp=False):
            return self.ml(cursors.classify_opaque_typedef_record(file, kind, self_named, std, in_imp,
                                                                  self.VALID))
        self.assertEqual(f(), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(kind=K.UNION_DECL), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(in_imp=True), (M.DROP, "Skip 3"))
        self.assertIsNone(f(self_named=False))
        self.assertIsNone(f(std=True))
        self.assertIsNone(f(file=self.MAIN))
        self.assertIsNone(f(file="/h/valid.h"))
        self.assertIsNone(f(kind=K.TYPEDEF_DECL))

    def test_type_ref(self):
        def f(decl_file="/x/o.h", decl_kind=K.STRUCT_DECL, std=False, in_imp=False, in_fwd=False, found=False):
            return self.ml(cursors.classify_type_ref(decl_file, decl_kind, std, in_imp, in_fwd, found,
                                                     self.VALID, self.MAIN))
        self.assertEqual(f(in_fwd=True, std=True), (M.DROP, "Skip in_imports"))
        self.assertEqual(f(in_imp=True), (M.DROP, "Skip in_imports"))
        self.assertIsNone(f(found=True))
        self.assertIsNone(f(found=True, std=True))
        self.assertEqual(f(std=True, decl_kind=K.TYPEDEF_DECL), (M.STD_IMPORT, "Import 1.5"))
        self.assertEqual(f(decl_file="/h/valid.h"), (M.FORWARD_OPAQUE, "Import 1.5"))
        self.assertEqual(f(decl_file=self.MAIN), (M.FORWARD_OPAQUE, "Forward_Decl 1.5"))
        self.assertEqual(f(decl_file="/h/valid.h", decl_kind=K.TYPEDEF_DECL), (M.FORWARD_TYPEDEF, "Forward_Decl 1.5"))

    def test_leaf(self):
        def f(file, kind=K.STRUCT_DECL, std=False):
            return self.ml(cursors.classify_leaf(file, kind, std, self.VALID, self.MAIN))
        self.assertEqual(f("/x/o.h", K.TYPEDEF_DECL, True), (M.STD_IMPORT, "Imported 3"))
        self.assertEqual(f("/h/valid.h"), (M.FORWARD_OPAQUE, "Imported 3"))
        self.assertEqual(f(self.MAIN), (M.FORWARD_OPAQUE, "Forward_Decl 3"))
        self.assertIsNone(f(self.MAIN, K.FUNCTION_DECL))
        self.assertIsNone(f("/x/o.h"))

    def test_finish(self):
        def f(decl_file="/x/o.h", utt_file="/x/o.h", utt_kind=K.TYPEDEF_DECL, std=False, same=False):
            return [(c.mode, c.label, c.underlying) for c in cursors.classify_finish(
                decl_file, K.TYPEDEF_DECL, utt_file, utt_kind, std, same, self.VALID, self.MAIN)]
        self.assertEqual(f(std=True, utt_file="/h/valid.h"), [(M.STD_IMPORT, "Imported 2", False)])
        self.assertEqual(f(utt_file="/h/valid.h", utt_kind=K.STRUCT_DECL), [(M.FORWARD_OPAQUE, "Imported 2", True)])
        self.assertEqual(f(), [(M.FORWARD_TYPEDEF, "Forward_Decl 2.2", True),
                               (M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(same=True), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(utt_kind=K.STRUCT_DECL), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(decl_file="/h/valid.h", utt_file=self.MAIN), [])

    def test_record(self):
        f = cursors.classify_record
        self.assertIsNone(f(self.MAIN, K.STRUCT_DECL, self.MAIN))
        self.assertEqual(self.ml(f("/x/o.h", K.UNION_DECL, self.MAIN)), (M.FORWARD_OPAQUE, "Forward_Decl 4"))


if __name__ == "__main__":
    unittest.main()
