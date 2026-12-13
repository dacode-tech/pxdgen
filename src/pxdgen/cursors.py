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

import enum
import os
import re
import sys
import clang.cindex
from . import utils
from .constants import *
from typing import Optional, Generator, Set, Dict, Any, Tuple, List, NamedTuple

# WORKAROUND: add __hash__ to clang.cindex.Cursor
clang.cindex.Cursor.__hash__ = lambda x: x.hash


def specialize(cursor: clang.cindex.Cursor) -> CCursor:
    """
    Determine what abstracted class defined in this
    module to use for a specific cursor.

    @param cursor : A cursor to convert to a class from this module.
    @return       : The converted type.
    """
    if cursor.kind in BASIC_DATA_KINDS:
        return DataType(cursor)
    elif utils.is_constructor(cursor):
        return Constructor(cursor)
    elif cursor.kind in FUNCTION_KINDS:
        return Function(cursor)
    elif cursor.kind == clang.cindex.CursorKind.ENUM_DECL:
        return Enumeration(cursor)
    elif cursor.kind == clang.cindex.CursorKind.UNION_DECL:
        return Union(cursor)
    elif cursor.kind in TYPEDEF_KINDS:
        return Typedef(cursor)
    elif cursor.kind in STRUCTURED_DATA_KINDS:
        return Struct(cursor)
    elif cursor.kind == clang.cindex.CursorKind.MACRO_DEFINITION:
        return Macro(cursor)
    else:
        return CCursor(cursor)


_ANON_FIELD_TOKEN = re.compile(r"\**(?:\[\d*\])*")


def anon_field_path(child: "DataType") -> Optional[str]:
    """
    The C member path through which a field reaches the element type of
    its declarator (qemu:U161, D31): `f` for a plain field, `pp[0][0]`
    for `T **pp`, `ar[0][0]` for `T ar[2][3]`, `pa[0][0]` for `T *pa[3]`;
    each `[0]` strips one pointer or array level, in any order.
    None when the declarator has another shape (a pointer to an array,
    a reference), which is then marked unsupported rather than guessed.

    @param child: The field.
    @return: str or None.
    """
    _, token = utils.get_underlying_type(child.cursor.type)
    if not child.cursor.spelling or not _ANON_FIELD_TOKEN.fullmatch(token):
        return None
    return child.cursor.spelling + "[0]" * (token.count('*') + token.count('['))


def block(children: List[CCursor], name: str, header: str, restrict: bool, namespace: Namespace = None, hoist: bool = False, owner: Optional[Tuple[str, str]] = None) -> Generator[str, None, None]:
    """
    Iterate over the lines of a block type.

    @param children : The children of the block.
    @param name     : The name of the block. Used for naming anonymous types.
    @param header   : The header of the block to yield.
    @param restrict : A restricted space such as a C struct that must
                      have restricted declarations.
    @param hoist    : Whether the body is being copied into the parent
                      record (qemu:U154).
    @param owner    : For a C record, `(type, prefix)`: the C spelling of
                      the named record its fields are reached through,
                      and the member path from that record to this
                      body, ending in `.` (empty for the record itself;
                      an anonymous member shares its parent's).  A named
                      field of an anonymous struct or union type has its
                      synthetic type declared with the cname
                      `__typeof__(((type *)0)->prefix field)` (qemu:U161,
                      D31).  None when the record has no C spelling: such
                      a field of a C record is then marked unsupported.
    @return         : Generator[str]
    """
    forward_decls = dict()
    anonymous_decls = dict.fromkeys([])
    declared_types = set()

    # print("===============")
    # yield f"# ==== {namespace}"
    # import traceback
    # traceback.print_stack()
    if namespace:
        forward_decls = dict(namespace.forward_declarations)

    for child in children:
        if child.anonymous and not child.forward:
            # print(f"A: {child.name} {child.cursor.location}")
            anonymous_decls[child] = None
        # for assoc in CCursor._base_assoc_types(child.cursor):
        #     if assoc.anonymous and not assoc.forward:
        #         anonymous_decls[assoc] = None

    # for child in children:
    #     # if "sigset_t" in child.name:
    #     # print(f"Assoc: {child.name} {child.cursor.location}")
    #     if child.forward:
    #         if not namespace:
    #             forward_decls[child] = None
    #     elif child.anonymous:
    #         anonymous_decls[child] = None
    #     elif child.cursor.kind in ANON_KINDS:
    #         declared_types.add(child.name)
    #     for assoc in CCursor._base_assoc_types(child.cursor):
    #         if assoc.forward:
    #             if not namespace:
    #                 forward_decls[assoc] = None
    #         elif assoc.anonymous:
    #             anonymous_decls[assoc] = None
    #         elif assoc.cursor.kind in ANON_KINDS:
    #             declared_types.add(assoc.name)

    forward_decls = list(forward_decls.items())
    anonymous_decls = list(anonymous_decls.keys())
    prefix = '' if restrict else TAB

    # qemu:U64 (D24, amended): the constants of a namespace-level
    # anonymous enum that no declaration names as its type (the
    # REG32/FIELD expansion `enum { A_FOO = 4 };`) are typed constants,
    # `const <C type> NAME`, not members of a synthesised
    # `cdef enum pxdgen_anon_<name>_<i>`: Cython would type an
    # expression on such a constant as that enum, a name C does not
    # have.
    #
    # qemu:U108 (D24, amended 2026-12-12, route a): an anonymous enum
    # that a variable or field names, here or at struct scope, gets the
    # same constants, and the declaration naming it takes the enum's
    # underlying integer type (referenced_types).  When the constants or
    # the underlying type have no builtin spelling, or the enumerators
    # are C++ members (`S::X`) that a namespace-level constant would
    # misname, the constants are commented out as unsupported instead.
    # A struct-scope anonymous enum that nothing names keeps the enum
    # block, as before.
    enum_constants = {}
    referenced_types = {}
    named = [utils.get_underlying_type(child.cursor.type)[0].get_declaration()
             for child in children if isinstance(child, DataType)]
    for decl in anonymous_decls:
        if not isinstance(decl, Enumeration):
            continue
        if any(decl == n for n in named):
            enum_constants[decl], referenced_types[decl] = decl.referenced_lines()
        elif not restrict:
            consts = decl.constant_lines()
            if consts is not None:
                enum_constants[decl] = consts
    emitted = anonymous_decls
    anonymous_decls = [d for d in anonymous_decls if d not in enum_constants]

    # qemu:U161 (D31): in a C record, each anonymous struct or union
    # that a named field declares is given the cname naming its real C
    # type, `__typeof__(((Owner *)0)->path)`, where Owner is the named
    # record the field is reached through (a field of a C11 anonymous
    # member is promoted to it) and path the member path to the
    # declarator's element type.  The anonymous record's own fields are
    # reached through that path in turn.  A record with no owner
    # spelling, or a declarator anon_field_path cannot spell, leaves the
    # map without the declaration: the fields naming it are marked
    # unsupported instead, so no pxdgen_anon_ name reaches C.
    anon_cnames = {}
    if restrict and owner is not None:
        for child in children:
            if not isinstance(child, DataType):
                continue
            decl = utils.get_underlying_type(child.cursor.type)[0].get_declaration()
            if (decl.kind not in (clang.cindex.CursorKind.STRUCT_DECL,
                                  clang.cindex.CursorKind.UNION_DECL)
                    or decl.language != clang.cindex.LanguageKind.C):
                continue
            anon = next((d for d in anonymous_decls if d == decl), None)
            if anon is None or anon in anon_cnames:
                continue
            path = anon_field_path(child)
            if path is None:
                continue
            path = owner[1] + path
            anon_cnames[anon] = (f"__typeof__((({owner[0]} *)0)->{path})",
                                 (owner[0], path + "."))

    if not restrict:
        yield header

    for cursor in emitted:
        if cursor in enum_constants:
            for line in enum_constants[cursor]:
                yield prefix + line
            continue
        i = anonymous_decls.index(cursor)
        kwargs = {}
        if cursor in anon_cnames:
            kwargs["cname"], kwargs["owner"] = anon_cnames[cursor]
        elif (restrict and owner is not None
                and utils.is_anonymous_member(cursor.cursor)):
            # Its fields are promoted: reached through this owner.
            kwargs["owner"] = owner
        for line in cursor.lines(name=f"pxdgen_anon_{name}_{i}", typedef=True, **kwargs):
            yield prefix + line

    # yield f"# process: {name} restrict={restrict}"
    for decl, req in forward_decls:
        # if decl.name in declared_types:
        #     continue
        # yield TAB + f"# F: {decl.name} ({hash(decl)}) {decl.cursor.kind} {decl.cursor.location}"
        count = 0
        for line in decl.lines(typedef=True, restrict=True, mode=req.mode):
            if count > 0 and restrict:
                yield TAB*2 + "pass"
                break
            yield prefix + line
            count += 1

    if restrict:
        yield header

    typedefs = list()
    declared_typedefs = list()
    count = 0

    # qemu:U154: the members of a C11 anonymous struct or union member
    # are members of this record (contract 4).  Its pxdgen_anon_ type
    # is still declared above; its body lines, which already hold the
    # members of the anonymous members nested in it, are declared here,
    # in its place.  A name that would be declared twice, with this
    # record's own fields or another anonymous member's (Cython
    # renames keywords: `type` is `_type`), leaves the whole member
    # commented out as unsupported instead.
    member_names = {utils.rename_keywords(child.name)[0] for child in children
                    if isinstance(child, DataType)}

    for child in children:
        if utils.is_anonymous_member(child.cursor) and child in anonymous_decls:
            anon_name = f"pxdgen_anon_{name}_{anonymous_decls.index(child)}"
            # qemu:U161 (D31): the copy hoisted into the parent names a
            # member typed by an anonymous record with the same
            # pxdgen_anon_ type as the anonymous type's own declaration,
            # whose cname spells the promoted path from this owner
            # (retiring the U155 marker).
            lines = list(child.lines(name=anon_name, typedef=True, hoist=True,
                                     owner=owner))
            body = lines[lines.index(child.cython_header(True, anon_name)) + 1:]
            body = [line for line in body if line != TAB + "pass"]
            names = [utils.rename_keywords(n)[0]
                     for n in utils.anonymous_member_names(child.cursor)]
            clash = sorted({n for n in names
                            if n in member_names or names.count(n) > 1})
            if clash:
                kind = "union" if child.cursor.kind == clang.cindex.CursorKind.UNION_DECL else "struct"
                yield TAB + (f"# pxdgen: unsupported: anonymous {kind} member "
                             f"{anon_name} not hoisted: {', '.join(clash)} "
                             f"already declared")
                for line in body:
                    yield TAB + "#  " + line.strip()
                continue
            member_names.update(names)
            for line in body:
                if not line.strip().startswith('#'):
                    count += 1
                yield line
            continue
        if (child.anonymous and not child.forward
                and child in anonymous_decls
                and child.cursor.kind in ANON_KINDS
                and child.cursor.is_anonymous_record_decl()
                and child.cursor.language != clang.cindex.LanguageKind.C):
            # qemu:U156: a C++ anonymous union or struct member is not
            # hoisted (contract 4 is C11), but it must not be silently
            # dropped: mark it and keep its body commented out.
            kind = "union" if child.cursor.kind == clang.cindex.CursorKind.UNION_DECL else "struct"
            anon_name = f"pxdgen_anon_{name}_{anonymous_decls.index(child)}"
            yield TAB + (f"# pxdgen: unsupported: C++ anonymous {kind} "
                         f"member {anon_name} not hoisted")
            lines = list(child.lines(name=anon_name, typedef=True))
            body = lines[lines.index(child.cython_header(True, anon_name)) + 1:]
            for line in body:
                if line != TAB + "pass":
                    yield TAB + "#  " + line.strip()
            continue
        if child.anonymous or child.forward:
            continue
        if child.cursor.kind in ANON_KINDS and not child.name:
            typedefs.append(child)
            continue
        count += 1
        if isinstance(child, DataType):
            ut, token = utils.get_underlying_type(child.cursor.type)
            decl = ut.get_declaration()

            referenced = next((d for d in referenced_types if d == decl), None)
            if referenced is not None:
                ctype = referenced_types[referenced]
                if ctype is None:
                    # No builtin spelling (Enumeration.referenced_lines).
                    base = decl.enum_type.get_canonical().spelling
                    yield TAB + f"#  {base}{token} {child.name}"
                    count -= 1
                else:
                    yield TAB + child.retyped_declaration(ctype, token)
                continue

            try:
                ind = anonymous_decls.index(decl)
            except ValueError:
                ind = -1

            if ind != -1:
                i = token.find('[')

                if i != -1:
                    suffix = token[i:]
                    token = token[:i]
                else:
                    suffix = ''

                if (restrict
                        and decl.kind in (clang.cindex.CursorKind.STRUCT_DECL,
                                          clang.cindex.CursorKind.UNION_DECL)
                        and decl.language == clang.cindex.LanguageKind.C
                        and anonymous_decls[ind] not in anon_cnames):
                    # qemu:U161 (D31): no cname spells the type (no owner
                    # spelling, or an unsupported declarator shape).
                    kind = "union" if decl.kind == clang.cindex.CursorKind.UNION_DECL else "struct"
                    yield TAB + (f"# pxdgen: unsupported: field {child.name} "
                                 f"has an anonymous {kind} type C cannot name")
                    yield TAB + f"#  pxdgen_anon_{name}_{ind}{token} {child.name}{suffix}"
                    count -= 1
                    continue

                yield TAB + f"pxdgen_anon_{name}_{ind}{token} {child.name}{suffix}"
                continue
        elif isinstance(child, Typedef):
            ut, token = utils.get_underlying_type(child.cursor.underlying_typedef_type)
            utd = ut.get_declaration()

            # if child.name == "AccelCPUState":
            #     print("ADD-1", child.name, utd.spelling, utd.kind, utd.spelling in declared_types)

            # if (utd.spelling == child.name and token == '' and 
            #     (utd.kind in ANON_KINDS and utd.spelling in declared_types)):
            #     continue

            try:
                ind = typedefs.index(utd)
            except ValueError:
                ind = -1

            if ind != -1:
                td = typedefs.pop(ind)

                for line in td.lines(name=child.name, typedef=True):
                    yield TAB + line

                declared_typedefs.append((td, child.name))
                continue

            found = False

            for decl, name in declared_typedefs:
                if decl == utd:
                    yield TAB + f"ctypedef {name}{token} {child.name}"
                    found = True
                    break

            if found:
                continue

        if (restrict and child.cursor.kind in ANON_KINDS
                and utils.is_member_tag_unsupported(child.cursor)):
            # A C++ member type of a struct or union: Cython cannot nest
            # its declaration there; the declarations naming it are
            # commented out too (is_typename_unsupported).
            yield TAB + (f"# pxdgen: unsupported: C++ member type "
                         f"{child.cursor.type.spelling} cannot be declared "
                         f"inside a Cython struct or union")
            for line in child.lines(typedef=True):
                yield TAB + "#  " + line
            count -= 1
            continue

        for i, line in enumerate(child.lines(typedef=True)):
            commented = line.strip().startswith('#')
            if restrict and isinstance(child, Function) and child.is_static_method:
                yield TAB + ("#  " if commented else '') + "@staticmethod"
            yield TAB + line

        if i == 0 and commented:
            count -= 1

    if not count:
        yield TAB + "pass"


def record_owner(cursor: clang.cindex.Cursor, name: str, cname: Optional[str],
                 spelling: str, owner: Optional[Tuple[str, str]]) -> Optional[Tuple[str, str]]:
    """
    The `(type, prefix)` owner a C record's fields are reached through
    (block, qemu:U161): the owner given by the enclosing block (an
    anonymous member, or an anonymous field type, which also has its
    cname), else the record itself under the C spelling of its Cython
    header.  None for C++ and for a synthetic `pxdgen_anon_` name with
    no owner given: C has no spelling for it.

    @param cursor  : The record's cursor.
    @param name    : The Cython name it is declared under.
    @param cname   : Its quoted cname, if any.
    @param spelling: The C spelling Cython gives the header without one.
    @param owner   : The owner given by the enclosing block.
    @return: tuple or None.
    """
    if cursor.language != clang.cindex.LanguageKind.C:
        return None
    if owner is not None:
        return owner
    if cname is not None or name.startswith("pxdgen_anon_"):
        return None
    return spelling, ""


class CCursor:
    def __init__(self, cursor: clang.cindex.Cursor):
        self.cursor = cursor
        self._address = "::".join((self.location, self.name)).strip("::")

    def __iter__(self):
        return self.cursor.get_children()

    def __eq__(self, other: Any):
        if isinstance(other, CCursor):
            return other.cursor == self.cursor
        if isinstance(other, clang.cindex.Cursor):
            return self.cursor == other
        raise NotImplementedError(f"CCursor not comparable to type {type(other)}")

    def __hash__(self) -> int:
        return self._address.__hash__()

    @property
    def is_definition(self):
        return self.cursor.is_definition()

    @property
    def is_space(self):
        return self.cursor.kind in SPACE_KINDS

    @property
    def is_functional(self):
        return self.cursor.kind in FUNCTION_KINDS

    @property
    def is_structured_data(self):
        return self.cursor.kind in STRUCTURED_DATA_KINDS

    @property
    def is_static(self) -> bool:
        """
        Whether the storage for this element is static.

        @return: Boolean.
        """
        return self.cursor.storage_class == clang.cindex.StorageClass.STATIC

    @property
    def parent(self) -> Optional[CCursor]:
        p = self.cursor.lexical_parent
        return None if p is None else specialize(p)

    @property
    def visible(self) -> bool:
        return self.cursor.access_specifier == clang.cindex.AccessSpecifier.PUBLIC

    @property
    def file(self) -> Optional[str]:
        try:
            return os.path.abspath(self.cursor.location.file.name)
        except AttributeError:
            return None

    @property
    def anonymous(self) -> bool:
        return utils.is_anonymous(self.cursor)

    @property
    def forward(self) -> bool:
        return utils.is_forward_decl(self.cursor)

    @property
    def name(self) -> str:
        return self.cursor.spelling

    @property
    def display(self) -> str:
        return self.cursor.displayname

    @property
    def namespace(self) -> str:
        return utils.get_cursor_namespace(self.cursor)

    @property
    def location(self) -> str:
        return utils.get_cursor_location(self.cursor)

    @property
    def address(self) -> str:
        return self._address

    @property
    def unsupported(self) -> bool:
        """
        Whether this declaration uses a C++ construct
        unsupported by Cython.

        @return: bool.
        """
        unsupported_types = (clang.cindex.TypeKind.BLOCKPOINTER,)

        if self.cursor.type.kind in unsupported_types:
            return True

        for child in self.cursor.get_children():
            if child.kind in TYPE_REFS:
                d = child.get_definition() or child.type.get_declaration()

                if utils.is_alias_unsupported(d):
                    return True

        return (utils.is_typename_unsupported(self.cursor.type) or
                utils.is_int128_unsupported(self.cursor.type))

    def lines(self, **kwargs) -> Generator[str, None, None]:
        raise NotImplementedError(f"Abstract method `lines` called in CCursor abstract class with cursor {self.cursor.kind}:{self.cursor.spelling}")

    def __repr__(self):
        return f"<{type(self).__name__} {self.name}>"

    def __str__(self):
        return f"<{type(self).__name__} {self.name}>"


class DataType(CCursor):
    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents a simple variable or constant declaration,
        function parameter, struct/class/union field, etc.

        @param cursor: Associated Clang cursor.
        """
        super().__init__(cursor)

    @property
    def unsupported(self) -> bool:
        if self.is_function_pointer:
            for child in self.cursor.get_children():
                if child.kind == clang.cindex.CursorKind.PARM_DECL:
                    if DataType(child).unsupported:
                        return True

        return super().unsupported

    @property
    def is_function_pointer(self) -> bool:
        return utils.is_function_pointer(self.cursor.type)

    @property
    def declaration(self) -> str:
        """
        The declaration of this Member in Cython syntax.

        @return: Cython syntax str.
        """
        if self.unsupported:
            return f"#  {self.cursor.type.spelling} {self.name}"

        if self.is_function_pointer:
            return self._function_ptr_declaration

        ut, token = utils.get_underlying_type(self.cursor.type)
        utd = ut.get_declaration()

        # If the anonymous declaration has not already been handled, default
        if utils.is_anonymous(utd):
            # Pointer coersion is easier for void* than array of chars
            if token.count('*') == len(token):
                typename = f"void{token}"
            else:
                typename = f"char[{self.cursor.type.get_size()}]"
        else:
            typename = self.typename

        if self.cursor.kind == clang.cindex.CursorKind.VAR_DECL:
            typename = f"extern {typename}"

        # Clang refers to arrys in int[20] syntax
        # This block extracts the array size portion,
        # and is saved to suffix so that the end
        # result looks like int data[20]
        suffix = ''
        ob = typename.find('[')

        if ob != -1:
            suffix = typename[ob:]
            typename = typename[:ob].strip()

        name, as_name = utils.rename_keywords(self.name)
        return f"{utils.convert_dialect(typename)} {name}{suffix}{as_name}"

    def retyped_declaration(self, base: str, token: str) -> str:
        """
        This declaration with its type replaced by `base` wrapped in the
        pointer/array `token` of get_underlying_type (qemu:U108): the
        underlying integer type of the anonymous enum the declaration
        names, spelled like a declaration of that type.

        @param base : The Cython base type, e.g. `unsigned int`.
        @param token: The pointer/array token, e.g. `*` or `[3]`.
        @return: Cython syntax str.
        """
        typename = base + token
        if self.cursor.kind == clang.cindex.CursorKind.VAR_DECL:
            typename = f"extern {typename}"

        suffix = ''
        ob = typename.find('[')

        if ob != -1:
            suffix = typename[ob:]
            typename = typename[:ob].strip()

        name, as_name = utils.rename_keywords(self.name)
        return f"{typename} {name}{suffix}{as_name}"

    @property
    def typename(self) -> str:
        return utils.full_type_repr(self.cursor.type, self.cursor)

    @property
    def _function_ptr_declaration(self) -> str:
        """
        Special declaration for function pointers.

        @return: str.
        """
        typename = self.typename
        i = typename.index(')')

        return utils.convert_dialect(typename[:i] + self.name + typename[i:])

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines of this DataType.

        @param kwargs: None.
        @return: Generator of lines.
        """
        yield self.declaration


class Macro(CCursor):
    """
    A macro definition (-f defines).

    D14 (qemu:U83): an object-like macro that is a valid constant
    expression is emitted as a typed declaration without an initializer,
    `const <canonical C type> NAME`; the C compiler evaluates the body
    wherever Cython uses the name.  The type is not inferred from the
    tokens: the owning Namespace asks libclang for it with a
    `__typeof__(NAME)` probe (see `probe_macro_types`) and hands the
    result to `set_probe`.

    Classification, in order:

    - function-like: dropped (`function-like`);
    - no tokens after the name, comments ignored, or only balanced
      parentheses (`()`, `(( ))`): dropped (`empty`);
    - a `;`, `{` or `}` token, or unbalanced `()`/`[]`: no expression
      can contain them, so the macro is dropped (`non-constant`) without
      a probe, which also keeps a broken body out of the probe source;
    - a candidate that a later definition of the same name replaces:
      dropped (`redefined`), so a name is declared at most once;
    - a candidate whose name the namespace already declares (an enum
      member, a function, a type; `#define X X`): dropped
      (`redeclared`), so Cython never sees the name twice;
    - every other macro is a probe candidate: a probe that is not a
      constant initializer (`static const` in C, `static constexpr` in
      C++), or that overflows (integer overflow, shift count or shift
      overflow), gives `non-constant`; a constant of a type with no
      Cython-known canonical spelling gives `string` for a non-narrow
      string literal and `unsupported-type` otherwise; the rest is
      emitted.  When the probe translation unit cannot be loaded at
      all, every candidate is dropped as `probe-failed`.

    Emitted types (from the canonical type, qualifiers dropped): the C
    integer and floating types by their canonical spelling, `_Bool` as
    `bint`, an unscoped enumeration as its underlying integer type
    (a C++ scoped enumeration does not convert implicitly and is
    `unsupported-type`), and a narrow character array or pointer to
    char (a string literal) as `const char*`.  Typedef names never
    appear.

    Known properties of emitting the C body rather than a value:

    - the body keeps its C meaning, precedence included: a body without
      enclosing parentheses, `#define U 1 + 2`, makes the Cython
      expression `U * 2` compile to C `1 + 2 * 2`, 5, as it would in C;
    - a null pointer constant of a char pointer type, `((char *)0)`, is
      declared `const char*` like a string; converting it to a Python
      object dereferences NULL.  Only string literals are meant here,
      but the probe types the expression and cannot see its value.
    """
    DROP_FUNCTION_LIKE = "function-like"
    DROP_EMPTY = "empty"
    DROP_STRING = "string"
    DROP_NON_CONSTANT = "non-constant"
    DROP_UNSUPPORTED_TYPE = "unsupported-type"
    DROP_REDEFINED = "redefined"
    DROP_REDECLARED = "redeclared"
    DROP_PROBE_FAILED = "probe-failed"

    _UNPROBED = object()
    _REDEFINED = object()
    _REDECLARED = object()
    _PROBE_FAILED = object()

    def __init__(self, cursor):
        super().__init__(cursor)
        self._result = None
        self._tokens = None
        self._probe = Macro._UNPROBED

    def _classify_tokens(self) -> Tuple[Optional[str], List[str]]:
        """
        The token stage, which needs no probe.

        @return: (drop reason, None) for a macro dropped on its tokens,
                 or (None, body token spellings) for a probe candidate.
        """
        if self._tokens is None:
            self._tokens = self._token_stage()
        return self._tokens

    def _token_stage(self) -> Tuple[Optional[str], List[str]]:
        if self.cursor.is_macro_function():
            return self.DROP_FUNCTION_LIKE, None
        tokens = list(self.cursor.get_tokens())
        # libclang yields the comments inside the replacement as COMMENT
        # tokens; they are not part of the value.
        body = [t.spelling for t in tokens[1:]
                if t.kind != clang.cindex.TokenKind.COMMENT]
        if not [t for t in body if t not in ('(', ')')]:
            # `#define X`, `()`, `(( ))`: nothing to evaluate.
            return self.DROP_EMPTY, None
        if not self._balanced(body):
            return self.DROP_NON_CONSTANT, None
        return None, body

    @staticmethod
    def _balanced(body: List[str]) -> bool:
        """
        Whether a replacement can stand inside one declaration: no
        statement or block punctuation and balanced `()`/`[]`.
        """
        stack = []
        pairs = {')': '(', ']': '['}
        for t in body:
            if t in (';', '{', '}'):
                return False
            if t in ('(', '['):
                stack.append(t)
            elif t in pairs:
                if not stack or stack.pop() != pairs[t]:
                    return False
        return not stack

    @property
    def probe_candidate(self) -> bool:
        """Whether the type of this macro must be probed."""
        return self._classify_tokens()[0] is None

    def set_probe(self, result: Optional[clang.cindex.Type]) -> None:
        """
        Record the probe outcome: the canonical type of
        `__typeof__(NAME)` when `static const __typeof__(NAME) p = NAME;`
        compiled, else None.  Must precede the first evaluation.
        """
        self._probe = result

    def set_redefined(self) -> None:
        """
        Mark a definition that a later definition of the same name in the
        header replaces; it is dropped as `redefined`.
        """
        self._probe = Macro._REDEFINED

    def set_redeclared(self) -> None:
        """
        Mark a macro whose name the namespace already declares; it is
        dropped as `redeclared`.
        """
        self._probe = Macro._REDECLARED

    def set_probe_failed(self) -> None:
        """
        Mark a candidate whose probe translation unit could not be
        loaded; it is dropped as `probe-failed`.
        """
        self._probe = Macro._PROBE_FAILED

    @property
    def probe_type(self) -> Optional[str]:
        """The probed canonical type spelling, for diagnostics."""
        if isinstance(self._probe, clang.cindex.Type):
            return self._probe.spelling
        return None

    # Canonical type kinds with a Cython-known spelling.
    _SCALARS = {
        clang.cindex.TypeKind.BOOL: "bint",
        clang.cindex.TypeKind.CHAR_S: "char",
        clang.cindex.TypeKind.CHAR_U: "char",
        clang.cindex.TypeKind.SCHAR: "signed char",
        clang.cindex.TypeKind.UCHAR: "unsigned char",
        clang.cindex.TypeKind.SHORT: "short",
        clang.cindex.TypeKind.USHORT: "unsigned short",
        clang.cindex.TypeKind.INT: "int",
        clang.cindex.TypeKind.UINT: "unsigned int",
        clang.cindex.TypeKind.LONG: "long",
        clang.cindex.TypeKind.ULONG: "unsigned long",
        clang.cindex.TypeKind.LONGLONG: "long long",
        clang.cindex.TypeKind.ULONGLONG: "unsigned long long",
        clang.cindex.TypeKind.FLOAT: "float",
        clang.cindex.TypeKind.DOUBLE: "double",
        clang.cindex.TypeKind.LONGDOUBLE: "long double",
    }
    _NARROW_CHARS = (clang.cindex.TypeKind.CHAR_S, clang.cindex.TypeKind.CHAR_U)
    _ARRAYS = (clang.cindex.TypeKind.CONSTANTARRAY,
               clang.cindex.TypeKind.INCOMPLETEARRAY)

    @classmethod
    def cython_type(cls, ctype: clang.cindex.Type) -> Optional[str]:
        """
        The Cython spelling for a probed canonical type, or None when
        there is no faithful builtin spelling.
        """
        kind = ctype.kind
        if kind == clang.cindex.TypeKind.ENUM:
            decl = ctype.get_declaration()
            if decl.is_scoped_enum():
                return None
            return cls._SCALARS.get(decl.enum_type.get_canonical().kind)
        if kind in cls._SCALARS:
            return cls._SCALARS[kind]
        if kind in cls._ARRAYS:
            element = ctype.get_array_element_type().get_canonical()
            return "char*" if element.kind in cls._NARROW_CHARS else None
        if kind == clang.cindex.TypeKind.POINTER:
            pointee = ctype.get_pointee().get_canonical()
            return "char*" if pointee.kind in cls._NARROW_CHARS else None
        return None

    def _evaluate(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Classify the definition.

        @return: (declaration line, None) for an emitted constant, or
                 (None, drop reason) for a dropped macro.
        """
        reason, body = self._classify_tokens()
        if reason:
            return None, reason
        if self._probe is Macro._REDEFINED:
            return None, self.DROP_REDEFINED
        if self._probe is Macro._REDECLARED:
            return None, self.DROP_REDECLARED
        if self._probe is Macro._PROBE_FAILED:
            return None, self.DROP_PROBE_FAILED
        if not isinstance(self._probe, clang.cindex.Type):
            # Unprobed or not a constant initializer.
            return None, self.DROP_NON_CONSTANT
        ctype = self.cython_type(self._probe)
        if ctype is None:
            # A wide/UTF-16/UTF-32 string literal is a constant array of a
            # non-char type: keep its b2 reason.
            if any(t.endswith('"') for t in body):
                return None, self.DROP_STRING
            return None, self.DROP_UNSUPPORTED_TYPE
        return f"const {ctype} {self.cursor.spelling}", None

    @property
    def _evaluated(self) -> Tuple[Optional[str], Optional[str]]:
        # Lazy: specialize() also runs in Namespace._child_filter on every
        # macro of the translation unit, most of which are never emitted.
        if self._result is None:
            self._result = self._evaluate()
        return self._result

    @property
    def drop_reason(self) -> Optional[str]:
        """Why this macro is not emitted, or None when it is."""
        return self._evaluated[1]

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines for this macro definition: one typed declaration, or
        nothing for a dropped macro.

        @param kwargs: Optional keyword arguments.
        @return: Generator[str]
        """
        declaration = self._evaluated[0]
        if declaration is not None:
            yield declaration


PROBE_PREFIX = "__pxdgen_probe_"

# The probe's declaration specifier: `static const` is a constant
# initializer only in C; C++ accepts a dynamic initializer there
# (`static const int x = f();`), so C++ needs `constexpr`.
_PROBE_HEAD = (
    "#ifdef __cplusplus\n"
    "#define __pxdgen_probe_decl static constexpr\n"
    "#else\n"
    "#define __pxdgen_probe_decl static const\n"
    "#endif\n"
)
_PROBE_FIRST_LINE = 1 + _PROBE_HEAD.count("\n") + 1

# Warnings of the main parse stay warnings (a build -Werror must not
# reject a constant), except the ones that mean the value is not what
# the C body says: gcc -Werror rejects these wherever the macro is used.
# `-w` would silence the targeted -Werror= too, so it is not used.
PROBE_ARGS = ["-Wno-error",
              "-Werror=integer-overflow",
              "-Werror=shift-count-overflow",
              "-Werror=shift-overflow"]


class ProbeError(Exception):
    """The probe translation unit could not be parsed at all."""


def _probe_once(main_header: str, clang_args: List[str],
                names: List[str]) -> List[Optional[clang.cindex.Type]]:
    """
    One probe parse: an in-memory source (libclang unsaved file, never
    written) that includes the main header and declares
    `<decl> __typeof__(NAME) __pxdgen_probe_N = NAME;` for each name, one
    per line, `<decl>` being `static const` in C and `static constexpr`
    in C++.

    @return: per name, the canonical type of its probe VarDecl, or None
             when the declaration is missing or has an error on its line.
    @raise ProbeError: libclang could not load the translation unit.
    """
    ext = ".cpp" if main_header.endswith((".hpp", ".hh", ".hxx", ".H")) else ".c"
    probe = os.path.join(os.path.dirname(main_header), "__pxdgen_probe__" + ext)
    include = main_header.replace("\\", "\\\\").replace('"', '\\"')
    source = f'#include "{include}"\n' + _PROBE_HEAD + ''.join(
        f"__pxdgen_probe_decl __typeof__({n}) {PROBE_PREFIX}{i} = {n};\n"
        for i, n in enumerate(names))
    try:
        tu = clang.cindex.Index.create().parse(
            probe, list(clang_args) + PROBE_ARGS,
            unsaved_files=[(probe, source)],
            options=clang.cindex.TranslationUnit.PARSE_SKIP_FUNCTION_BODIES)
    except clang.cindex.TranslationUnitLoadError as e:
        raise ProbeError(str(e)) from e

    bad = set()
    for d in tu.diagnostics:
        loc = d.location
        if (d.severity >= 3 and loc.file is not None and
                loc.file.name == probe):
            bad.add(loc.line - _PROBE_FIRST_LINE)
    result: List[Optional[clang.cindex.Type]] = [None] * len(names)
    for c in tu.cursor.get_children():
        if (c.kind != clang.cindex.CursorKind.VAR_DECL or
                not c.spelling.startswith(PROBE_PREFIX)):
            continue
        loc = c.location
        if loc.file is None or loc.file.name != probe:
            continue
        i = int(c.spelling[len(PROBE_PREFIX):])
        if (i < len(names) and i not in bad and
                loc.line - _PROBE_FIRST_LINE == i):
            result[i] = c.type.get_canonical()
    return result


def probe_macro_types(main_header: str, clang_args: List[str],
                      names: List[str]) -> Dict[str, Optional[clang.cindex.Type]]:
    """
    The D14 type query: the canonical type of each object-like macro
    named, as libclang sees `__typeof__(NAME)` after the main header with
    the main parse's arguments, or None when `NAME` is not a valid
    static constant (C) or constexpr (C++) initializer.  The probe is a
    separate translation unit; the main parse, its cursors and the
    namespace are not touched.

    A failing probe can disturb the probes after it, both ways.  When the
    first parse rejects any name, the accepted ones are parsed again on
    their own until a parse accepts every name it was given, and each
    rejected name is then parsed once alone; only the solo parse decides
    a rejection.

    @param main_header: Absolute path of the parsed header.
    @param clang_args: The arguments of the main parse.
    @param names: Macro names, each once.
    @return: {name: canonical type or None}.
    @raise ProbeError: a probe translation unit could not be loaded.
    """
    types: Dict[str, Optional[clang.cindex.Type]] = dict.fromkeys(names)
    pending = list(names)
    rejected = set()
    while pending:
        got = _probe_once(main_header, clang_args, pending)
        accepted = [n for n, t in zip(pending, got) if t is not None]
        for n, t in zip(pending, got):
            types[n] = t
            if t is None:
                rejected.add(n)
        if len(accepted) == len(pending):
            break
        pending = accepted
    for n in names:
        if n in rejected:
            types[n] = _probe_once(main_header, clang_args, [n])[0]
    return types


class Function(CCursor):
    CYTHON_UNSUPPORTED = {
        "operator+=",
        "operator-=",
        "operator^=",
        "operator&=",
        "operator|=",
        "operator->",
        # Python name collisions
        "is",
        "global",
    }

    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents a functional type declaration.

        @param cursor: Clang cursor.
        """
        super().__init__(cursor)
        self._tmpl_params = utils.get_template_params(cursor)
        # get_arguments() yields nothing for function templates
        # testing cursor.kind manually for now to handle both cases
        self._args = [DataType(child) for child in cursor.get_children() if child.kind == clang.cindex.CursorKind.PARM_DECL]

    @property
    def is_static_method(self) -> bool:
        """
        Whether this function is a static method.

        @return: Boolean.
        """
        return self.cursor.is_static_method()

    @property
    def unsupported(self) -> bool:
        return (
            any(arg.unsupported for arg in self._args) or
            utils.is_typename_unsupported(self.cursor.result_type) or
            utils.is_int128_unsupported(self.cursor.result_type) or
            super().unsupported
        )

    @property
    def first_optional_arg_index(self) -> int:
        """
        Gets the first optional argument index for
        this function. Returns len(args) if there
        are no default parameters.

        @return: First optional argument index.
        """
        n = len(self._args)

        for i, arg in enumerate(self._args):
            if any(child.kind == clang.cindex.CursorKind.UNEXPOSED_EXPR for child in arg):
                n = i
                break

        return n

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        Generates the lines for this function. Functions with
        default parameter values will yield multiple overloads.

        @param kwargs: No kwargs to specify.
        @return: Generator over lines.
        """
        comment = (
            self.unsupported or
            self.cursor.spelling in Function.CYTHON_UNSUPPORTED or
            self.cursor.spelling.startswith('operator""')
        )
        n = self.first_optional_arg_index
        restype = utils.convert_dialect(utils.full_type_repr(self.cursor.result_type, self.cursor))

        for i in range(n, len(self._args) + 1):
            args = self._argument_declarations(i)
            prefix = "#  " if comment else ''

            if utils.is_function_pointer(self.cursor.result_type):
                i = restype.index(')')
                yield f"{prefix}{restype[:i]}{self.name}{self._tmpl_params}({', '.join(args)}){restype[i:]}"
            else:
                yield f"{prefix}{restype} {self.name}{self._tmpl_params}({', '.join(args)})"

    def _argument_declarations(self, nargs: int) -> Generator[str, None, None]:
        """
        Returns whether there was an error and the Cython argument
        declarations of this function.
        """

        for mem in self._args[:nargs]:
            # `=*` syntax seems to only work for cdef functions defined in pyx files
            # suffix = "=*" if any(child.kind == clang.cindex.CursorKind.UNEXPOSED_EXPR for child in mem) else ''
            yield utils.convert_dialect(mem.typename)

        # Variadic argument does not get represented in children or get_arguments()
        # So utils function uses tokens
        if utils.is_function_variadic(self.cursor):
            yield "..."


class Constructor(Function):
    def __init__(self, cursor: clang.cindex.Cursor):
        super().__init__(cursor)

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        Lines for this constructor.

        @param kwargs: None for this type.
        @return: Generator over lines.
        """
        spelling = self.name
        restype = "void " if self._tmpl_params else ''
        n = self.first_optional_arg_index

        try:
            spelling = spelling[:spelling.index('<')]
        except ValueError:
            pass

        for i in range(n, len(self._args) + 1):
            args = self._argument_declarations(i)

            yield ("#  " if self.unsupported else '') + f"{restype}{spelling}{self._tmpl_params}({', '.join(args)})"


class Enumeration(CCursor):
    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents an enum, given an enum Cursor.

        @param cursor: Clang cursor.
        """
        super().__init__(cursor)

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines of this enumeration.

        @param kwargs: typedef : bool - should this use the ctypedef syntax.
                       name    : str  - The name to use for this declaration.
        @return: Generator over lines.
        """
        name = kwargs.get("name", self.name)
        yield Enumeration.cython_header(kwargs.get("typedef", False), name,
                                        ctypedef=self._names_typedef(name))

        if kwargs.get("mode") in FORWARD_MODES:
            yield TAB + "pass"
            return

        if not self.is_definition:
            return

        for line in self.members():
            yield TAB + line

    def members(self) -> Generator[str, None, None]:
        """
        Iterator over the members of this enum.

        @return: Generator[str, None, None]
        """
        gen = 0
        for kind, spelling, enum_value in Enumeration.iterate(self.cursor):
            if kind == clang.cindex.CursorKind.ENUM_CONSTANT_DECL:
                gen += 1
                yield f"{spelling} = {enum_value}"

        if not gen:
            yield "pass"

    def constant_lines(self) -> Optional[List[str]]:
        """
        The constants of this enum as typed declarations without a value,
        `const <C type> NAME`, in source order (qemu:U64, D24 amended).

        The type is the canonical type of each enumerator, mapped like a
        D14 macro (`Macro.cython_type`): in C an enumerator is `int`, or,
        when its value does not fit `int` (GNU C, C23), the enum's
        underlying type, such as `unsigned int` for `0x80000000` and
        `unsigned long` on LP64 for `0xffffffff00000000`; in C++ it is the
        enum type, mapped to its underlying integer type.  The C compiler
        supplies the value wherever the generated C names the constant.

        @return: the lines, or None when the enum is not a definition, has
                 no enumerator, or an enumerator type has no builtin
                 spelling; the caller then keeps the enum block.
        """
        if not self.is_definition:
            return None
        lines = []
        for child in self.cursor.get_children():
            if child.kind != clang.cindex.CursorKind.ENUM_CONSTANT_DECL:
                continue
            ctype = Macro.cython_type(child.type.get_canonical())
            if ctype is None:
                return None
            lines.append(f"const {ctype} {child.spelling}")
        return lines or None

    def referenced_lines(self) -> Tuple[List[str], Optional[str]]:
        """
        The rendering of an anonymous enum that a variable or field names
        (qemu:U108, D24 amended 2026-12-12, route a).

        The enum is not declared: Cython would write its synthesised
        `pxdgen_anon_` name into C, which has no such type.  Its
        constants are declared as constant_lines() gives them, and the
        declaration naming the enum takes its underlying integer type,
        the second element.  That type has the enum's size and, in C,
        is its compatible type, so `&var` converts to a pointer to it;
        in C++ the enum is a distinct type and the address or an
        assignment through it does not compile.

        Commented out as unsupported instead, with no underlying type
        returned when the underlying or an enumerator type has no builtin
        spelling: the declaration is commented out too.  When the enum
        is a C++ member (its semantic parent is a C++ record), the
        enumerators are `S::X`, not namespace-scope names: the constants
        are commented out and the declaration keeps the underlying type.

        @return: (lines, Cython underlying type or None).
        """
        underlying = self.cursor.enum_type.get_canonical()
        ctype = Macro.cython_type(underlying)
        consts = self.constant_lines()
        if ctype is None or consts is None:
            lines = [f"# pxdgen: unsupported: anonymous enum underlying type "
                     f"{underlying.spelling} has no Cython spelling"]
            lines += ["#  " + line for line in self.members()]
            return lines, None
        parent = self.cursor.semantic_parent
        if (parent is not None and parent.kind in ANON_KINDS
                and parent.language == clang.cindex.LanguageKind.C_PLUS_PLUS):
            owner = "an anonymous record" if utils.is_anonymous(parent) else parent.spelling
            lines = [f"# pxdgen: unsupported: C++ member enumerators of "
                     f"{owner} cannot be declared at namespace scope"]
            lines += ["#  " + line for line in consts]
            return lines, ctype
        return consts, ctype

    @staticmethod
    def iterate(cursor: clang.cindex.Cursor) -> Generator[Tuple[clang.cindex.CursorKind, str, int], None, None]:
        for child in cursor.get_children():
            if child.kind == clang.cindex.CursorKind.ENUM_CONSTANT_DECL:
                yield child.kind, child.spelling, child.enum_value

    def _names_typedef(self, name: str) -> bool:
        # qemu:U160: an enum with no tag, named by a typedef, is `E` in
        # C, never `enum E`: declared under the typedef name, it takes
        # the ctypedef form, which Cython spells `E`.
        return name == self.cursor.spelling and utils.is_typedef_named_anon(self.cursor)

    @staticmethod
    def cython_header(typedef: bool, name: str, ctypedef: bool = False) -> str:
        """
        The Cython header declaration for this enum.

        @param typedef: Whether this is a typedef'd enum.
        @param name: The name to use for this declaration.
        @param ctypedef: Whether C names the enum by the typedef `name`
                         only (qemu:U160): the ctypedef form, which
                         Cython spells `name`, not `enum name`.
        @return: str.
        """
        if ctypedef:
            return f"ctypedef enum {name}:"
        return f"{'cdef ' if typedef else ''}enum {name}:"


class Union(CCursor):
    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents a union, given a union Cursor.

        @param cursor: Clang cursor.
        """
        super().__init__(cursor)
        self._children = list()

        for child in cursor.get_children():
            if utils.is_hoisted_tag(child):
                # Declared by the namespace (qemu:U148).
                continue
            if (child.kind == clang.cindex.CursorKind.FIELD_DECL and child.spelling) or child.kind in ANON_KINDS:
                self._children.append(specialize(child))

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines of this Union.

        @param kwargs: typedef : bool - Define using ctypedef syntax.
                       name    : str  - The name to use for this declaration.
        @return: Generator[str]
        """
        name = kwargs.get("name", self.name)
        cname = kwargs.get("cname")
        ctypedef = self._names_typedef(name)
        header = Union.cython_header(kwargs.get("typedef", False), name, cname,
                                     ctypedef=ctypedef)

        if not self.is_definition or kwargs.get("mode") in FORWARD_MODES:
            yield header
            yield TAB + "pass"
            return

        for line in block(
            self._children,
            name,
            header,
            True,
            hoist=kwargs.get("hoist", False),
            # qemu:U167: the owner of a typedef-named union is `U`.
            owner=record_owner(self.cursor, name, cname,
                               name if ctypedef else f"union {name}",
                               kwargs.get("owner"))
        ):
            yield line

    def _names_typedef(self, name: str) -> bool:
        # qemu:U160: a union with no tag, named by a typedef, is `U` in
        # C, never `union U`: declared under the typedef name, it takes
        # the ctypedef form, which Cython spells `U`.
        return name == self.cursor.spelling and utils.is_typedef_named_anon(self.cursor)

    @staticmethod
    def cython_header(typedef: bool, name: str, cname: Optional[str] = None,
                      ctypedef: bool = False) -> str:
        """
        The Cython header declaration for this union.

        @param typedef: Whether this is a typedef'd union.
        @param name: The name to use for this declaration.
        @param cname: The C spelling of the type, quoted after the name
                      (qemu:U161).  It takes the ctypedef form: Cython
                      would spell `cdef union X "c"` as `union c`.
        @param ctypedef: Whether C names the union by the typedef `name`
                         only (qemu:U160): the ctypedef form, which
                         Cython spells `name`, not `union name`.
        @return: str.
        """
        if cname is not None:
            return f'ctypedef union {name} "{cname}":'
        if ctypedef:
            return f"ctypedef union {name}:"
        return f"{'cdef ' if typedef else ''}union {name}:"


class Typedef(CCursor):
    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents a typedef, given the correct Clang Cursor.

        @param cursor: Clang typedef Cursor.
        """
        super().__init__(cursor)

    @property
    def underlying_type(self) -> clang.cindex.Type:
        """
        Unwraps the underlying type from pointers, arrays, etc.

        @return: The underlying type. A better form of `underlying_typedef_type`.
        """
        return utils.get_underlying_type(self.cursor.underlying_typedef_type)[0]

    @property
    def unsupported(self) -> bool:
        return (
            utils.is_typename_unsupported(self.cursor.underlying_typedef_type) or
            utils.is_typedef_int128_unsupported(self.cursor.underlying_typedef_type) or
            super().unsupported
        )

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        Cython lines for this typedef.

        @param kwargs: None.
        @return: str.
        """
        utt = self.cursor.underlying_typedef_type

        if "__builtin_va_list" in (self.name, utt.spelling):
            yield f"ctypedef void* {self.name}"
            return
        if self.unsupported:
            yield f"#  ctypedef {utt.spelling} {self.name}"
            return
        base = utils.int128_typedef_base(utt)
        if base is not None:
            # Host 128-bit integer (`__int128_t`, `typedef __int128 X`):
            # the C side keeps naming the typedef (int128_typedef_base).
            yield f"ctypedef {base} {self.name}"
            return

        result = utils.convert_dialect(utils.full_type_repr(utt, self.cursor))

        if utils.is_function_pointer(utt):
            # A function prototype can be typedefed but is not an lvalue reference
            if utt.kind == clang.cindex.TypeKind.FUNCTIONPROTO:
                yield "ctypedef " + result.replace("()", self.name, 1)
            else:
                i = result.index(')')
                yield "ctypedef " + result[:i] + self.name + result[i:]
            return

        ut, token = utils.get_underlying_type(utt)
        utd = ut.get_declaration()

        # If typedef of another type has not been handled from higher level context
        if utd.kind in ANON_KINDS and not result.strip():
            for line in specialize(utd).lines(name=self.name, typedef=True):
                yield line
            return

        # Do not reference to itself
        if result != self.name:
            yield f"ctypedef {result} {self.name}"
        else:
            yield f"# ctypedef {result} {self.name}"
        # yield f"ctypedef {result} {self.name} # {self.cursor.location}"


class Struct(CCursor):
    # Types yielded from members property
    INSTANCE_TYPES = (
        clang.cindex.CursorKind.FIELD_DECL,
        clang.cindex.CursorKind.CONSTRUCTOR,
        clang.cindex.CursorKind.CXX_METHOD,
        clang.cindex.CursorKind.FUNCTION_TEMPLATE,
        clang.cindex.CursorKind.TYPEDEF_DECL,
        clang.cindex.CursorKind.TYPE_ALIAS_DECL,
        clang.cindex.CursorKind.ENUM_DECL,
        clang.cindex.CursorKind.CLASS_DECL,
        clang.cindex.CursorKind.STRUCT_DECL,
        clang.cindex.CursorKind.CLASS_TEMPLATE,
        clang.cindex.CursorKind.UNION_DECL
    )

    def __init__(self, cursor: clang.cindex.Cursor):
        """
        Represents a Cython struct/cppclass, given the correct
        Clang Cursor.

        @param cursor: Clang struct/cppclass Cursor.
        """
        super().__init__(cursor)
        self._is_cppclass = utils.is_cppclass(cursor)
        self._children = list()
        self._tmpl_params = utils.get_template_params(cursor)

        for child in cursor.get_children():
            if (
                    child.access_specifier == clang.cindex.AccessSpecifier.PRIVATE or
                    child.kind not in Struct.INSTANCE_TYPES or
                    utils.is_extra_decl(child) or
                    (child.kind not in ANON_KINDS and not child.spelling) or
                    # Declared by the namespace (qemu:U148).
                    utils.is_hoisted_tag(child)
            ):
                continue
            self._children.append(specialize(child))

    @property
    def is_cppclass(self) -> bool:
        """
        Whether this is a C++ class or POD C struct.

        @return: Boolean.
        """
        return self._is_cppclass

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        Lines of this class/structure.

        @param kwargs: typedef : bool - Should this use ctypedef syntax.
                       name    : str  - The name to use for this declaration.
        @return: Generator[str]
        """
        name = kwargs.get("name", self.name)
        cname = kwargs.get("cname")
        typedef = kwargs.get("typedef", False)
        header = self.cython_header(typedef, name, cname)
        # restrict = kwargs.get("restrict", False)

        if kwargs.get("mode") in FORWARD_MODES:
            yield header
            yield TAB + "pass"
            return

        # if not self.is_definition:
        #     yield f"{self.cython_header(kwargs.get("typedef", False), name)}"
        #     yield TAB + "pass"
        #     return

        for line in block(
            self._children,
            name,
            header,
            True,
            hoist=kwargs.get("hoist", False),
            owner=None if self.is_cppclass else record_owner(
                self.cursor, name, cname,
                name if self._is_typedef(typedef, name) else f"struct {name}",
                kwargs.get("owner"))
        ):
            yield line

    def _is_typedef(self, typedef: bool, name: str) -> bool:
        # qemu:U92: a C struct with no same-name typedef is `struct X`
        # in C, never `X`: declared under its own tag, it takes the
        # non-ctypedef form, which Cython spells `struct X`.
        if typedef and name == self.cursor.spelling and utils.is_bare_tag(self.cursor):
            return False
        return typedef

    def cython_header(self, typedef: bool, name: str, cname: Optional[str] = None) -> str:
        """
        The Cython header for this struct/class.

        @param typedef: Whether this should be printed as a typedef.
        @param name: The name to use for this header.
        @param cname: The C spelling of the type, quoted after the name
                      in the ctypedef form (qemu:U161).
        @return: str.
        """
        typedef = self._is_typedef(typedef, name)
        if cname is not None and typedef and not self.is_cppclass:
            return f'ctypedef struct {name}{self._tmpl_params} "{cname}":'
        return "{}{} {}{}:".format(
            "ctypedef " if typedef and not self.is_cppclass else '',
            "cppclass" if self.is_cppclass else "struct",
            name,
            self._tmpl_params
        )


def _safe_attr(cursor: Any, name: str) -> Any:
    """
    Read one cursor attribute for a diagnostic: an attribute that raises
    is rendered as `<name: ExceptionType>` instead of raising again.
    """
    try:
        return getattr(cursor, name)
    except Exception as e:
        return f"<{name}: {type(e).__name__}>"


class Namespace:
    def __init__(self, cursors: list, recursive: bool, use_whitelist: bool, main_header: str,  valid_headers: set, search_paths: list, *_,
                 verbose: bool = False, clang_args: Optional[List[str]] = None):
        """
        Represents a Cython namespace declaration, given the following parameters.

        @param cursors: A list of cursors associated with this namespace.
        @param recursive: Whether this namespace should declare children from other headers, recursively.
        @param use_whitelist: Whether to use the whitelist feature of recursive parsing.
        @param main_header: The header file to accept declarations from.
        @param valid_headers: The set of headers being parsed.
        @param search_paths: Project search paths for resolving imports
        @param verbose: Print the namespace and collector debug trace to stdout.
        @param clang_args: The arguments of the main parse, reused by the
                           macro type probe (-f defines, D14).
        """
        self.cursors = [CCursor(c) for c in cursors]
        self.cpp_name = self.cursors[0].address if cursors[0].kind in SPACE_KINDS else ''
        self.recursive = recursive
        self.main_header = main_header
        self.valid_headers = valid_headers
        self.search_paths = search_paths
        self.children = dict.fromkeys([])
        self.declared_types = dict.fromkeys([])
        self.use_whitelist = use_whitelist
        self.class_space = all(utils.is_cppclass(c) for c in cursors)
        self._macros: Dict[clang.cindex.Cursor, Macro] = {}
        self.clang_args = list(clang_args or [])
        self._macros_probed = False

        for cursor in self.cursors:
            for children in cursor:
                # qemu:U169, U170: test the file first.  About 99 % of a
                # TU's top-level cursors lie outside the main header, and
                # _child_filter specialises the cursor it is given.  A
                # cursor here (a TU top-level cursor for the root C
                # namespace, a member for a named namespace or class)
                # that lies outside the main header, or whose
                # location.file is None, is skipped before _child_filter
                # runs at all.  An exception the filter or specialize()
                # would raise for such a cursor is therefore no longer
                # seen, e.g. from access_specifier, the class_space kind
                # check, is_extra_decl/get_definition, the Struct
                # member/parameter walk, get_template_params, CCursor
                # address work or RecursionError: the header no longer
                # fails for a declaration it never emits.  What still
                # fails it: find_namespaces reads the kind of every
                # file-bearing cursor it walks, all of the TU's top-level
                # ones included, so an unknown CursorKind there still
                # raises; and a kept declaration that reaches a type
                # outside the main header still has that type specialised
                # by the collector, so an exception there still fails the
                # header.  If .location or .file raises, the filter
                # reports it on stderr and drops the cursor; if only
                # File.name raises, the cursor is kept (not reachable
                # with libclang).
                try:
                    loc_file = children.location.file
                    if loc_file is None or os.path.abspath(loc_file.name) != self.main_header:
                        continue
                except AttributeError:
                    pass
                if not self._child_filter(children):
                    continue
                # qemu:U148: a C record or enum definition nested in
                # this record belongs to the namespace; it is declared
                # here, before the record whose fields name it.
                if children.kind in ANON_KINDS and children.is_definition():
                    for nested in utils.hoisted_tags(children):
                        if (self._child_filter(nested) and
                                os.path.abspath(nested.location.file.name) == self.main_header):
                            self.children[nested] = None
                self.children[children] = None

        if verbose:
            print("====================")
            for d in self.children.keys():
                print(f"C: {d.spelling}({hash(d)}) {d.kind} {d.location}")
            print("====================")

        # The collector's scope is the main header only (D15, U88): every
        # other header, parsed or not, is external to it, exactly as in file
        # mode, so a -r/-w run changes which files are generated, not what
        # each one declares.  valid_headers keeps its meaning for
        # find_namespaces and import_strings.
        self.collector = DeclCollector(self.main_header, {self.main_header}, self.children,
                                       verbose=verbose)
        for child in self.children.keys():
            self._fill_declarations(parent=None, cursor=child, depth=0, import_parent=None)

    # The collector owns the declaration state; the namespace reads its output
    # indexes.  The setters rebind the collector's index (the U7 trace hook
    # wraps these dicts per call).
    @property
    def forward_declarations(self) -> Dict[CCursor, Requirement]:
        return self.collector.forward_declarations

    @forward_declarations.setter
    def forward_declarations(self, value: Dict[CCursor, Requirement]):
        self.collector.forward_declarations = value

    @property
    def project_imports(self) -> Dict[CCursor, Requirement]:
        return self.collector.project_imports

    @project_imports.setter
    def project_imports(self, value: Dict[CCursor, Requirement]):
        self.collector.project_imports = value

    @property
    def has_declarations(self) -> bool:
        """
        Whether this space has any valid declarations.

        @return: Boolean.
        """
        return len(self.children) > 0

    def _specialize(self, cursor: clang.cindex.Cursor) -> CCursor:
        """
        specialize() for a child, with one shared Macro per macro cursor so
        lines() and dropped_macros classify each macro once.
        """
        if cursor.kind != clang.cindex.CursorKind.MACRO_DEFINITION:
            return specialize(cursor)
        macro = self._macros.get(cursor)
        if macro is None:
            macro = self._macros[cursor] = specialize(cursor)
        return macro

    def _probe_macros(self) -> None:
        """
        Give every object-like macro child its probed type (D14) before
        the first one is evaluated.  One probe parse covers the namespace;
        a namespace without candidates parses nothing.

        A name defined more than once in the header (`#undef` and a new
        `#define`) is probed once: the probe sees the definition in force
        after the header, which is the one the C compiler uses wherever
        Cython names the macro.  Only the last candidate definition of the
        name is declared; the earlier ones are dropped as `redefined`, so
        the pxd never declares a name twice.  A candidate named like a
        non-macro declaration of the namespace (an enum member, a
        function, a type) is dropped as `redeclared` and not probed.  A
        probe that libclang cannot load is reported once and its
        candidates are dropped as `probe-failed`.
        """
        if self._macros_probed:
            return
        self._macros_probed = True
        candidates = []
        for c in self.children.keys():
            if c.kind != clang.cindex.CursorKind.MACRO_DEFINITION:
                continue
            macro = self._specialize(c)
            if macro.probe_candidate:
                candidates.append(macro)
        if not candidates:
            return
        declared = set()
        for c in self.children.keys():
            if c.kind == clang.cindex.CursorKind.MACRO_DEFINITION:
                continue
            declared.add(c.spelling)
            if c.kind == clang.cindex.CursorKind.ENUM_DECL:
                declared.update(e.spelling for e in c.get_children()
                                if e.kind == clang.cindex.CursorKind.ENUM_CONSTANT_DECL)
        last = {}
        for m in candidates:
            name = m.cursor.spelling
            if name in declared:
                m.set_redeclared()
            else:
                last[name] = m
        types = None
        if last:
            try:
                types = probe_macro_types(self.main_header, self.clang_args, list(last))
            except ProbeError as e:
                print(f"[PxdGen] warning: macro type probe failed for "
                      f"{self.main_header}: {e}", file=sys.stderr)
        for macro in candidates:
            name = macro.cursor.spelling
            if name in declared:
                continue
            if last[name] is not macro:
                macro.set_redefined()
            elif types is None:
                macro.set_probe_failed()
            else:
                macro.set_probe(types[name])

    def _macro_drop_reason(self, cursor: clang.cindex.Cursor) -> Optional[str]:
        self._probe_macros()
        return self._specialize(cursor).drop_reason

    @property
    def dropped_macros(self) -> List[Tuple[str, str, Optional[str], int]]:
        """
        The macros of this namespace that lines() does not emit, in
        source order.

        @return: (name, drop reason, file, line) for each dropped macro.
        """
        result = []
        for c in self.children.keys():
            if c.kind != clang.cindex.CursorKind.MACRO_DEFINITION:
                continue
            reason = self._macro_drop_reason(c)
            if reason:
                loc = c.location
                result.append((c.spelling, reason,
                               loc.file.name if loc.file else None, loc.line))
        return result

    @property
    def forward_decls(self) -> List[CCursor]:
        """
        Empty declarations needed to resolve types that
        have not been included.

        @return: Set of CCursors of type declarations that
        need to be defined.
        """
        return self.forward_declarations.keys()

    def lines(self, rel_header_path: str, system_header: bool) -> Generator[str, None, None]:
        """
        Generator over the lines of this namespace.

        @param rel_header_path: The relative header path to the header where this namespace is defined.
        @param system_header: Whether angled brackets should be added to the header name.
        @return: Generator[str]
        """
        # Dropped macros never reach block(): a child that yields no line
        # would still count as a declaration there, and a block left
        # without one needs its `pass`.
        self._probe_macros()
        children = [c for c in (self._specialize(c) for c in self.children.keys())
                    if not (isinstance(c, Macro) and c.drop_reason)]
        name = self.cursors[0].address if self.cursors[0].cursor.kind in SPACE_KINDS else 'toplevel'

        for line in block(
            children,
            name,
            self.cython_header(rel_header_path, system_header),
            False,
            namespace=self
        ):
            yield line

    def cython_header(self, rel_header_path: str, system_header: bool) -> str:
        """
        The Cython header for this namespace.

        @param rel_header_path: Header path relative to the C compiler's include path.
        @param system_header: Whether angled brackets should be added to the header name.
        @return: The Cythonized header for this namespace.
        """
        header_name = rel_header_path.replace(os.path.sep, '/')
        header_name = f"<{header_name}>" if system_header else header_name
        base = f"cdef extern from \"{header_name}\""
        namespace = f" namespace \"{self.cpp_name}\":" if self.cpp_name else ':'

        return base + namespace

    def _std_import_allowed(self, t: CCursor, packed: bool) -> bool:
        """
        The guards shared by the libc/libcpp fallbacks for a standard
        import declared in a parsed header (qemu:U103, qemu:U147).

        Not when the namespace already declares the name (a forward,
        such as the Forward_Decl 2.2 alias of the U54 closure): declared
        or cimported, never both.  Not for the main header's own
        declarations (qemu:U102), nor in the packed `-r` mode without a
        whitelist, where get_import_string writes no same-namespace
        import.
        """
        return not (t in self.forward_declarations
                    or t.file == self.main_header or packed)

    def _std_without_module(self, t: CCursor, packed: bool) -> bool:
        """
        Whether the standard-library import `t`, declared in a parsed
        header, takes its libc/libcpp cimport as if the header were not
        parsed (qemu:U103).

        A standard import declared in a parsed header is cimported from
        that header's own pxd, which needs the header's module path.  A
        header parsed by `-r -w` but outside every search path has none:
        get_import_string warns and writes no import, and a typedef,
        struct field or variable naming the type leaves Cython an unknown
        identifier.  File mode cimports the same declaration from libc
        (D15: a `-r`/`-w` run declares what file mode declares), so this
        one does too, under the guards of _std_import_allowed.
        """
        if not self._std_import_allowed(t, packed):
            return False
        try:
            utils.get_module_path_from_file(t.cursor.location.file.name, self.search_paths)
        except FileNotFoundError:
            return True
        return False

    def import_strings(self, include_all: bool) -> List[str]:
        """
        Import strings required for this namespace.

        @param include_all: Whether all imports from unsubmitted headers
        should be inculded.
        @return: A set of import strings.
        """
        result = dict.fromkeys([])

        if self.recursive and self.use_whitelist:
            packed = False
        else:
            packed = self.recursive

        for t, req in self.project_imports.items():
            child = req.parent
            # Handle if import should be done via libc/libcpp
            stdpath = STD_IMPORTS.get(t.address)
            std_import = (None if stdpath is None else
                          f"from {stdpath} cimport {t.name} as {t.address.replace('::', '_')}")
            if stdpath is not None and (t.file not in self.valid_headers
                                        or self._std_without_module(t, packed)):
                result[std_import] = None
                continue

            default = self.main_header if self.recursive else None
            # print(child, t.cursor, t.address)
            res = utils.get_import_string(child, t.cursor, packed, self.search_paths, default)
            # print(child.location, child.spelling, "[", t.file, "]", res)

            if res is None and std_import is not None and self._std_import_allowed(t, packed):
                # qemu:U147: the importer is a closure-forwarded typedef
                # in the same parsed header (`typedef sig_atomic_t
                # *counter_p;` beside `typedef int sig_atomic_t;`), so
                # get_import_string writes no import, yet the namespace
                # does not declare the name either.  File mode cimports
                # it from libc (D15), so this does too.
                res = std_import

            if res is not None:
                result[res] = None

        return result.keys()

    def _child_filter(self, child: clang.cindex.Cursor):
        """
        Filters out invalid/invisible child cursors of this namespace.
        """
        if child.access_specifier == clang.cindex.AccessSpecifier.PRIVATE:
            return False
        if self.class_space and child.kind in Struct.INSTANCE_TYPES:
            return False
        if utils.is_extra_decl(child):
            return False
        if type(specialize(child)) is CCursor:
            return False
        try:
            return child.location.file is not None
        except AttributeError as e:
            # The diagnostic must not touch the attribute that just failed.
            print(f"SKIP attr error {_safe_attr(child, 'spelling')} "
                  f"{_safe_attr(child, 'kind')}: {e}", file=sys.stderr)
            return False
            
    def _fill_declarations(self, parent: Optional[clang.cindex.Cursor], cursor: clang.cindex.Cursor, depth: int,
                           import_parent: Optional[clang.cindex.Cursor]) -> None:
        """
        Collect the declarations required by one top-level child.

        The walk is iterative and owned by self.collector; this method is the
        per-root entry point.
        """
        self.collector.collect(parent=parent, cursor=cursor, depth=depth, import_parent=import_parent)


class RequirementMode(enum.Enum):
    """How a declaration referenced from the main header is satisfied."""
    FORWARD_OPAQUE = "forward_opaque"
    FORWARD_TYPEDEF = "forward_typedef"
    STD_IMPORT = "std_import"
    CIMPORT = "cimport"
    DROP = "drop"


FORWARD_MODES = (RequirementMode.FORWARD_OPAQUE, RequirementMode.FORWARD_TYPEDEF)
IMPORT_MODES = (RequirementMode.STD_IMPORT, RequirementMode.CIMPORT)


class Requirement(NamedTuple):
    """
    One collection decision, in the order it was taken.

    decl:   the specialized declaration.
    mode:   how it is satisfied; FORWARD_* replaces the old force_forward flag.
    label:  the debug label of the decision site ("Forward_Decl 0", ...).
    parent: for imports, the cursor the import string is resolved against.
    """
    decl: CCursor
    mode: RequirementMode
    label: str
    parent: Optional[clang.cindex.Cursor] = None


# Declaration classification.  Each function below is the decision taken at
# one site of the DeclCollector walk, as a pure function of facts the caller
# has already read from the cursors: files, kinds and booleans.  They take no
# cursor, touch no collector state and have no side effects; the caller owns
# `seen`, the children, the membership tests on its output indexes, the
# worklist, the emission and the debug output.  None means the site takes no
# decision and the walk goes on.
#
# `valid` is the collector's scope, which is the main header only (D15, U88):
# `file in valid` means `file == main`.  The rules only a parsed non-main
# header could reach (Import 1.5, Imported 2 and Imported 3 for a project
# declaration) were retired with it (U89); those labels remain for the
# standard-library imports only.  A scope wider than {main} would classify
# a non-main header's declarations as the main header's.

class Classification(NamedTuple):
    """
    The decision for one declaration.

    mode:       how it is required.
    label:      the debug label of the rule ("Forward_Decl 0", "Skip 2", ...).
    underlying: the requirement is for the underlying typedef's declaration
                (utt_decl), not for the declaration itself (Finish site only).
    """
    mode: RequirementMode
    label: str
    underlying: bool = False


def forward_mode(kind: clang.cindex.CursorKind) -> RequirementMode:
    """The forward-declaration mode for a declaration of this kind."""
    if kind in TYPEDEF_KINDS:
        return RequirementMode.FORWARD_TYPEDEF
    return RequirementMode.FORWARD_OPAQUE


def classify_context(has_import_parent: bool, import_parent_file: Optional[str],
                     parent_kind: Optional[clang.cindex.CursorKind],
                     valid: set) -> Optional[Classification]:
    """Any visit: a record reached from a record outside the parsed headers."""
    if has_import_parent and import_parent_file not in valid and parent_kind in ANON_KINDS:
        return Classification(RequirementMode.DROP, 'Skip 1')
    return None


def classify_typedef_record(file: Optional[str], kind: clang.cindex.CursorKind,
                            in_imports: bool, valid: set) -> Classification:
    """
    Pre-order: a record visited as the child or underlying type of a typedef.

    Skip 2: the record is in the main header, which declares it itself, so
    no forward is taken.  Reached when a main-header typedef that no root
    reaches (inside a C++ namespace, the f1_cxx_typedef shape) is visited
    through a typedef chain, and its child is the record it defines
    (`namespace N { typedef struct {...} T0; typedef T0 T; } typedef N::T
    U;`).  Before U88 a record in a parsed non-main header took it too.
    """
    if file in valid:
        return Classification(RequirementMode.DROP, 'Skip 2')
    if not in_imports:
        return Classification(forward_mode(kind), 'Forward_Decl 0')
    return Classification(RequirementMode.DROP, 'Skip 3')


def classify_opaque_typedef_record(file: Optional[str], kind: clang.cindex.CursorKind,
                                   self_named: bool, main_typedef: bool, std_import: bool,
                                   in_imports: bool, valid: set) -> Optional[Classification]:
    """
    A record with no definition anywhere, declared outside the parsed
    headers, named by the type reference of a typedef.  The typedef is
    either of the same name (`typedef struct X X;` repeated in the main
    header, the monitor/monitor.h `Monitor` shape, F2) or any typedef in
    the main header (`main_typedef`, U84): a renaming (`typedef struct Foo
    Bar;`), a pointer (`typedef struct PT *PTp;`) or the result of a
    function pointer (`typedef struct FR *(*FnRet)(...);`).  Without a
    forward the typedef renders as the `# ctypedef X X` comment or as
    `ctypedef Foo Bar`, and the record is undeclared.

    `self_named`: the record and the typedef have the same name, wherever
    the typedef is.  `main_typedef`: the type reference is in the main
    header; the record must then have a file of its own (a builtin record
    cannot be declared by name).  A renaming typedef outside the main
    header is left to the forward typedef closure
    (classify_declarator_record, Forward_Decl 0.7).

    None: not this case; the record is visited as a leaf, as before.  A
    standard-library record (`struct tm`) is left to the leaf's import; a
    record declared in the main header keeps the leaf rule (Forward_Decl
    3).
    """
    if not (self_named or (main_typedef and file is not None)):
        return None
    if std_import or kind not in ANON_KINDS or file in valid:
        return None
    if in_imports:
        return Classification(RequirementMode.DROP, 'Skip 3')
    return Classification(forward_mode(kind), 'Forward_Decl 0.5')


# The declarators whose type reference may name a record for
# classify_declarator_record's `main_declarator` (U87, U90).
MAIN_DECLARATOR_KINDS = (
    clang.cindex.CursorKind.PARM_DECL,
    clang.cindex.CursorKind.FUNCTION_DECL,
    clang.cindex.CursorKind.FIELD_DECL,
    clang.cindex.CursorKind.VAR_DECL,
)


def classify_declarator_record(ref_file: Optional[str], file: Optional[str],
                               kind: clang.cindex.CursorKind, named: bool, std_import: bool,
                               in_imports: bool, main_declarator: bool,
                               valid: set, main: str) -> Optional[Classification]:
    """
    The forward typedef closure (U54): a record with no definition anywhere,
    named in the declarator of a typedef outside the parsed headers, directly
    or as a function parameter (`typedef struct IRQState *qemu_irq;`).  The
    leaf rule takes no decision outside the parsed headers, so without a
    forward the typedef names an undeclared type.  `ref_file` is the file of
    the reference.  None: not this case, the record is visited as a leaf, as
    before.  A record without a name or a file of its own (builtin,
    anonymous) cannot be declared by name; a standard record is left to the
    leaf's import; a record declared in the main header keeps the leaf rule
    (Forward_Decl 3).

    `main_declarator`: the reference is parented by a declarator kind in
    MAIN_DECLARATOR_KINDS: a function parameter (`void g(struct Ext *e);`,
    U87), a function result (`struct Ext *get(void);`), a struct field
    (`struct H { struct Ext *f; };`) or a variable (`extern struct Ext
    *v;`, U90).  The four are one shape: the record is declared only
    outside the parsed headers, the leaf rule takes no decision there, and
    the rendered declarator would name an undeclared type.  libclang gives
    each the same TYPE_REF, parented by the PARM_DECL, FUNCTION_DECL,
    FIELD_DECL or VAR_DECL, so only the parent kind differs.

    What is admitted, exactly: a reference outside the parsed headers is
    admitted for any parent kind (as for a typedef's declarator), and a
    reference inside the parsed headers only when it is in the main header
    and `main_declarator` holds.  The first case also covers a declarator
    the main header renders from text it includes (a field from a header
    `#include`d inside a main-header struct body).  A reference by a
    main-header typedef (`typedef struct Foo Bar;`) is not a main
    declarator and keeps returning None: classify_opaque_typedef_record
    decides that record first (U84, Forward_Decl 0.5).
    """
    if ref_file is None or kind not in ANON_KINDS:
        return None
    if ref_file in valid and not (main_declarator and ref_file == main):
        return None
    if file is None or not named or std_import or file in valid:
        return None
    if in_imports:
        return Classification(RequirementMode.DROP, 'Skip 3')
    return Classification(forward_mode(kind), 'Forward_Decl 0.7')


def classify_type_ref(decl_kind: clang.cindex.CursorKind,
                      std_import: bool, in_imports: bool, in_fwd: bool,
                      utt_found: bool) -> Optional[Classification]:
    """
    A type reference with a definition outside the namespace's children.
    None: the underlying type is walked first and the Finish site decides.

    The declaration's file takes no part: before U89 a record in a parsed
    non-main header was Import 1.5, unreachable since the scope is the main
    header (U88); it is Forward_Decl 1.5 as in file mode.
    """
    if in_imports or in_fwd:
        return Classification(RequirementMode.DROP, 'Skip in_imports')
    if utt_found:
        return None
    if std_import:
        return Classification(RequirementMode.STD_IMPORT, 'Import 1.5')
    return Classification(forward_mode(decl_kind), 'Forward_Decl 1.5')


def classify_leaf(file: Optional[str], kind: clang.cindex.CursorKind, std_import: bool,
                  valid: set) -> Optional[Classification]:
    """
    A childless cursor that is not a type reference.  Forward_Decl 3: a
    record declared, without members, in the main header (`struct X;`).
    Before U89 any declaration in a parsed non-main header was Imported 3,
    unreachable since the scope is the main header (U88).

    Imported 3 is a standard-library declaration outside the scope.  A
    declaration in the scope is the namespace's own even when its name is
    a standard one (`struct tm;`, `typedef int sig_atomic_t;`): it is
    declared locally (Forward_Decl 3 for a record, the namespace's own
    rendering otherwise), never imported (qemu:U102).
    """
    if std_import and file not in valid:
        return Classification(RequirementMode.STD_IMPORT, 'Imported 3')
    if kind in ANON_KINDS and file in valid:
        return Classification(forward_mode(kind), 'Forward_Decl 3')
    return None


def classify_finish(decl_file: Optional[str], decl_kind: clang.cindex.CursorKind,
                    utt_kind: clang.cindex.CursorKind,
                    std_import: bool, same_spec: bool, utt_child: bool,
                    valid: set) -> Tuple[Classification, ...]:
    """
    Post-order, after the underlying type's walk: a typedef `decl` whose
    underlying type has the declaration `utt_decl`.  Returns the decisions in
    emission order.  `same_spec` is whether both specializations hash equal.
    `utt_child` is whether `utt_decl`, resolved to its definition, is one of
    the namespace's top-level children.

    A declaration whose definition is among the children is never
    forward-declared (qemu:U60): the namespace declares it itself, so the
    underlying typedef alias (Forward_Decl 2.2) is skipped; the typedef
    itself still takes Forward_Decl 2.  The Visit path applies the same
    rule (`decl in self.children`).

    The underlying declaration's file takes no part: before U89 one in a
    parsed non-main header was required itself (Imported 2, underlying),
    unreachable since the scope is the main header (U88).
    """
    if std_import:
        return (Classification(RequirementMode.STD_IMPORT, 'Imported 2'),)
    if decl_file not in valid:
        alias = ()
        if (not same_spec and not utt_child
                and utt_kind == clang.cindex.CursorKind.TYPEDEF_DECL):
            alias = (Classification(forward_mode(utt_kind), 'Forward_Decl 2.2', True),)
        return alias + (Classification(forward_mode(decl_kind), 'Forward_Decl 2'),)
    return ()


def classify_record(file: Optional[str], kind: clang.cindex.CursorKind,
                    main: str) -> Optional[Classification]:
    """Post-children: a record with members."""
    if file == main:
        return None
    return Classification(forward_mode(kind), 'Forward_Decl 4')


class Visit(NamedTuple):
    """Worklist item: enter `cursor` (the recursive call)."""
    cursor: clang.cindex.Cursor
    parent: Optional[clang.cindex.Cursor]
    import_parent: Optional[clang.cindex.Cursor]
    depth: int


class Finish(NamedTuple):
    """Worklist item: post-order work for `cursor`, run after its pushed subtree."""
    label: str
    cursor: clang.cindex.Cursor
    parent: Optional[clang.cindex.Cursor]
    import_parent: Optional[clang.cindex.Cursor]
    decl: Optional[clang.cindex.Cursor]
    utt_decl: Optional[clang.cindex.Cursor]
    depth: int = 0


class Require(NamedTuple):
    """
    Worklist item: take `decision` for `spec` after the pushed subtree, the
    walk of the declarations it names (the forward typedef closure).
    """
    spec: CCursor
    decision: Classification
    parent: Optional[clang.cindex.Cursor]
    depth: int


class DeclCollector:
    def __init__(self, main_header: str, scope: set, children: dict,
                 verbose: bool = False):
        """
        Collects the forward declarations and imports one namespace of one
        (translation unit, main header) needs, with an explicit worklist.

        @param main_header: The header file declarations are accepted from.
        @param scope: The headers the collector treats as parsed; every
                      other header is external.  Namespace passes
                      {main_header} (D15, U88), so a directory-mode run
                      collects exactly as file mode.  The classifiers'
                      `valid` parameter receives this set; since U89
                      they carry no rule for a parsed non-main header,
                      so the scope must be {main_header}.
        @param children: The namespace's top-level children (read only).
        @param verbose: Print the collector debug trace to stdout.
        """
        self.main_header = main_header
        self.scope = scope
        self.children = children
        self.debug = verbose
        # Keyed by the Cursor: hash is clang_hashCursor (kind + one data
        # word), equality is clang_equalCursors.  Reference cursors to one
        # declaration share the hash but are unequal (each names its own
        # reference site), so every TYPE_REF site is visited.  A repeated
        # forward insertion is recorded as a DROP by _record; the other
        # revisit paths take their own decision (or none).
        self.seen: Set[clang.cindex.Cursor] = set()
        # Every decision, in order, including DROPs.
        self.requirements: List[Requirement] = []
        # Output indexes, in first-insertion order (the output order).  The
        # key is the first spec inserted.  A forward value is the first
        # Requirement for that key (a repeat becomes a DROP); an import
        # value is the latest Requirement.
        self.forward_declarations: Dict[CCursor, Requirement] = dict.fromkeys([])
        self.project_imports: Dict[CCursor, Requirement] = dict.fromkeys([])

    @staticmethod
    def _get_file_location(cursor: clang.cindex.Cursor) -> Optional[str]:
        """Safely get the absolute path of a cursor's file location."""
        try:
            return (os.path.abspath(cursor.location.file.name) 
                   if cursor.location and cursor.location.file 
                   else None)
        except (AttributeError, TypeError):
            return None

    def _record(self, spec: CCursor, decision: Classification, depth: int,
                parent: Optional[clang.cindex.Cursor] = None) -> Requirement:
        """
        Take one decision: append its Requirement and, unless it is a DROP,
        insert it into the output index for its mode.  `parent` is kept only
        for imports (the cursor the import string is resolved against).
        """
        debug = self.debug
        mode, label = decision.mode, decision.label
        # Every TYPE_REF site is visited, so a post-order Finish can reach
        # a declaration whose forward entry already exists with the same
        # mode.  Keep the first insertion and record the repeat as a DROP;
        # this also removes duplicate forward insertions that predate R6
        # (for example a repeated Forward_Decl 2.2 alias for uint64_t).  The
        # output reads only the key and the mode, so the first Requirement
        # is as good as the last.  The mode check is defensive: forward_mode
        # is fixed by the declaration's kind.
        existing = self.forward_declarations.get(spec)
        if (mode in FORWARD_MODES and existing is not None
                and existing.mode is mode):
            mode, label = RequirementMode.DROP, 'Skip in_imports'
        if debug:
            mark = '' if mode is RequirementMode.DROP else '+'
            print(f"{'  ' * depth}{mark}{label} ({spec.name}, {hash(spec)})")
        req = Requirement(spec, mode, label, parent if mode in IMPORT_MODES else None)
        self.requirements.append(req)
        if mode in IMPORT_MODES:
            self.project_imports[spec] = req
        elif mode in FORWARD_MODES:
            self.forward_declarations[spec] = req
        return req

    def collect(self, parent: Optional[clang.cindex.Cursor], cursor: clang.cindex.Cursor, depth: int,
                import_parent: Optional[clang.cindex.Cursor]) -> None:
        """
        Depth-first walk from `cursor`.  Children are pushed reversed and
        `seen` is checked at pop time, which equals the recursive call-time
        check: child k's whole subtree, including its Finish items, is popped
        before child k+1.
        """
        stack: List[Any] = [Visit(cursor, parent, import_parent, depth)]
        while stack:
            item = stack.pop()
            if type(item) is Finish:
                self._finish(item)
            elif type(item) is Require:
                self._record(item.spec, item.decision, item.depth, item.parent)
            else:
                self._visit(item, stack)

    def _visit(self, item: Visit, stack: list) -> None:
        cursor, parent, import_parent, depth = item
        debug = self.debug

        # Guard against cycles
        if cursor in self.seen:
            if debug:
                print(f"{'  ' * depth}Skipping already processed node: {cursor.spelling} ({hash(cursor)})")
            return
        self.seen.add(cursor)

        cursor_file = self._get_file_location(cursor)
        parent_file = self._get_file_location(parent)
        import_parent_file = self._get_file_location(import_parent)

        if debug:
            print(f"{'  ' * depth}Processing({len(self.seen)}): {cursor.spelling}({hash(cursor)}) [cursor={cursor.kind},parent={parent.kind if parent else None},iparent={import_parent.kind if import_parent else None}] is_def={cursor.is_definition()} cur_file={cursor.location}")

        parent_kind = parent.kind if parent else None
        decision = classify_context(bool(import_parent), import_parent_file, parent_kind,
                                    self.scope)
        if decision is not None:
            # Skip 1 records no Requirement, as before R4.
            if debug:
                print(f"{'  ' * depth}{decision.label}")
            return

        # Pre-order: a record named only through its typedef.
        if parent_kind == clang.cindex.CursorKind.TYPEDEF_DECL and cursor.kind in ANON_KINDS:
            if (utils.is_anonymous(cursor) and cursor_file not in self.scope
                    and parent.underlying_typedef_type.get_declaration() != cursor):
                # An anonymous record inside the declarator of a typedef
                # outside the parsed headers (`typedef struct {...} *P;`,
                # reached by the forward typedef closure or a typedef
                # chain): no name declares it, so no forward is recorded.
                # A typedef naming it directly (`typedef struct {...} T;`)
                # keeps the rule below.
                if debug:
                    print(f"{'  ' * depth}Skip anonymous declarator record")
                return
            spec = specialize(cursor)
            decision = classify_typedef_record(cursor_file, spec.cursor.kind,
                                               spec in self.project_imports, self.scope)
            self._record(spec, decision, depth)
            return

        has_childrens = False
        children = []
        for child in cursor.get_children():
            has_childrens = True
            if child.kind in [clang.cindex.CursorKind.COMPOUND_STMT, clang.cindex.CursorKind.PAREN_EXPR]:
                continue

            # Get child's file location
            child_file = self._get_file_location(child)

            # === CASE 1: Child is from main header ===
            if child_file == self.main_header:
                if debug:
                    print(f"{'  ' * depth}Main header child: {child.spelling} [{child.kind}] {child_file}")
                children.append(Visit(child, cursor, cursor, depth + 1))
                continue

            if child_file in self.scope:
                if debug:
                    print(f"{'  ' * depth}Valid header child: {child.spelling} [{child.kind}] {child_file}")
                continue

            children.append(Visit(child, cursor, cursor, depth + 1))

        if has_childrens:
            if cursor.kind in ANON_KINDS:
                # Post-children: runs after the whole pushed subtree.
                stack.append(Finish('Forward_Decl 4', cursor, parent, import_parent, None, None, depth))
            stack.extend(reversed(children))
            return

        if debug:
            print(f"{'  ' * depth}No childrens")
        if not (cursor.kind in TYPE_REFS or
                (parent and parent.kind in TYPEDEF_KINDS and
                    cursor.kind in STRUCTURED_DATA_KINDS and
                    cursor.spelling)):
            self._leaf(cursor, parent, cursor_file, depth)
            return

        decl = cursor.get_definition()

        if decl is None:
            if debug:
                print(f"{'  ' * depth}No declaration: {cursor.spelling} [{cursor.kind}, ref={cursor.referenced.kind}, parent={parent.kind}] {cursor_file}")
            referenced = cursor.referenced
            if (cursor.kind in TYPE_REFS and parent_kind in TYPEDEF_KINDS
                    and referenced.kind in ANON_KINDS):
                spec = specialize(referenced)
                decision = classify_opaque_typedef_record(
                    self._get_file_location(referenced), referenced.kind,
                    referenced.spelling == parent.spelling,
                    cursor_file == self.main_header,
                    bool(STD_IMPORTS.get(spec.address)),
                    spec in self.project_imports, self.scope)
                if decision is not None:
                    self._record(spec, decision, depth + 1)
                    return
            if (cursor.kind in TYPE_REFS and referenced.kind in ANON_KINDS
                    and parent_kind in TYPEDEF_KINDS + MAIN_DECLARATOR_KINDS):
                # Forward typedef closure: a record named in the declarator
                # of a typedef outside the parsed headers; or named by a
                # main-header parameter (U87), function result, struct
                # field or variable (U90).
                spec = specialize(referenced)
                decision = classify_declarator_record(
                    cursor_file, self._get_file_location(referenced), referenced.kind,
                    not utils.is_anonymous(referenced),
                    bool(STD_IMPORTS.get(spec.address)),
                    spec in self.project_imports,
                    parent_kind in MAIN_DECLARATOR_KINDS,
                    self.scope, self.main_header)
                if decision is not None:
                    self._record(spec, decision, depth + 1)
                    return
            if cursor.kind in TYPE_REFS + ANON_KINDS:
                stack.append(Visit(cursor.referenced, cursor, import_parent, depth + 1))
            if debug:
                print(f"{'  ' * depth}<<< 1 cur={cursor.spelling}")
            return

        if decl in self.children:
            if debug:
                print(f"{'  ' * depth}<<< 1.5")
            return

        decl_file = self._get_file_location(decl)

        spec = specialize(decl)
        spec_file = self._get_file_location(spec)

        utt = decl.underlying_typedef_type
        # libclang >= 22 returns the declaration the typedef names, which for
        # `typedef struct S S; struct S {...}` is the forward one (21 returned
        # the definition); resolve it, keeping NO_DECL_FOUND (no definition).
        utt_decl = utt.get_declaration()
        utt_decl = utt_decl.get_definition() or utt_decl

        if debug:
            print(f"{'  ' * depth}Type ref: {spec.name}({hash(decl)},utt={utt.kind}) [decl={spec.cursor.kind},utt_decl={utt.kind}] decl={decl_file} spec={spec_file}")

        in_imports = spec in self.project_imports
        in_fwd = spec in self.forward_declarations
        no_decl = utt_decl.kind == clang.cindex.CursorKind.NO_DECL_FOUND
        decision = classify_type_ref(decl.kind, bool(STD_IMPORTS.get(spec.address)),
                                     in_imports, in_fwd, not no_decl)
        if decision is None:
            # Post-order: the decision for `decl` follows its underlying type's walk.
            stack.append(Finish('Imported 2', cursor, parent, import_parent, decl, utt_decl, depth))
            # A record definition in the main header is walked by the
            # ordinary traversal, as a root or nested in one; visiting it here
            # would only mark it seen and drop its members' requirements.  A
            # typedef is still visited: its children are walked from here and
            # it may sit where no root reaches it (another C++ namespace).
            if not (utt_decl.kind in ANON_KINDS
                    and utt_decl.is_definition()
                    and self._get_file_location(utt_decl) == self.main_header):
                stack.append(Visit(utt_decl, decl, cursor, depth + 1))
            return

        if debug and decision.mode is RequirementMode.DROP:
            print(f"{'  ' * depth}Skip in_imports={in_imports} in_fwd={in_fwd} no_decl={no_decl}")
        if (decision.mode is RequirementMode.FORWARD_TYPEDEF
                and decl_file is not None and decl_file not in self.scope):
            # Forward typedef closure (U54): the typedef is re-declared
            # locally with a pointer, function or array type whose named
            # types (`gboolean (*GSourceFunc)(gpointer)`, `struct IRQState
            # *qemu_irq`) must be declared too.  Visit the typedef, which
            # walks the type references of its declarator only (a record
            # it names is not entered), and take the decision afterwards,
            # so the dependencies are inserted, and rendered, first.  The
            # visit is the one the typedef-chain path makes and does not
            # depend on the reference site, so `seen` guards it.
            #
            # Only typedefs outside the collector's scope are closed.  A
            # builtin (`__builtin_va_list`, no file) is forwarded but not
            # entered, so its compiler record `__va_list_tag` is not.  The
            # scope is the main header only (D15, U88), so a typedef in
            # another parsed header of a -r/-w run is closed like any
            # external one (qemu:U85).
            if debug:
                print(f"{'  ' * depth}Closure: {spec.name}")
            stack.append(Require(spec, decision, import_parent, depth))
            stack.append(Visit(decl, cursor, cursor, depth + 1))
            return
        self._record(spec, decision, depth, import_parent)
        if debug and decision.mode is not RequirementMode.DROP:
            print(f"{'  ' * depth}<<< 2 spec={spec.name} utt={utt_decl.spelling}")

    def _leaf(self, cursor: clang.cindex.Cursor, parent: Optional[clang.cindex.Cursor],
              cursor_file: Optional[str], depth: int) -> None:
        """A childless cursor that is not a type reference."""
        debug = self.debug
        if debug:
            print(f"{'  ' * depth}SKIP {cursor.kind}({cursor.spelling}) parent={parent.kind if parent else None}")
        if utils.is_anonymous(cursor):
            # An empty anonymous record (`struct {} end_reset_fields;`,
            # qemu:U146) is a definition without members, not a
            # `struct X;` forward: its enclosing record already declares
            # it under its pxdgen_anon_ name, as for one with members,
            # and a forward could only spell clang's raw
            # `struct (unnamed at <path>)`.
            if debug:
                print(f"{'  ' * depth}Skip empty anonymous record")
            return
        spec = specialize(cursor)
        decision = classify_leaf(cursor_file, cursor.kind, bool(STD_IMPORTS.get(spec.address)),
                                 self.scope)
        if decision is not None:
            self._record(spec, decision, depth, parent)

    def _finish(self, item: Finish) -> None:
        debug = self.debug
        depth = item.depth
        if item.label == 'Forward_Decl 4':
            self._finish_record(item)
            return

        cursor, decl, utt_decl = item.cursor, item.decl, item.utt_decl
        decl_file = self._get_file_location(decl)
        spec = specialize(decl)
        utt_spec = specialize(utt_decl)
        if debug:
            print(f"{'  ' * depth}<<< 3 spec={spec.name} utt={utt_decl.spelling}")
        # `utt_decl` is already resolved to its definition (_type_ref).
        utt_child = utt_decl in self.children
        decisions = classify_finish(decl_file, spec.cursor.kind, utt_spec.cursor.kind,
                                    bool(STD_IMPORTS.get(spec.address)), hash(spec) == hash(utt_spec),
                                    utt_child, self.scope)
        for decision in decisions:
            self._record(utt_spec if decision.underlying else spec, decision, depth, cursor)

    def _finish_record(self, item: Finish) -> None:
        """Post-children: a record with members, declared outside the main header."""
        debug = self.debug
        depth = item.depth
        cursor = item.cursor
        cursor_file = self._get_file_location(cursor)
        if debug:
            print(f"{'  ' * depth}Structured data {cursor.kind} {cursor_file}")
        decision = classify_record(cursor_file, cursor.kind, self.main_header)
        if decision is None:
            return

        spec = specialize(cursor)
        if debug:
            print(f"{'  ' * depth}Others({len(self.seen)}): {cursor.spelling}({hash(cursor)}) [{cursor.kind}] {cursor.location}")
        self._record(spec, decision, depth)
        if debug:
            print(f"{'  ' * depth}<<< 4")
