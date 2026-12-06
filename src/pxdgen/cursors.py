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

import os
import clang.cindex
from . import utils
from .constants import *
from typing import Optional, Generator, Set, Dict, Any, Tuple, List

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


def block(children: List[CCursor], name: str, header: str, restrict: bool, namespace: Namespace = None) -> Generator[str, None, None]:
    """
    Iterate over the lines of a block type.

    @param children : The children of the block.
    @param name     : The name of the block. Used for naming anonymous types.
    @param header   : The header of the block to yield.
    @param restrict : A restricted space such as a C struct that must
                      have restricted declarations.
    @return         : Generator[str]
    """
    forward_decls = dict.fromkeys([])
    anonymous_decls = dict.fromkeys([])
    declared_types = set()

    # print("===============")
    # yield f"# ==== {namespace}"
    # import traceback
    # traceback.print_stack()
    if namespace:
        forward_decls = dict.fromkeys(namespace.forward_decls)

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

    forward_decls = list(forward_decls.keys())
    anonymous_decls = list(anonymous_decls.keys())
    prefix = '' if restrict else TAB

    if not restrict:
        yield header

    for i, cursor in enumerate(anonymous_decls):
        for line in cursor.lines(name=f"pxdgen_anon_{name}_{i}", typedef=True):
            yield prefix + line 

    # yield f"# process: {name} restrict={restrict}"
    for decl in forward_decls:
        # if decl.name in declared_types:
        #     continue
        # yield TAB + f"# F: {decl.name} ({hash(decl)}) {decl.cursor.kind} {decl.cursor.location}"
        count = 0
        for line in decl.lines(typedef=True, restrict=True):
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

    for child in children:
        if child.anonymous or child.forward:
            continue
        if child.cursor.kind in ANON_KINDS and not child.name:
            typedefs.append(child)
            continue
        count += 1
        if isinstance(child, DataType):
            ut, token = utils.get_underlying_type(child.cursor.type)
            decl = ut.get_declaration()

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

        for i, line in enumerate(child.lines(typedef=True)):
            commented = line.strip().startswith('#')
            if restrict and isinstance(child, Function) and child.is_static_method:
                yield TAB + ("#  " if commented else '') + "@staticmethod"
            yield TAB + line

        if i == 0 and commented:
            count -= 1

    if not count:
        yield TAB + "pass"


class CCursor:
    def __init__(self, cursor: clang.cindex.Cursor):
        self.cursor = cursor
        self._force_forward = False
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
    def force_forward(self):
        return self._force_forward

    @force_forward.setter
    def force_forward(self, v: bool):
        self._force_forward = v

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
    def associated_types(self) -> List[CCursor]:
        """
        Get the associated types within this cursor.

        Example:
        Case: std::vector<std::map<std::string, int>>
        Result: [vector, map, string] (clang.cindex.Cursors)
        Remarks: Int is not included as it is built-in.
        @return: List of cursors containing the definition of each type.
        """
        return CCursor._base_assoc_types(self.cursor)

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

        return utils.is_typename_unsupported(self.cursor.type)

    @staticmethod
    def _base_assoc_types(cursor: clang.cindex.Cursor) -> List[CCursor]:
        result = dict.fromkeys([])

        for child in cursor.get_children():
            if child.kind in TYPE_REFS:
                cdef = child.get_definition()
                if cdef is not None:
                    result[specialize(cdef)] = None
                else:
                    cdef = child.type.get_declaration()
                    if cdef.kind != clang.cindex.CursorKind.NO_DECL_FOUND:
                        result[specialize(cdef)] = None

        return result.keys()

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
    def associated_types(self) -> List[CCursor]:
        """
        Override from base class to support
        function pointers.
        """
        result = dict.fromkeys(super().associated_types)

        if self.is_function_pointer:
            for child in self.cursor.get_children():
                if child.kind == clang.cindex.CursorKind.PARM_DECL:
                    for assoc in DataType(child).associated_types:
                        result[assoc] = None

        return result.keys()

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
    def __init__(self, cursor):
        super().__init__(cursor)

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines for this macro definition.

        @param kwargs: Optional keyword arguments.
        @return: Generator[str]
        """
        macro_type = "const int"
        tokens = [t.spelling for t in self.cursor.get_tokens()]
        func = self.cursor.is_macro_function()
        i = 1 if not func else (tokens.index(')') + 1)
        macro_def = ''.join(tokens[i:])
        eq = True

        if re.fullmatch(RE_CPP_INT, macro_def):
            macro_type = "const long"
        elif re.fullmatch(RE_CPP_HEX, macro_def):
            macro_type = "const unsigned long"
        elif re.fullmatch(RE_CPP_FLOAT, macro_def):
            macro_type = "const double"
            macro_def = macro_def.strip("fF")
        else:
            eq = False

        yield f"{macro_type} {tokens[0]}{'(...)' if func else f' = {macro_def}' if eq else ''}"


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
    def associated_types(self) -> Set[CCursor]:
        """
        Associated types for this function.

        @return: Set[CCursor]
        """
        result = dict.fromkeys(super().associated_types)

        for arg in self._args:
            for assoc in arg.associated_types:
                result[assoc] = None

        return result.keys()

    @property
    def unsupported(self) -> bool:
        return (
            any(arg.unsupported for arg in self._args) or
            utils.is_typename_unsupported(self.cursor.result_type) or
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
        yield Enumeration.cython_header(kwargs.get("typedef", False), kwargs.get("name", self.name))

        if self.force_forward:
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

    @staticmethod
    def iterate(cursor: clang.cindex.Cursor) -> Generator[Tuple[clang.cindex.CursorKind, str, int], None, None]:
        for child in cursor.get_children():
            if child.kind == clang.cindex.CursorKind.ENUM_CONSTANT_DECL:
                yield child.kind, child.spelling, child.enum_value

    @staticmethod
    def cython_header(typedef: bool, name: str) -> str:
        """
        The Cython header declaration for this enum.

        @param typedef: Whether this is a typedef'd enum.
        @param name: The name to use for this declaration.
        @return: str.
        """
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
            if (child.kind == clang.cindex.CursorKind.FIELD_DECL and child.spelling) or child.kind in ANON_KINDS:
                self._children.append(specialize(child))

    @property
    def associated_types(self) -> Set[CCursor]:
        result = dict.fromkeys([])

        for child in self._children:
            for assoc in child.associated_types:
                result[assoc] = None

        return result.keys()

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        The lines of this Union.

        @param kwargs: typedef : bool - Define using ctypedef syntax.
                       name    : str  - The name to use for this declaration.
        @return: Generator[str]
        """
        name = kwargs.get("name", self.name)

        if not self.is_definition or self.force_forward:
            yield Union.cython_header(kwargs.get("typedef", False), name)
            yield TAB + "pass"
            return

        for line in block(
            self._children,
            name,
            Union.cython_header(kwargs.get("typedef", False), name),
            True
        ):
            yield line

    @staticmethod
    def cython_header(typedef: bool, name: str) -> str:
        """
        The Cython header declaration for this union.

        @param typedef: Whether this is a typedef'd union.
        @param name: The name to use for this declaration.
        @return: str.
        """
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
                    (child.kind not in ANON_KINDS and not child.spelling)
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

    @property
    def associated_types(self) -> Set[CCursor]:
        result = dict.fromkeys([])

        for child in self._children:
            for assoc in child.associated_types:
                result[assoc] = None

        return result.keys()

    def lines(self, **kwargs) -> Generator[str, None, None]:
        """
        Lines of this class/structure.

        @param kwargs: typedef : bool - Should this use ctypedef syntax.
                       name    : str  - The name to use for this declaration.
        @return: Generator[str]
        """
        name = kwargs.get("name", self.name)
        # restrict = kwargs.get("restrict", False)

        if self.force_forward:
            yield self.cython_header(kwargs.get("typedef", False), name)
            yield TAB + "pass"
            return

        # if not self.is_definition:
        #     yield f"{self.cython_header(kwargs.get("typedef", False), name)}"
        #     yield TAB + "pass"
        #     return

        for line in block(
            self._children,
            name,
            self.cython_header(kwargs.get("typedef", False), name),
            True
        ):
            yield line

    def cython_header(self, typedef: bool, name: str) -> str:
        """
        The Cython header for this struct/class.

        @param typedef: Whether this should be printed as a typedef.
        @param name: The name to use for this header.
        @return: str.
        """
        return "{}{} {}{}:".format(
            "ctypedef " if typedef and not self.is_cppclass else '',
            "cppclass" if self.is_cppclass else "struct",
            name,
            self._tmpl_params
        )


class Namespace:
    def __init__(self, cursors: list, recursive: bool, use_whitelist: bool, main_header: str,  valid_headers: set, search_paths: list, *_):
        """
        Represents a Cython namespace declaration, given the following parameters.

        @param cursors: A list of cursors associated with this namespace.
        @param recursive: Whether this namespace should declare children from other headers, recursively.
        @param use_whitelist: Whether to use the whitelist feature of recursive parsing.
        @param main_header: The header file to accept declarations from.
        @param valid_headers: The set of headers being parsed.
        @param search_paths: Project search paths for resolving imports
        """
        self.cursors = [CCursor(c) for c in cursors]
        self.cpp_name = self.cursors[0].address if cursors[0].kind in SPACE_KINDS else ''
        self.recursive = recursive
        self.main_header = main_header
        self.valid_headers = valid_headers
        self.search_paths = search_paths
        self.children = dict.fromkeys([])
        self.forward_declarations = dict.fromkeys([])
        self.declared_types = dict.fromkeys([])
        self.project_imports = dict.fromkeys([])
        self.use_whitelist = use_whitelist
        self.class_space = all(utils.is_cppclass(c) for c in cursors)

        for cursor in self.cursors:
            for children in cursor:
                if not self._child_filter(children):
                    continue
                if os.path.abspath(children.location.file.name) == self.main_header:
                    self.children[children] = None

        debug = False
        if debug:
            print("====================")
            for d in self.children.keys():
                print(f"C: {d.spelling}({hash(d)}) {d.kind} {d.location}")
            print("====================")

        processed_nodes = set()
        for child in self.children.keys():
            self._fill_declarations(parent=None, cursor=child, depth=0, processed_nodes=processed_nodes, import_parent=None)
        # for child in self.children.keys():
        #     self._fill_declarations2(child)

    @property
    def has_declarations(self) -> bool:
        """
        Whether this space has any valid declarations.

        @return: Boolean.
        """
        return len(self.children) > 0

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
        children = [specialize(c) for c in self.children.keys()]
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

    def import_strings(self, include_all: bool) -> List[str]:
        """
        Import strings required for this namespace.

        @param include_all: Whether all imports from unsubmitted headers
        should be inculded.
        @return: A set of import strings.
        """
        result = dict.fromkeys([])

        for t, child in self.project_imports.items():
            if t.file not in self.valid_headers:
                # Handle if import should be done via libc/libcpp
                stdpath = STD_IMPORTS.get(t.address)

                if stdpath is not None:
                    result[f"from {stdpath} cimport {t.name} as {t.address.replace('::', '_')}"] = None
                    continue

            if self.recursive and self.use_whitelist:
                packed = False
            else:
                packed = self.recursive

            default = self.main_header if self.recursive else None
            # print(child, t.cursor, t.address)
            res = utils.get_import_string(child, t.cursor, packed, self.search_paths, default)
            # print(child.location, child.spelling, "[", t.file, "]", res)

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
        except AttributeError:
            print(f"SKIP attr error {child.spelling} {child.kind} {child.location.file}")
            return False
            
    def _get_file_location(self, cursor: clang.cindex.Cursor) -> Optional[str]:
        """Safely get the absolute path of a cursor's file location."""
        try:
            return (os.path.abspath(cursor.location.file.name) 
                   if cursor.location and cursor.location.file 
                   else None)
        except (AttributeError, TypeError):
            return None

    def _fill_declarations(self, parent: clang.cindex.Cursor, cursor: clang.cindex.Cursor, depth: int,
                         processed_nodes: Optional[Set[int]], import_parent: clang.cindex.Cursor) -> None:
        debug = False

        # Guard against cycles
        node_addr = hash(cursor)
        if node_addr in processed_nodes:
            if debug:
                print(f"{'  ' * depth}Skipping already processed node: {cursor.spelling} ({node_addr})")
            return
        processed_nodes.add(node_addr)

        cursor_file = self._get_file_location(cursor)
        parent_file = self._get_file_location(parent)
        import_parent_file = self._get_file_location(import_parent)

        if debug:
            print(f"{'  ' * depth}Processing({len(processed_nodes)}): {cursor.spelling}({hash(cursor)}) [cursor={cursor.kind},parent={parent.kind if parent else None},iparent={import_parent.kind if import_parent else None}] is_def={cursor.is_definition()} cur_file={cursor.location}")

        if import_parent and import_parent_file not in self.valid_headers and parent.kind in ANON_KINDS:
            if debug:
                print(f"{'  ' * depth}Skip 1")
            return

        if parent and parent.kind == clang.cindex.CursorKind.TYPEDEF_DECL and cursor.kind in ANON_KINDS:
            if cursor_file in self.valid_headers:
                if debug:
                    print(f"{'  ' * depth}Skip 2")
                return

            spec = specialize(cursor)
            if spec not in self.project_imports:
                spec.force_forward = True
                if debug:
                    print(f"{'  ' * depth}+Forward_Decl 0 ({spec.name}, {hash(spec)})")
                self.forward_declarations[spec] = None
            elif debug:
                print(f"{'  ' * depth}Skip 3")
            return

        # if parent and cursor_file not in self.valid_headers and parent.kind == clang.cindex.CursorKind.TYPEDEF_DECL:
        #     self.forward_declarations[specialize(parent)] = None
        #     return

        has_childrens = False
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
                self._fill_declarations(parent=cursor, cursor=child, import_parent=cursor, depth=depth + 1, processed_nodes=processed_nodes)
                if debug:
                    print(f"{'  ' * depth}<<<")
                continue

            if child_file in self.valid_headers:
                if debug:
                    print(f"{'  ' * depth}Valid header child: {child.spelling} [{child.kind}] {child_file}")
                #     self.project_imports[spec] = cursor
                # else:
                #     self.forward_declarations[spec] = None
                continue

            self._fill_declarations(parent=cursor, cursor=child, import_parent=cursor, depth=depth + 1, processed_nodes=processed_nodes)

        if not has_childrens:
            if debug:
                print(f"{'  ' * depth}No childrens")
            cursor_file = self._get_file_location(cursor)
            if (cursor.kind in TYPE_REFS or
                    (parent and parent.kind in TYPEDEF_KINDS and
                        cursor.kind in STRUCTURED_DATA_KINDS and
                        cursor.spelling)):
                decl = cursor.get_definition()

                if decl is None:
                    if debug:
                        print(f"{'  ' * depth}No declaration: {cursor.spelling} [{cursor.kind}, ref={cursor.referenced.kind}, parent={parent.kind}] {cursor_file}")
                    if cursor.kind in TYPE_REFS + ANON_KINDS:
                        ref_spec = specialize(cursor.referenced)
                        self._fill_declarations(parent=cursor, cursor=cursor.referenced, import_parent=import_parent, depth=depth+1, processed_nodes=processed_nodes)
                        # if import_parent_file not in self.valid_headers:
                        #     if debug:
                        #         print(f"{'  ' * depth}+Imported 1 ({ref_spec.name}, {hash(ref_spec)})")
                        #     self.project_imports[ref_spec] = import_parent
                        # else:
                        #     if debug:
                        #         print(f"{'  ' * depth}+Forward_Decl 1 ({ref_spec.name}, {hash(ref_spec)})")
                        #     ref_spec.force_forward = True
                        #     self.forward_declarations[ref_spec] = None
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
                utt_decl = utt.get_declaration()
                utt_file = self._get_file_location(utt_decl)
                # utt = utils.get_underlying_type(utt)[0]

                if debug:
                    print(f"{'  ' * depth}Type ref: {spec.name}({hash(decl)},utt={utt.kind}) [decl={spec.cursor.kind},utt_decl={utt.kind}] decl={decl_file} spec={spec_file}")

                if spec in self.project_imports or spec in self.forward_declarations:
                    print(f"{'  ' * depth}Skip in_imports={spec in self.project_imports} in_fwd={spec in self.forward_declarations} no_decl={utt_decl.kind == clang.cindex.CursorKind.NO_DECL_FOUND}")
                    return
                if utt_decl.kind == clang.cindex.CursorKind.NO_DECL_FOUND:
                    if STD_IMPORTS.get(spec.address) or (decl_file in self.valid_headers and decl_file != self.main_header and decl.kind in ANON_KINDS):
                        if debug:
                            print(f"{'  ' * depth}+Import 1.5 ({spec.name}, {hash(spec)})")
                        if STD_IMPORTS.get(spec.address):
                            self.project_imports[spec] = import_parent
                        else:
                            spec.force_forward = True
                            self.forward_declarations[spec] = None
                    elif not STD_IMPORTS.get(spec.address):
                        spec.force_forward = True
                        if debug:
                            print(f"{'  ' * depth}+Forward_Decl 1.5 ({spec.name}, {hash(spec)})")
                        self.forward_declarations[spec] = None
                    if debug:
                        print(f"{'  ' * depth}<<< 2 spec={spec.name} utt={utt_decl.spelling}")
                    return

                utt_spec = specialize(utt_decl)

                self._fill_declarations(parent=decl, cursor=utt_decl, import_parent=cursor, depth=depth+1, processed_nodes=processed_nodes)
                if debug:
                    print(f"{'  ' * depth}<<< 3 spec={spec.name} utt={utt_decl.spelling}")
                if STD_IMPORTS.get(spec.address) or (utt_file in self.valid_headers and utt_file != self.main_header):
                    if debug:
                        print(f"{'  ' * depth}+Imported 2 ({spec.name}, {hash(spec)}, utt_cur={hash(utt_spec.cursor)})")
                    if STD_IMPORTS.get(spec.address):
                        self.project_imports[spec] = cursor
                    else:
                        utt_spec.force_forward = True
                        self.forward_declarations[utt_spec] = None
                    # if hash(spec) != hash(utt_spec):
                    #     if debug:
                    #         print(f"{'  ' * depth}+Forward_Decl 2.1 ({utt_spec.name} [{utt_spec.cursor.kind}] {hash(utt_spec)})")
                    #     self.forward_declarations[utt_spec] = None
                elif decl_file not in self.valid_headers:
                    spec.force_forward = True
                    utt_spec.force_forward = True
                    if hash(spec) != hash(utt_spec) and utt_spec.cursor.kind == clang.cindex.CursorKind.TYPEDEF_DECL:
                        if debug:
                            print(f"{'  ' * depth}+Forward_Decl 2.2 ({utt_spec.name} [{utt_spec.cursor.kind}] {hash(utt_spec)})")
                        self.forward_declarations[utt_spec] = None
                    if debug:
                        print(f"{'  ' * depth}+Forward_Decl 2 ({spec.name} [{spec.cursor.kind}] {hash(spec)})")
                    self.forward_declarations[spec] = None
            else:
                if debug:
                    print(f"{'  ' * depth}SKIP {cursor.kind}({cursor.spelling}) parent={parent.kind if parent else None}")
                spec = specialize(cursor)
                if STD_IMPORTS.get(spec.address) or (cursor_file in self.valid_headers and cursor_file != self.main_header):
                    if debug:
                        print(f"{'  ' * depth}+Imported 3 ({spec.name}, {hash(spec)})")
                    if STD_IMPORTS.get(spec.address):
                        self.project_imports[spec] = parent
                    else:
                        spec.force_forward = True
                        self.forward_declarations[spec] = None
                elif cursor.kind in ANON_KINDS and cursor_file in self.valid_headers:
                    spec.force_forward = True
                    if debug:
                        print(f"{'  ' * depth}+Forward_Decl 3 ({spec.name}, {hash(spec)})")
                    self.forward_declarations[spec] = None

        elif cursor.kind in ANON_KINDS:
            cursor_file = self._get_file_location(cursor)
            if debug:
                print(f"{'  ' * depth}Structured data {cursor.kind} {cursor_file}")
            if cursor_file == self.main_header:
                return

            spec = specialize(cursor)
            spec.force_forward = True
            if debug:
                print(f"{'  ' * depth}Others({len(processed_nodes)}): {cursor.spelling}({hash(cursor)}) [{cursor.kind}] {cursor.location}")
                print(f"{'  ' * depth}+Forward_Decl 4 ({spec.name})")
            self.forward_declarations[spec] = None
            if debug:
                print(f"{'  ' * depth}<<< 4")




    def _fill_declarations2(self, cursor: clang.cindex.Cursor):
        stack = [(0, cursor)]
        debug = True

        if debug:
            print("##################")
        while len(stack):
            depth, current = stack.pop()

            print(f"% {" "*depth}---")
            for child in current.get_children():
                if child.kind not in (clang.cindex.CursorKind.COMPOUND_STMT, clang.cindex.CursorKind.PAREN_EXPR):
                    if depth == 0 or self.main_header == str(child.location.file):
                        print(f">1 {" "*depth}{current.spelling}({self.main_header == str(child.location.file)}): {child.is_anonymous()} {child.spelling} {child.kind} {str(child.location.file)}")
                        stack.append((depth if self.main_header == str(child.location.file) else depth+1, child))

                if debug:
                    print(f"+ {" "*depth}{current.spelling}({depth},{self.main_header == str(child.location.file)}): {child.is_anonymous()} {child.spelling} {child.kind} {str(child.location.file)}")

                if (child.kind in TYPE_REFS or
                        (current.kind == clang.cindex.CursorKind.TYPEDEF_DECL and
                         child.kind in STRUCTURED_DATA_KINDS and
                         child.spelling)):
                    decl = child.get_definition()

                    if decl is None:
                        if debug:
                            print(f"  {" "*depth}== {current.spelling}: {child.spelling} {child.kind} {child.location} {child.referenced.location.file}")
                        if child.kind in TYPE_REFS:
                            self.forward_declarations[specialize(child.referenced)] = None
                        continue

                    if decl in self.children:
                        continue

                    spec = specialize(decl)
                    if debug:
                        print(f"  {" "*depth}# {spec.name} {spec.cursor.kind} {spec.location}")

                    # Check to avoid parsing the same type multiple times.
                    # Greatly reduces the time required
                    if spec in self.project_imports or spec in self.forward_declarations:
                        continue

                    utt = decl.underlying_typedef_type
                    utt = utils.get_underlying_type(utt)[0]

                    if child in self.children or spec in self.children:
                        continue

                    if not self._child_filter(decl):
                        continue

                    if decl.location.file and os.path.abspath(decl.location.file.name) in self.valid_headers or STD_IMPORTS.get(spec.address):
                        if os.path.abspath(decl.location.file.name) == self.main_header:
                            print(f"  {" "*depth}@@@ {decl.spelling} {decl.kind} {os.path.abspath(decl.location.file.name)}")
                        associated = spec._base_assoc_types(decl)
                        has_associcated_children = False
                        has_anon_kinds = False
                        for a in associated:
                            if a.cursor in self.children:
                                has_associcated_children = True
                            if a.cursor.kind in ANON_KINDS:
                                has_anon_kinds = True
                        # Skip associated type that is defined in the current header
                        if has_associcated_children:
                            continue
                        if has_anon_kinds or STD_IMPORTS.get(spec.address):
                            if debug:
                                print(f"  {" "*depth}I: {decl.spelling} {decl.kind} {os.path.abspath(decl.location.file.name)}")
                            self.project_imports[spec] = current
                        else:
                            if debug:
                                print(f"  {" "*depth}F1: {decl.spelling} {decl.kind} {os.path.abspath(decl.location.file.name if decl.location.file else "/")}")
                            # stack.append((depth if self.main_header == str(decl.location.file) else depth+1, decl))
                            self.forward_declarations[spec] = None
                    else:
                        if utt.kind in ANON_KINDS or utt.kind in (clang.cindex.TypeKind.FUNCTIONPROTO, clang.cindex.TypeKind.ELABORATED):
                            if depth == 0 or self.main_header == str(decl.location.file):
                                print(f">2 {" "*depth}{decl.spelling}({self.main_header == str(decl.location.file)}): {decl.is_anonymous()} {decl.spelling}")
                                stack.append((depth if self.main_header == str(decl.location.file) else depth+1, decl))
                        if debug:
                            print(f"  {" "*depth}F2: {decl.spelling} {decl.kind} {os.path.abspath(decl.location.file.name if decl.location.file else "/")}")
                        self.forward_declarations[spec] = None
                elif child.kind in ANON_KINDS and child.spelling and str(child.location.file) != self.main_header:
                    spec = specialize(child)
                    if spec.anonymous:
                        continue
                    if debug:
                        print(f"F3: {child.spelling} {child.kind} {os.path.abspath(child.location.file.name if child.location.file else "/")}")
                    self.forward_declarations[spec] = None
