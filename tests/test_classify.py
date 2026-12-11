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
        "classify_declarator_record", "classify_type_ref", "classify_leaf", "classify_finish", "classify_record")

K = clang.cindex.CursorKind


class Collected:
    """The outcome of collecting one fixture's namespace."""

    def __init__(self, case, valid_extra=(), language="c", verbose=False, main="main.h"):
        load_extensions()
        case_dir = os.path.join(CLASSIFY_DIR, case)
        self.main = os.path.join(case_dir, main)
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
        # F1: the definition of S is in def.h, the typedef's forward in fwd.h.
        # Before U88 def.h, a parsed header, made the walk visit the
        # definition (Skip 2) and satisfy the typedef through it (Imported 2).
        # U88 (D15): the collector's scope is the main header only, so def.h
        # is external as in file mode: the definition is forwarded opaque
        # (Forward_Decl 0, still the definition, not the fwd.h forward) and
        # the self-named typedef is Forward_Decl 2.  The sibling Skip 2 and
        # Imported 2 no longer exist (U89 removed the Imported 2 branch;
        # Skip 2 is main-header only, test_skip_2_main).
        got = Collected("f1_valid_def", valid_extra=["def.h"])
        self.assertEqual([(r[0], r[1], r[2], r[3]) for r in got.requirements],
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "S"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "S")])
        self.assertTrue(got.space.collector.requirements[0].decl.cursor.is_definition())
        self.assertEqual(got.requirements, Collected("f1_valid_def").requirements)
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'cdef extern from "main.h":\n'
                               '    ctypedef struct S:\n'
                               '        pass\n'
                               '    # ctypedef S S\n'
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

    def test_forward_typedef_closure(self):
        # U54/N1, the glib GSourceFunc and qemu/typedefs.h qemu_irq shape: a
        # typedef outside the parsed headers is forwarded (Forward_Decl 1.5)
        # with the declarations its declarator names, inserted, and so
        # rendered, before it.  IRQState has no definition; it is required
        # as a record named in a typedef's declarator (Forward_Decl 0.7).
        got = Collected("fwd_typedef_closure", main="user.h")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "gboolean"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "gpointer"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "GSourceFunc"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "IRQState"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "qemu_irq")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("user.h", False)))
        self.assertEqual(text, 'cdef extern from "user.h":\n'
                               '    ctypedef int gboolean\n'
                               '    ctypedef void* gpointer\n'
                               '    ctypedef gboolean (*GSourceFunc)(gpointer)\n'
                               '    ctypedef struct IRQState:\n'
                               '        pass\n'
                               '    ctypedef IRQState* qemu_irq\n'
                               '    void user_add_timeout(GSourceFunc)\n'
                               '    void user_raise(qemu_irq)')

    def test_parameter_record(self):
        # U87: a main-header parameter naming a record with no definition,
        # declared only outside the parsed headers.  Before U87 the
        # declarator rule rejected the main-header reference and the leaf
        # rule took no decision, so `Ext` was undeclared in file mode.  The
        # record is forwarded once (Forward_Decl 0.7), the repeat is a DROP;
        # the main-header record Local (Forward_Decl 3) and the libc-named
        # lconv (Imported 3, its import) keep their leaf rules.
        got = Collected("param_record")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Local"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ext"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ext"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'from libc.locale cimport lconv as lconv\n'
                               'cdef extern from "main.h":\n'
                               '    ctypedef struct Local:\n'
                               '        pass\n'
                               '    ctypedef struct Ext:\n'
                               '        pass\n'
                               '    void take(Ext*)\n'
                               '    void take_again(Ext*, Local*)\n'
                               '    void take_std(lconv*)')

    def test_parameter_record_parsed(self):
        # U87, directory mode: other.h is a parsed header.  Before U88 the
        # record kept its leaf rule there (Imported 3).  U88 (D15): the
        # collector's scope is the main header only, so other.h is external
        # and the record is forwarded as in file mode (Forward_Decl 0.7, the
        # repeat a DROP); U89 removed the sibling Imported 3 branch.
        got = Collected("param_record", valid_extra=["other.h"])
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Local"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ext"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ext"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.requirements, Collected("param_record").requirements)
        self.assertEqual([t.name for t in got.space.forward_declarations], ["Local", "Ext"])

    def test_result_record(self):
        # U90: a main-header function result naming a record with no
        # definition, declared only outside the parsed headers, is the U87
        # parameter shape: before U90 Ret was undeclared in file mode.  The
        # record is forwarded once (Forward_Decl 0.7), the repeat is a DROP;
        # the libc-named lconv keeps its import.
        got = Collected("result_record")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ret"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ret"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'from libc.locale cimport lconv as lconv\n'
                               'cdef extern from "main.h":\n'
                               '    ctypedef struct Ret:\n'
                               '        pass\n'
                               '    Ret* get_ret()\n'
                               '    Ret* get_ret_again(int)\n'
                               '    lconv* get_std()')

    def test_result_record_parsed(self):
        # U90, directory mode: other.h is a parsed header.  Before U88 the
        # record kept its leaf rule there (Imported 3), as for a parameter.
        # U88 (D15): the collector's scope is the main header only, so the
        # record is forwarded as in file mode (Forward_Decl 0.7, the repeat
        # a DROP); U89 removed the sibling Imported 3 branch.
        got = Collected("result_record", valid_extra=["other.h"])
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ret"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ret"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.requirements, Collected("result_record").requirements)

    def test_field_record(self):
        # U90: a main-header struct field naming a record with no
        # definition, declared only outside the parsed headers, is the U87
        # parameter shape: before U90 Fld was undeclared in file mode.  The
        # record is forwarded once (Forward_Decl 0.7), the repeat (an array
        # field) is a DROP; the libc-named lconv keeps its import.
        got = Collected("field_record")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Fld"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Fld"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'from libc.locale cimport lconv as lconv\n'
                               'cdef extern from "main.h":\n'
                               '    ctypedef struct Fld:\n'
                               '        pass\n'
                               '    ctypedef struct Holder:\n'
                               '        Fld* f\n'
                               '        Fld* g[2]\n'
                               '        lconv* c')

    def test_field_record_parsed(self):
        # U90, directory mode: other.h is a parsed header.  Before U88 the
        # record kept its leaf rule there (Imported 3), as for a parameter.
        # U88 (D15): the collector's scope is the main header only, so the
        # record is forwarded as in file mode (Forward_Decl 0.7, the repeat
        # a DROP); U89 removed the sibling Imported 3 branch.
        got = Collected("field_record", valid_extra=["other.h"])
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Fld"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Fld"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.requirements, Collected("field_record").requirements)

    def test_var_record(self):
        # U90: a main-header variable naming a record with no definition,
        # declared only outside the parsed headers, is the U87 parameter
        # shape: before VAR_DECL was admitted VUndef was undeclared in file
        # mode.  The record is forwarded once (Forward_Decl 0.7), the repeat
        # (an array variable) is a DROP; the libc-named lconv keeps its
        # import.
        got = Collected("var_record")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "VUndef"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "VUndef"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'from libc.locale cimport lconv as lconv\n'
                               'cdef extern from "main.h":\n'
                               '    ctypedef struct VUndef:\n'
                               '        pass\n'
                               '    extern VUndef* gvar\n'
                               '    extern VUndef* gvar_again[2]\n'
                               '    extern lconv* gstd')

    def test_var_record_parsed(self):
        # U90, directory mode: other.h is a parsed header.  Before U88 the
        # record kept its leaf rule there (Imported 3), as for a parameter.
        # U88 (D15): the collector's scope is the main header only, so the
        # record is forwarded as in file mode (Forward_Decl 0.7, the repeat
        # a DROP); U89 removed the sibling Imported 3 branch.
        got = Collected("var_record", valid_extra=["other.h"])
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "VUndef"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "VUndef"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.requirements, Collected("var_record").requirements)

    def test_parameter_record_rename(self):
        # U84: a main-header renaming typedef of an undefined external record
        # is no parameter (the U87 declarator rule still takes no decision),
        # but the opaque typedef rule now forwards Ext (Forward_Decl 0.5), so
        # `ctypedef Ext Renamed` no longer names an undeclared type.
        got = Collected("param_record", main="rename.h")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "Ext")])
        self.assertNotIn((M.FORWARD_OPAQUE, "Forward_Decl 0.7"), got.decisions)
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("rename.h", False)))
        self.assertEqual(text, 'cdef extern from "rename.h":\n'
                               '    ctypedef struct Ext:\n'
                               '        pass\n'
                               '    ctypedef Ext Renamed\n'
                               '    void use_renamed(Renamed*)')

    def test_rename_typedef_record(self):
        # U84: main-header typedefs naming, under another name, a record with
        # no definition declared only outside the parsed headers.  Before U84
        # only the self-named typedef (F2) forwarded the record, so Foo, PT
        # and FR were undeclared in file mode.  Each declarator form is
        # forwarded opaque by the opaque typedef rule (Forward_Decl 0.5): a
        # renaming (Bar), a pointer (PTp) and a function pointer's result
        # (FnRet).  FP, the function pointer's parameter, keeps the U87
        # declarator rule (Forward_Decl 0.7); lconv keeps its standard
        # import and Local, a main-header record, its leaf rule.
        got = Collected("rename_typedef")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Local"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "Foo"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "PT"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "FR"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "FP"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.stdout.getvalue(), "")
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("main.h", False)))
        self.assertEqual(text, 'from libc.locale cimport lconv as lconv\n'
                               'cdef extern from "main.h":\n'
                               '    ctypedef struct Local:\n'
                               '        pass\n'
                               '    ctypedef struct Foo:\n'
                               '        pass\n'
                               '    ctypedef struct PT:\n'
                               '        pass\n'
                               '    ctypedef struct FR:\n'
                               '        pass\n'
                               '    ctypedef struct FP:\n'
                               '        pass\n'
                               '    ctypedef Foo Bar\n'
                               '    ctypedef PT* PTp\n'
                               '    ctypedef FR* (*FnRet)(FP*)\n'
                               '    ctypedef lconv LC\n'
                               '    ctypedef Local LocalAlias\n'
                               '    void use(Bar*, PTp, FnRet, LC*, LocalAlias*)')

    def test_rename_typedef_record_parsed(self):
        # U84, directory mode: other.h is a parsed header.  Before U88 every
        # record kept its leaf rule there (Imported 3).  U88 (D15): the
        # collector's scope is the main header only, so other.h is external
        # and the records are forwarded as in file mode: Foo, PT and FR by
        # the opaque typedef rule (Forward_Decl 0.5), FP by the declarator
        # rule (Forward_Decl 0.7); U89 removed the sibling Imported 3 branch.
        got = Collected("rename_typedef", valid_extra=["other.h"])
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 3", K.STRUCT_DECL, "Local"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "Foo"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "PT"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.5", K.STRUCT_DECL, "FR"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "FP"),
                          (M.STD_IMPORT, "Imported 3", K.STRUCT_DECL, "lconv")])
        self.assertEqual(got.requirements, Collected("rename_typedef").requirements)
        self.assertNotIn((M.FORWARD_OPAQUE, "Imported 3"), got.decisions)

    def test_forward_typedef_closure_chain(self):
        # U54: the closure through typedef chains (Forward_Decl 2.2), function
        # parameters (Opaque), function results (Ret) and array elements
        # (Getter); the undefined records are Forward_Decl 0.7.  Node is
        # defined and forwarded opaque by the typedef-record rule
        # (Forward_Decl 0): its members are not walked, so the cycle
        # Node -> NodeFn -> Node is not followed and Member is not required.
        got = Collected("fwd_typedef_chain", main="user.h")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "IRQState"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "qemu_irq"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "irq_alias"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "Node"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Node"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Opaque"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "NodeFn"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "NodeFnAlias"),
                          (M.DROP, "Skip in_imports", K.TYPEDEF_DECL, "NodeFn"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ret"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "Getter"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "GetterArr")])
        text = "\n".join(list(got.space.import_strings(False)) + list(got.space.lines("user.h", False)))
        self.assertEqual(text, 'cdef extern from "user.h":\n'
                               '    ctypedef struct IRQState:\n'
                               '        pass\n'
                               '    ctypedef IRQState* qemu_irq\n'
                               '    ctypedef qemu_irq irq_alias\n'
                               '    ctypedef struct Node:\n'
                               '        pass\n'
                               '    # ctypedef Node Node\n'
                               '    ctypedef struct Opaque:\n'
                               '        pass\n'
                               '    ctypedef void (*NodeFn)(Node*, Opaque*)\n'
                               '    ctypedef NodeFn NodeFnAlias\n'
                               '    ctypedef struct Ret:\n'
                               '        pass\n'
                               '    ctypedef Ret* (*Getter)(unsigned long)\n'
                               '    ctypedef Getter[2] GetterArr\n'
                               '    void user_alias(irq_alias)\n'
                               '    void user_node_alias(NodeFnAlias)\n'
                               '    void user_node(NodeFn)\n'
                               '    void user_get(GetterArr)')

    def test_forward_typedef_closure_seen(self):
        # U54: the closure visits the typedef as the typedef-chain path does,
        # so `seen` is shared.  Closed first, the chain finds the typedef
        # done and still records the alias (2), the repeat of 2.2 a DROP.
        got = Collected("fwd_typedef_chain", main="user_rev.h")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "Node"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Node"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Opaque"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "NodeFn"),
                          (M.DROP, "Skip in_imports", K.TYPEDEF_DECL, "NodeFn"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "NodeFnAlias"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "IRQState"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "qemu_irq"),
                          (M.DROP, "Skip in_imports", K.TYPEDEF_DECL, "qemu_irq"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "irq_alias")])

    def test_forward_typedef_closure_skip(self):
        # U54: the closure declares no record without a name or a file of
        # its own.  The builtin __builtin_va_list is forwarded but not
        # entered, so the compiler's __va_list_tag is not forwarded (the
        # q_qom_object/q_qapi_error va_list shape); the anonymous record
        # behind anon_p gets no `(unnamed at <host path>)` forward.  anon_t
        # names its anonymous record directly and keeps Forward_Decl 0.
        got = Collected("fwd_typedef_skip", main="user.h")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "__builtin_va_list"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "vlog_fn"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "anon_p"),
                          (M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "anon_t"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "anon_t"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 1.5", K.TYPEDEF_DECL, "anon_tp")])
        self.assertEqual(got.stdout.getvalue(), "")
        names = [t.name for t in got.space.forward_declarations]
        self.assertNotIn("__va_list_tag", names)
        self.assertFalse([n for n in names if "unnamed" in n])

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

    def test_forward_decl_2_2_child(self):
        # U60: never forward-declare a declaration whose definition is
        # among the namespace's children.  Bar's underlying typedef Foo is
        # a main-header top-level child, so Bar takes Forward_Decl 2 alone;
        # fd22, whose underlying A_t is defined outside, keeps its 2.2.
        got = Collected("fd22_child")
        self.assertEqual(got.requirements,
                         [(M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "Bar")])
        self.assertNotIn((M.FORWARD_TYPEDEF, "Forward_Decl 2.2"), got.decisions)
        ext = Collected("fd22")
        self.assertIn((M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "A_t"),
                      ext.requirements)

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
        # Before U88 types.h, a parsed header, gave Imported 2 for the
        # underlying typedef S_t (not for W).  U88 (D15): the collector's
        # scope is the main header only, so types.h is external and the
        # chain is forwarded as in file mode (S, S_t as 2.2, W as 2).  U89
        # removed the sibling Imported 2 branch from classify_finish (only
        # the std one, test_imported_2_std, remains); this stays as the
        # directory-mode regression.
        got = Collected("imp2_fwd", valid_extra=["types.h"])
        self.assertNotIn((M.FORWARD_TYPEDEF, "Imported 2"), got.decisions)
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "S"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2.2", K.TYPEDEF_DECL, "S_t"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "W")])
        self.assertEqual(got.requirements, Collected("imp2_fwd").requirements)

    def test_imported_3_forward(self):
        # Before U88 other.h, a parsed header, gave Imported 3 for Opaque.
        # U88 (D15): the collector's scope is the main header only, so the
        # undefined record is forwarded as in file mode (Forward_Decl 0.7,
        # the U87 parameter rule).  U89 removed the sibling Imported 3
        # branch from classify_leaf (only the std one, test_imported_3_std,
        # remains); this stays as the directory-mode regression.
        got = Collected("imp3", valid_extra=["other.h"])
        self.assertNotIn((M.FORWARD_OPAQUE, "Imported 3"), got.decisions)
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Opaque")])
        self.assertEqual(got.requirements, Collected("imp3").requirements)

    def test_imported_3_std(self):
        got = Collected("imp3_std")
        self.check(got, M.STD_IMPORT, "Imported 3", K.TYPEDEF_DECL, "uint32_t")

    def test_import_1_5_std(self):
        got = Collected("imp15_std")
        self.check(got, M.STD_IMPORT, "Import 1.5", K.TYPEDEF_DECL, "uint32_t")

    def test_import_1_5_forward(self):
        # Before U88 other.h, a parsed header, gave Import 1.5 for Ext.
        # U88 (D15): the collector's scope is the main header only, so the
        # record is forwarded as in file mode (Forward_Decl 1.5).  U89
        # removed the sibling Import 1.5 branch from classify_type_ref (the
        # std one, test_import_1_5_std, remains); this stays as the
        # directory-mode regression.
        got = Collected("fd15", valid_extra=["other.h"])
        self.assertNotIn((M.FORWARD_OPAQUE, "Import 1.5"), got.decisions)
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 1.5", K.STRUCT_DECL, "Ext")])
        self.assertEqual(got.requirements, Collected("fd15").requirements)

    def test_skip_1(self):
        # Skip 1 records no Requirement (as before R4); only the seam sees it.
        got = Collected("fd4_skip1")
        self.check(got, M.DROP, "Skip 1")
        self.assertNotIn("Skip 1", [r[1] for r in got.requirements])

    def test_skip_2(self):
        # Before U88 types.h, a parsed header, gave Skip 2 for S.  U88 (D15):
        # the collector's scope is the main header only, so S is forwarded
        # as in file mode (Forward_Decl 0, T as Forward_Decl 2).  U89 keeps
        # Skip 2, which a main-header record still reaches
        # (test_skip_2_main); this stays as the directory-mode regression.
        got = Collected("skip2", valid_extra=["types.h"])
        self.assertNotIn((M.DROP, "Skip 2"), got.decisions)
        self.assertEqual(got.requirements,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "S"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "T")])
        self.assertEqual(got.requirements, Collected("skip2").requirements)

    def test_skip_2_main(self):
        # U89: Skip 2 under the main-only scope.  N::T0 is a main-header
        # typedef no root of the C namespace reaches; the walk visits it
        # from U (through N::T) and its child is the record S it defines.
        # S is declared by the main header, so it is dropped, not forwarded
        # (Forward_Decl 0 would declare a main-header record opaque).
        got = Collected("skip2_main", language="c++")
        self.check(got, M.DROP, "Skip 2", K.STRUCT_DECL, "S")
        self.assertNotIn("S", [t.name for t in got.space.forward_declarations])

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
        # R6: before U88 other.h was a parsed header, a typedef use made the
        # Finish record the underlying struct (Imported 2), and a second use
        # reached it through a different spec; _record kept the first
        # insertion and recorded the repeat as a DROP.  U88 (D15): the
        # collector's scope is the main header only, so other.h is external
        # as in file mode: E is forwarded (Forward_Decl 0, the typedef
        # Forward_Decl 2) and the second use is dropped by the type-ref
        # rule itself (the seam's Skip in_imports).  The Finish path is
        # unreachable here; U89 removed the sibling Imported 2.  _record's
        # own guard (the seam deciding a forward twice) is checked below on
        # param_record, where the seam takes Forward_Decl 0.7 twice.
        got = Collected("seen_type_ref_typedef", valid_extra=["other.h"])
        reqs = got.requirements
        self.assertEqual(reqs,
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0", K.STRUCT_DECL, "E"),
                          (M.FORWARD_TYPEDEF, "Forward_Decl 2", K.TYPEDEF_DECL, "E"),
                          (M.DROP, "Skip in_imports", K.TYPEDEF_DECL, "E")])
        self.assertEqual(reqs, Collected("seen_type_ref_typedef").requirements)
        self.assertNotIn((M.FORWARD_OPAQUE, "Imported 2"), got.decisions)
        self.assertIn((M.DROP, "Skip in_imports"), got.decisions)
        self.assertEqual([t.name for t in got.space.forward_declarations], ["E", "E"])
        self.assertEqual(got.stdout.getvalue(), "")
        guard = Collected("param_record", valid_extra=["other.h"])
        self.assertEqual(guard.decisions.count((M.FORWARD_OPAQUE, "Forward_Decl 0.7")), 2)
        self.assertNotIn((M.DROP, "Skip in_imports"), guard.decisions)
        self.assertEqual([r for r in guard.requirements if r[3] == "Ext"],
                         [(M.FORWARD_OPAQUE, "Forward_Decl 0.7", K.STRUCT_DECL, "Ext"),
                          (M.DROP, "Skip in_imports", K.STRUCT_DECL, "Ext")])


class ClassifyPure(unittest.TestCase):
    """The seam alone: plain facts in, (mode, label) out, nothing parsed."""

    MAIN = "/h/main.h"
    VALID = frozenset({"/h/main.h", "/h/valid.h"})
    # The scope the collector passes since U88 (D15): the main header only.
    # The functions whose sibling rule U89 removed are checked against it.
    SCOPE = frozenset({"/h/main.h"})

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
        # U89: Skip 2 is the main-header record (test_skip_2_main), checked
        # under the collector's scope; it was the sibling valid.h record
        # under VALID, which the collector no longer passes.  A sibling is
        # now external: Forward_Decl 0, or Skip 3 once imported.
        self.assertEqual(self.ml(f(self.MAIN, K.STRUCT_DECL, False, self.SCOPE)), (M.DROP, "Skip 2"))
        self.assertEqual(self.ml(f(self.MAIN, K.STRUCT_DECL, True, self.SCOPE)), (M.DROP, "Skip 2"))
        self.assertEqual(self.ml(f("/h/valid.h", K.STRUCT_DECL, False, self.SCOPE)),
                         (M.FORWARD_OPAQUE, "Forward_Decl 0"))
        self.assertEqual(self.ml(f("/x/o.h", K.STRUCT_DECL, False, self.SCOPE)), (M.FORWARD_OPAQUE, "Forward_Decl 0"))
        self.assertEqual(self.ml(f("/x/o.h", K.STRUCT_DECL, True, self.SCOPE)), (M.DROP, "Skip 3"))

    def test_opaque_typedef_record(self):
        def f(file="/x/o.h", kind=K.STRUCT_DECL, self_named=True, main_td=False, std=False, in_imp=False):
            return self.ml(cursors.classify_opaque_typedef_record(file, kind, self_named, main_td, std,
                                                                  in_imp, self.VALID))
        self.assertEqual(f(), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(kind=K.UNION_DECL), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(in_imp=True), (M.DROP, "Skip 3"))
        self.assertIsNone(f(self_named=False))
        self.assertIsNone(f(std=True))
        self.assertIsNone(f(file=self.MAIN))
        self.assertIsNone(f(file="/h/valid.h"))
        self.assertIsNone(f(kind=K.TYPEDEF_DECL))
        # U84: a main-header typedef of another name (renaming, pointer,
        # function pointer result) forwards the same record ...
        self.assertEqual(f(self_named=False, main_td=True), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(self_named=False, main_td=True, kind=K.UNION_DECL),
                         (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))
        self.assertEqual(f(self_named=False, main_td=True, in_imp=True), (M.DROP, "Skip 3"))
        # ... with the same record guards: standard, parsed (main or
        # sibling), not a record, and builtin (no file of its own).
        self.assertIsNone(f(self_named=False, main_td=True, std=True))
        self.assertIsNone(f(self_named=False, main_td=True, file=self.MAIN))
        self.assertIsNone(f(self_named=False, main_td=True, file="/h/valid.h"))
        self.assertIsNone(f(self_named=False, main_td=True, kind=K.TYPEDEF_DECL))
        self.assertIsNone(f(self_named=False, main_td=True, file=None))
        # The self-named typedef (F2) is unchanged by main_td.
        self.assertEqual(f(main_td=True), (M.FORWARD_OPAQUE, "Forward_Decl 0.5"))

    def test_declarator_record(self):
        def f(ref_file="/x/t.h", file="/x/o.h", kind=K.STRUCT_DECL, named=True, std=False, in_imp=False,
              main_decl=False):
            return self.ml(cursors.classify_declarator_record(ref_file, file, kind, named, std, in_imp,
                                                              main_decl, self.VALID, self.MAIN))
        self.assertEqual(f(), (M.FORWARD_OPAQUE, "Forward_Decl 0.7"))
        self.assertEqual(f(kind=K.UNION_DECL), (M.FORWARD_OPAQUE, "Forward_Decl 0.7"))
        self.assertEqual(f(in_imp=True), (M.DROP, "Skip 3"))
        self.assertEqual(f(main_decl=True), (M.FORWARD_OPAQUE, "Forward_Decl 0.7"))
        # The reference: inside a parsed header (a main-header typedef, the
        # U84 shape, unchanged by U87) or with no file (a builtin's
        # declarator).
        self.assertIsNone(f(ref_file=self.MAIN))
        self.assertIsNone(f(ref_file="/h/valid.h"))
        self.assertIsNone(f(ref_file=None))
        # U87/U90: a main-header declarator (parameter, function result,
        # struct field, variable) is the one parsed reference accepted; one
        # in another parsed header is not.
        self.assertEqual(f(ref_file=self.MAIN, main_decl=True), (M.FORWARD_OPAQUE, "Forward_Decl 0.7"))
        self.assertEqual(f(ref_file=self.MAIN, main_decl=True, in_imp=True), (M.DROP, "Skip 3"))
        self.assertIsNone(f(ref_file="/h/valid.h", main_decl=True))
        self.assertIsNone(f(ref_file=None, main_decl=True))
        # ... and the record guards still hold for it: a parsed record keeps
        # its leaf rule (Forward_Decl 3 in the main header; the sibling
        # Imported 3 was removed by U89); builtin, anonymous, standard
        # records are unchanged.
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, file="/h/valid.h"))
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, file=self.MAIN))
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, file=None))
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, named=False))
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, std=True))
        self.assertIsNone(f(ref_file=self.MAIN, main_decl=True, kind=K.TYPEDEF_DECL))
        # The record: builtin (no file), anonymous, standard, parsed.
        self.assertIsNone(f(file=None))
        self.assertIsNone(f(named=False))
        self.assertIsNone(f(std=True))
        self.assertIsNone(f(file=self.MAIN))
        self.assertIsNone(f(file="/h/valid.h"))
        self.assertIsNone(f(kind=K.TYPEDEF_DECL))

    def test_type_ref(self):
        # U89: the declaration's file, `valid` and `main` are gone with the
        # sibling Import 1.5 branch (a record in valid.h was Import 1.5
        # under VALID).  Every non-std record or typedef is Forward_Decl 1.5,
        # wherever it is declared.
        def f(decl_kind=K.STRUCT_DECL, std=False, in_imp=False, in_fwd=False, found=False):
            return self.ml(cursors.classify_type_ref(decl_kind, std, in_imp, in_fwd, found))
        self.assertEqual(f(in_fwd=True, std=True), (M.DROP, "Skip in_imports"))
        self.assertEqual(f(in_imp=True), (M.DROP, "Skip in_imports"))
        self.assertIsNone(f(found=True))
        self.assertIsNone(f(found=True, std=True))
        self.assertEqual(f(std=True, decl_kind=K.TYPEDEF_DECL), (M.STD_IMPORT, "Import 1.5"))
        self.assertEqual(f(), (M.FORWARD_OPAQUE, "Forward_Decl 1.5"))
        self.assertEqual(f(decl_kind=K.UNION_DECL), (M.FORWARD_OPAQUE, "Forward_Decl 1.5"))
        self.assertEqual(f(decl_kind=K.TYPEDEF_DECL), (M.FORWARD_TYPEDEF, "Forward_Decl 1.5"))

    def test_leaf(self):
        # U89: `main` is gone with the sibling Imported 3 branch (a record
        # in valid.h was Imported 3 under VALID); under the collector's
        # scope a sibling takes no leaf decision, as any external header.
        def f(file, kind=K.STRUCT_DECL, std=False):
            return self.ml(cursors.classify_leaf(file, kind, std, self.SCOPE))
        self.assertEqual(f("/x/o.h", K.TYPEDEF_DECL, True), (M.STD_IMPORT, "Imported 3"))
        self.assertIsNone(f("/h/valid.h"))
        self.assertIsNone(f("/h/valid.h", K.TYPEDEF_DECL))
        self.assertEqual(f(self.MAIN), (M.FORWARD_OPAQUE, "Forward_Decl 3"))
        self.assertEqual(f(self.MAIN, K.UNION_DECL), (M.FORWARD_OPAQUE, "Forward_Decl 3"))
        self.assertIsNone(f(self.MAIN, K.FUNCTION_DECL))
        self.assertIsNone(f("/x/o.h"))
        # U102: a standard-library name declared in the scope is the
        # namespace's own declaration, never an import.
        self.assertEqual(f(self.MAIN, K.STRUCT_DECL, True), (M.FORWARD_OPAQUE, "Forward_Decl 3"))
        self.assertIsNone(f(self.MAIN, K.TYPEDEF_DECL, True))
        self.assertEqual(f(None, K.TYPEDEF_DECL, True), (M.STD_IMPORT, "Imported 3"))

    def test_finish(self):
        # U89: `utt_file` and `main` are gone with the sibling Imported 2
        # branch (an underlying record in valid.h was Imported 2, the
        # underlying required, under VALID).  Under the collector's scope a
        # typedef in valid.h is external: Forward_Decl 2 (and 2.2).
        # U60: `child` (the underlying definition is a namespace child)
        # skips the 2.2 alias only.
        def f(decl_file="/x/o.h", utt_kind=K.TYPEDEF_DECL, std=False, same=False, child=False):
            return [(c.mode, c.label, c.underlying) for c in cursors.classify_finish(
                decl_file, K.TYPEDEF_DECL, utt_kind, std, same, child, self.SCOPE)]
        self.assertEqual(f(std=True), [(M.STD_IMPORT, "Imported 2", False)])
        self.assertEqual(f(std=True, decl_file=self.MAIN), [(M.STD_IMPORT, "Imported 2", False)])
        self.assertEqual(f(), [(M.FORWARD_TYPEDEF, "Forward_Decl 2.2", True),
                               (M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(same=True), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(utt_kind=K.STRUCT_DECL), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(decl_file="/h/valid.h", utt_kind=K.STRUCT_DECL),
                         [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(decl_file=self.MAIN), [])
        self.assertEqual(f(decl_file=self.MAIN, utt_kind=K.STRUCT_DECL), [])
        self.assertEqual(f(child=True), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(child=True, same=True), [(M.FORWARD_TYPEDEF, "Forward_Decl 2", False)])
        self.assertEqual(f(child=True, std=True), [(M.STD_IMPORT, "Imported 2", False)])
        self.assertEqual(f(child=True, decl_file=self.MAIN), [])

    def test_record(self):
        f = cursors.classify_record
        self.assertIsNone(f(self.MAIN, K.STRUCT_DECL, self.MAIN))
        self.assertEqual(self.ml(f("/x/o.h", K.UNION_DECL, self.MAIN)), (M.FORWARD_OPAQUE, "Forward_Decl 4"))


if __name__ == "__main__":
    unittest.main()
