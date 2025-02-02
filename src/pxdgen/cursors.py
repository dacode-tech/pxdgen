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
from typing import Optional, Generator, Set, Any, Tuple, List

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
    # import traceback
    # traceback.print_stack()
    if namespace:
        forward_decls = dict.fromkeys(namespace.forward_decls)

    for child in children:
        # if "sigset_t" in child.name:
        # print(f"Assoc: {child.name} {child.cursor.location}")
        if child.forward:
            if not namespace:
                forward_decls[child] = None
        elif child.anonymous:
            anonymous_decls[child] = None
        elif child.cursor.kind in ANON_KINDS:
            declared_types.add(child.name)
        for assoc in CCursor._base_assoc_types(child.cursor):
            if assoc.forward:
                if not namespace:
                    forward_decls[assoc] = None
            elif assoc.anonymous:
                anonymous_decls[assoc] = None
            elif assoc.cursor.kind in ANON_KINDS:
                declared_types.add(assoc.name)

    forward_decls = list(forward_decls.keys())
    anonymous_decls = list(anonymous_decls.keys())
    prefix = '' if restrict else TAB

    if not restrict:
        yield header

    for i, cursor in enumerate(anonymous_decls):
        for line in cursor.lines(name=f"pxdgen_anon_{name}_{i}", typedef=True):
            yield prefix + line
    for decl in forward_decls:
        # if decl.name in declared_types:
        #     continue
        # print(f"F: {decl.name} {decl.cursor.location}")
        count = 0
        for line in decl.lines(typedef=True):
            if count > 0:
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

        if not self.is_definition:
            yield f"{Union.cython_header(kwargs.get("typedef", False), name)}: pass"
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

        yield f"ctypedef {result} {self.name}"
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
            "cdef " if typedef and not self.is_cppclass else '',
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

        dependee = dict.fromkeys([])
        for cursor in self.cursors:
            for children in cursor:
                if not self._child_filter(children):
                    continue
                if os.path.abspath(children.location.file.name) == self.main_header:
                    self.children[children] = None
                    dependee[children] = None

        # for d, _ in dependee.items():
        #     dependencies.update(dict.fromkeys(self._get_all_assoc(d, False)))
#            dependencies.update(d.associated_types)

        # print("====================")
        # for d in dependencies:
        #     print(f"{d.spelling} {d.kind} {d.location}")
        print("====================")
        for d in self.children.keys():
            print(f"{d.spelling} {d.kind} {d.location}")
        print("====================")
        for child in self.children.keys():
            self._fill_declarations(child)
        print("====================")

        if False:
            # print("====================")
            # for d, _ in dependee.items():
            #     print(f"{d.spelling} {d.kind} {d.location}")
            # print("====================")
            for children, _ in dependee.items():
                dependencies = self._get_all_assoc(children, False)
                for d in dependencies:
                    if d in dependee:
                        continue
                    if not self._child_filter(d):
                        continue
                    t = specialize(d)
                    if d.location.file and os.path.abspath(d.location.file.name) in self.valid_headers or STD_IMPORTS.get(t.address):
                        print(f"I: {d.spelling} {d.kind} {type(specialize(d))}")
                        # self.project_imports[t] = children
                    else:
                        print(f"F: {d.spelling} {type(specialize(d))} {os.path.abspath(d.location.file.name) if d.location.file else ''}")
                        # self.forward_declarations[t] = None
            print("====================")


        processed = set()
        # First pass - collect all declarations
        for child in self.children:
            continue
            # print(f">> {child.spelling} {child.location}")
            if child.location.file.name == self.main_header:
                if child.is_definition():
                    self.declared_types[specialize(child)] = None
                    if child.kind == clang.cindex.CursorKind.TYPEDEF_DECL:
                        underlying_type = utils.get_underlying_type(child.underlying_typedef_type)[0]
                        underlying_decl = underlying_type.get_declaration()
                        ut_file = underlying_decl.location.file or ""
                        # if child.spelling == "Error":
                        #     print("ADD-0", underlying_type.kind, underlying_type.spelling, underlying_decl.kind, underlying_decl.spelling, underlying_decl.is_definition(), utils.is_forward_decl(underlying_decl), underlying_decl.location)
                        if ut_file: # .is_definition():
                            ut_file = os.path.abspath(ut_file.name)
                            if ut_file != self.main_header and ut_file in self.valid_headers:
                                self.project_imports[specialize(underlying_decl)] = child
                            self.declared_types[underlying_decl] = None
                            continue
                elif utils.is_forward_decl(child):
                    self.forward_declarations[specialize(child)] = None

                # if child.spelling in ("pthread_mutex_t", "Error"):
                #     print("ADD-1", child.spelling, child.kind, child.location)

            # Collect associated types for import/forward analysis
            for t in []: # self._get_all_assoc(child):
                if t in processed:
                    continue
                processed.add(t)

                # print(f"   >> {t.name} {t.cursor.kind} {t.location}")
                # if t.name in ("pthread_mutex_t", "Error"):
                #     print("SKIP", t.name, t.cursor.kind, child.is_definition(), t.is_definition, t.forward, t.cursor.location)
                # if (
                #     child.kind == clang.cindex.CursorKind.TYPEDEF_DECL and
                #     # child.spelling == t.name and
                #     child in self.declared_types
                # ):
                #     self.declared_types[t] = None
                #     break

                if t in self.declared_types:
                    continue

                t_file = t.file or ""
                addr = t.address

                candidate_type = (
                    addr not in IGNORED_IMPORTS and
                    addr not in REPLACED_IMPORTS 
                )

                # if t.name in ("pthread_mutex_t", "Error"):
                #     print("ADD-2", t.name, t.cursor.kind, child.spelling, child.kind, t.location,
                #           child.kind == clang.cindex.CursorKind.TYPEDEF_DECL,
                #         #   child.spelling == t.name,
                #           child in self.declared_types)

                # Always check main header first
                if t_file == self.main_header:
                    if t.is_definition:
                        self.declared_types[t] = None
                    elif t.forward:
                        # Prioritize main header forward declarations over project imports
                        self.forward_declarations[t] = None
                    continue

                if t.is_definition:
                    if t_file in self.valid_headers:
                        # if t.name in ("pthread_mutex_t", "Error"):
                        #     print("IMP-1", t.name, t.cursor.kind, t.location)
                        self.project_imports[t] = child
                        # self.forward_declarations[t] = None
                    elif STD_IMPORTS.get(addr) is not None:
                        self.project_imports[t] = child
                    elif candidate_type:
                        self.forward_declarations[t] = None
                elif candidate_type and t_file not in self.valid_headers:
                    self.forward_declarations[t] = None

        del processed
        # print("FORWARD", self.forward_declarations)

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

    def import_strings(self, include_all: bool) -> Set[str]:
        """
        Import strings required for this namespace.

        @param include_all: Whether all imports from unsubmitted headers
        should be inculded.
        @return: A set of import strings.
        """
        result = set()

        for t, child in self.project_imports.items():
            if t.file not in self.valid_headers:
                # Handle if import should be done via libc/libcpp
                stdpath = STD_IMPORTS.get(t.address)

                if stdpath is not None:
                    result.add(f"from {stdpath} cimport {t.name} as {t.address.replace('::', '_')}")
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
                result.add(res)

        return result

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
#            file_name = os.path.abspath(child.location.file.name)
            return True
            if "gpointer" == child.spelling:
                print(f"QEnumLookup: {child.spelling} {child.kind} {child.location}",
                self.recursive and not self.use_whitelist,
                self.recursive and self.use_whitelist and file_name in self.valid_headers,
                file_name == self.main_header
                )
            return (
                self.recursive and not self.use_whitelist or
                self.recursive and self.use_whitelist and file_name in self.valid_headers or
                file_name == self.main_header
            )
        except AttributeError:
            print(f"SKIP attr error {child.spelling} {child.kind} {child.location.file}")
            return False

    def _fill_declarations(self, cursor: clang.cindex.Cursor):
        stack = [(0, cursor)]

        print("##################")
        while len(stack):
            depth, current = stack.pop()

            for child in current.get_children():
                if child.kind not in (clang.cindex.CursorKind.COMPOUND_STMT, clang.cindex.CursorKind.PAREN_EXPR):
                    stack.append((depth+1, child))

                # if cursor.spelling == "qemu_mutex_init":
                print(f"+ {" "*depth}{current.spelling}: {child.spelling} {child.kind} {child.location}")

                if (child.kind in TYPE_REFS or
                        (current.kind == clang.cindex.CursorKind.TYPEDEF_DECL and
                         child.kind in STRUCTURED_DATA_KINDS and
                         child.spelling)):
                    decl = child.get_definition()

                    if decl is None:
                        # stack.append((depth+1, child))
                        # self.forward_declarations[specialize(child)] = None
                        continue

                    spec = specialize(decl)
                    print(f"  {" "*depth}# {spec.name} {spec.cursor.kind} {spec.location}")

                    # Check to avoid parsing the same type multiple times.
                    # Greatly reduces the time required
                    if spec in self.project_imports or spec in self.forward_declarations:
                        continue

                    utt = decl.underlying_typedef_type
                    utt = utils.get_underlying_type(utt)[0]

                    # if spec.name == "gboolean":
                    #     print(f"GS: {utt.kind}")
                    #     s = [f"{k.spelling} {k.kind}" for k in decl.get_children()]
                    #     print(f"  {" "*depth}! {spec} {utt.kind}: {" ".join(s)}")

                    # if utt.kind in ANON_KINDS or utt.kind in (clang.cindex.TypeKind.FUNCTIONPROTO, clang.cindex.TypeKind.ELABORATED):
                    #     stack.append((depth+1, decl))

                        # A function prototype can be typedefed but is not an lvalue reference
                        # if utt.kind == clang.cindex.TypeKind.FUNCTIONPROTO:
                        #     pass
#                        stack.append((depth+1, decl))

                    if child in self.children or spec in self.children:
                        continue

                    if not self._child_filter(decl):
                        continue

                    if decl.location.file and os.path.abspath(decl.location.file.name) in self.valid_headers or STD_IMPORTS.get(spec.address):
                        print(f"I: {decl.spelling} {hash(spec)} {os.path.abspath(decl.location.file.name)}")
                        self.project_imports[spec] = current
                    else:
                        if utt.kind in ANON_KINDS or utt.kind in (clang.cindex.TypeKind.FUNCTIONPROTO, clang.cindex.TypeKind.ELABORATED):
                            stack.append((depth+1, decl))
                        print(f"F: {decl.spelling} {os.path.abspath(decl.location.file.name if decl.location.file else "/")}")
                        self.forward_declarations[spec] = None

    def _get_all_assoc(self, cursor: clang.cindex.Cursor, do_specialize: bool = True) -> List[CCursor]:
        result = dict.fromkeys([])
        stack = [(0, cursor)]

        print("##################")
        while len(stack):
            depth, current = stack.pop()

            for child in current.get_children():
                if child.kind not in (clang.cindex.CursorKind.COMPOUND_STMT, clang.cindex.CursorKind.PAREN_EXPR):
                    stack.append((depth+1, child))

                # if cursor.spelling == "qemu_mutex_init":
                print(f"+ {" "*depth}{current.spelling} ({hash(current)}): {child.spelling} {child.kind} {child.location}")

                if (child.kind in TYPE_REFS or
                        (current.kind == clang.cindex.CursorKind.TYPEDEF_DECL and
                         child.kind in STRUCTURED_DATA_KINDS and
                         child.spelling)):
                    decl = child.get_definition()

                    if decl is None:
                        print(f"  {" "*depth} --- no decl")
                        continue

                    spec = specialize(decl)
                    print(f"  {" "*depth}# {spec.name} {spec.cursor.kind} {spec.location}")

                    # Check to avoid parsing the same type multiple times.
                    # Greatly reduces the time required
                    if spec not in result:
                        utt = decl.underlying_typedef_type
                        utt = utils.get_underlying_type(utt)[0]

                        # if spec.name == "gboolean":
                        #     print(f"GS: {utt.kind}")
                        #     s = [f"{k.spelling} {k.kind}" for k in decl.get_children()]
                        #     print(f"  {" "*depth}! {spec} {utt.kind}: {" ".join(s)}")
                        if utt.kind in ANON_KINDS or utt.kind in (clang.cindex.TypeKind.FUNCTIONPROTO, clang.cindex.TypeKind.ELABORATED):
                            stack.append((depth+1, decl))
                            # A function prototype can be typedefed but is not an lvalue reference
                            if utt.kind == clang.cindex.TypeKind.FUNCTIONPROTO:
                                pass
#                        stack.append((depth+1, decl))
                        if do_specialize:
                            result[spec] = None
                        else:
                            result[decl] = None

        return result.keys()
