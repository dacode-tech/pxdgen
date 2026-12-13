"""
Tests for C11 anonymous struct and union members (qemu:U154).

A struct or union defined in a C record body without a declarator,
`struct FxS { int kind; union { int ai; float af; }; };`, is an
anonymous member: C makes `ai` and `af` members of FxS.  The pxd
declared the anonymous type under its `pxdgen_anon_` name but gave the
parent none of its members, so `&s.ai` through an `FxS *` failed Cython
(`Cannot convert 'FxS *' to Python object`).  The U7 fixture
`s07_anon_member` is that shape.

The members are declared in the parent's body, in the anonymous
member's place, recursively through anonymous members nested in it.
The anonymous type is still declared.  A name that would be declared
twice (here only through Cython's keyword renaming, `type` -> `_type`,
since C rejects a duplicate member) leaves the whole anonymous member
commented out under an `unsupported` note.

qemu:U155: a member whose type is an anonymous record (`Deep.p`,
`Two.s1`) used to be copied into the parent as a `pxdgen_anon_` type,
which C does not have, and a by-value conversion of the parent failed
gcc.  U155 marked the hoisted copy unsupported.

qemu:U161 (D31, option A): the synthetic type of a named field of an
anonymous struct or union now carries a GNU `__typeof__` cname naming
the real C type, `ctypedef struct pxdgen_anon_X
"__typeof__(((Owner *)0)->field)":` (`ctypedef union` for a union:
Cython spells `cdef union X "c"` as `union c`).  Owner is the named
record the field is reached through; a field of an anonymous member
is promoted to it, so the hoisted copy (`Two.s1`, `Deep.p`, through
three levels in `Three.deep`) is declared again, the U155 marker
retired.  Pointers and arrays take the element: `pp[0]`, `ppp[0][0]`,
`ar2[0]`.  A field inside an anonymous field extends the path
(`out.inner`).  A declarator no `[0]` path spells (a pointer to an
array, `PtrArr.pa`) stays marked unsupported; no `pxdgen_anon_` name
reaches C.  The stub converts every record by value and compiles.

qemu:U156: a C++ anonymous union or struct member is not hoisted (the
contract is C11); it is now marked unsupported and its body commented
out instead of being silently dropped.  The C++ output is unchanged by
U161: no cname is given there.

Run from anywhere: python tests/test_anon_member.py (or
tests/run_tests.py, which also runs these).
"""
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest

from _harness import EXTRA_INCLUDE, FIXTURES_DIR
from test_clang_args import read_tree, run_cli

__all__ = ["AnonMember"]

CASE_DIR = os.path.join(FIXTURES_DIR, "anon_member")
MAIN = os.path.join(CASE_DIR, "main.h")

MAIN_PXD = """
cdef extern from "main.h":
    cdef union pxdgen_anon_FxS_0:
        int ai
        float af
    ctypedef struct pxdgen_anon_FxS_1:
        int x
        int y
    ctypedef struct FxS:
        int kind
        int ai
        float af
        int x
        int y
    # ctypedef FxS FxS
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_0:
        int lo
        int hi
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_1 "__typeof__(((Deep *)0)->p)":
        int px
    cdef union pxdgen_anon_Deep_0:
        int lo
        int hi
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    ctypedef struct Deep:
        int a
        int lo
        int hi
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    # ctypedef Deep Deep
    ctypedef struct pxdgen_anon_U_0:
        short h0
        short h1
    cdef union U:
        int w
        short h0
        short h1
    # ctypedef U U
    cdef union pxdgen_anon_Clash_0:
        int _type "type"
        float ftype
    ctypedef struct Clash:
        int _type
        # pxdgen: unsupported: anonymous union member pxdgen_anon_Clash_0 not hoisted: _type already declared
        #  int _type "type"
        #  float ftype
    # ctypedef Clash Clash
    ctypedef struct pxdgen_anon_pxdgen_anon_Two_0_0 "__typeof__(((Two *)0)->s1)":
        int a1
    cdef union pxdgen_anon_Two_0:
        pxdgen_anon_pxdgen_anon_Two_0_0 s1
        int b1
    ctypedef struct pxdgen_anon_pxdgen_anon_Two_1_0 "__typeof__(((Two *)0)->s2)":
        int a2
    cdef union pxdgen_anon_Two_1:
        pxdgen_anon_pxdgen_anon_Two_1_0 s2
        int b2
    ctypedef struct Two:
        pxdgen_anon_pxdgen_anon_Two_0_0 s1
        int b1
        pxdgen_anon_pxdgen_anon_Two_1_0 s2
        int b2
    # ctypedef Two Two
    ctypedef struct pxdgen_anon_pxdgen_anon_ArrAnon_0_0 "__typeof__(((ArrAnon *)0)->ar2[0])":
        int r
    cdef union pxdgen_anon_ArrAnon_0:
        pxdgen_anon_pxdgen_anon_ArrAnon_0_0 ar2[3]
        int z
    ctypedef struct ArrAnon:
        int k
        pxdgen_anon_pxdgen_anon_ArrAnon_0_0 ar2[3]
        int z
    # ctypedef ArrAnon ArrAnon
    ctypedef struct pxdgen_anon_NamedAnon_0 "__typeof__(((NamedAnon *)0)->f)":
        int q
    ctypedef struct NamedAnon:
        int k
        pxdgen_anon_NamedAnon_0 f
    # ctypedef NamedAnon NamedAnon
    ctypedef union pxdgen_anon_NamedAnonU_0 "__typeof__(((NamedAnonU *)0)->u)":
        int i
        float fl
    ctypedef struct NamedAnonU:
        pxdgen_anon_NamedAnonU_0 u
    # ctypedef NamedAnonU NamedAnonU
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_0 "__typeof__(((PtrAnon *)0)->pp[0])":
        int v
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_1 "__typeof__(((PtrAnon *)0)->ppp[0][0])":
        int c
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_2 "__typeof__(((PtrAnon *)0)->parr[0][0])":
        int e
    ctypedef union pxdgen_anon_pxdgen_anon_PtrAnon_0_3 "__typeof__(((PtrAnon *)0)->pu[0])":
        int ui
        float uf
    cdef union pxdgen_anon_PtrAnon_0:
        pxdgen_anon_pxdgen_anon_PtrAnon_0_0* pp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_1** ppp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_2* parr[2]
        pxdgen_anon_pxdgen_anon_PtrAnon_0_3* pu
    ctypedef struct PtrAnon:
        int k
        pxdgen_anon_pxdgen_anon_PtrAnon_0_0* pp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_1** ppp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_2* parr[2]
        pxdgen_anon_pxdgen_anon_PtrAnon_0_3* pu
    # ctypedef PtrAnon PtrAnon
    ctypedef struct pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 "__typeof__(((Three *)0)->deep)":
        int t
    cdef union pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0:
        pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        int u3
    ctypedef struct pxdgen_anon_pxdgen_anon_Three_0_0:
        pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        int u3
        int s3
    cdef union pxdgen_anon_Three_0:
        pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        int u3
        int s3
        int z3
    ctypedef struct Three:
        pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        int u3
        int s3
        int z3
    # ctypedef Three Three
    ctypedef struct pxdgen_anon_Only_0 "__typeof__(((Only *)0)->only)":
        int v
    ctypedef struct Only:
        pxdgen_anon_Only_0 only
    # ctypedef Only Only
    ctypedef struct pxdgen_anon_pxdgen_anon_Nest_0_0 "__typeof__(((Nest *)0)->out.inner)":
        int n
    ctypedef struct pxdgen_anon_Nest_0 "__typeof__(((Nest *)0)->out)":
        pxdgen_anon_pxdgen_anon_Nest_0_0 inner
    ctypedef struct Nest:
        pxdgen_anon_Nest_0 out
    # ctypedef Nest Nest
    ctypedef struct pxdgen_anon_BareAnon_0 "__typeof__(((struct BareAnon *)0)->f)":
        int b
    struct BareAnon:
        pxdgen_anon_BareAnon_0 f
    ctypedef struct pxdgen_anon_UOwn_0 "__typeof__(((union UOwn *)0)->s)":
        int a
    cdef union UOwn:
        pxdgen_anon_UOwn_0 s
        int x
    # ctypedef UOwn UOwn
    ctypedef struct pxdgen_anon_PtrArr_0:
        int m
    ctypedef struct PtrArr:
        # pxdgen: unsupported: field pa has an anonymous struct type C cannot name
        #  pxdgen_anon_PtrArr_0 pa[2]*
        pass
    # ctypedef PtrArr PtrArr
    int anon_member_get(FxS*, Deep*, U*, Clash*, Two*, ArrAnon*, NamedAnon*)
    int anon_member_more(NamedAnonU*, PtrAnon*, Three*, Only*, Nest*, BareAnon*, UOwn*, PtrArr*)


"""

# The same header parsed as C++: the anonymous members are not declared
# in the parent (out of the C11 contract), but since qemu:U156 each drop
# is marked unsupported and the anonymous body is kept commented out.
CXX_PXD = """
cdef extern from "main.h":
    cdef union pxdgen_anon_FxS_0:
        int ai
        float af
    ctypedef struct pxdgen_anon_FxS_1:
        int x
        int y
    ctypedef struct FxS:
        int kind
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_FxS_0 not hoisted
        #  int ai
        #  float af
        # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_FxS_1 not hoisted
        #  int x
        #  int y
    # ctypedef FxS FxS
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_0:
        int lo
        int hi
    ctypedef struct pxdgen_anon_pxdgen_anon_Deep_0_1:
        int px
    cdef union pxdgen_anon_Deep_0:
        # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_pxdgen_anon_Deep_0_0 not hoisted
        #  int lo
        #  int hi
        long long both
        pxdgen_anon_pxdgen_anon_Deep_0_1 p
    ctypedef struct Deep:
        int a
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_Deep_0 not hoisted
        #  # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_pxdgen_anon_Deep_0_0 not hoisted
        #  #  int lo
        #  #  int hi
        #  long long both
        #  pxdgen_anon_pxdgen_anon_Deep_0_1 p
    # ctypedef Deep Deep
    ctypedef struct pxdgen_anon_U_0:
        short h0
        short h1
    cdef union U:
        int w
        # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_U_0 not hoisted
        #  short h0
        #  short h1
    # ctypedef U U
    cdef union pxdgen_anon_Clash_0:
        int _type "type"
        float ftype
    ctypedef struct Clash:
        int _type
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_Clash_0 not hoisted
        #  int _type "type"
        #  float ftype
    # ctypedef Clash Clash
    ctypedef struct pxdgen_anon_pxdgen_anon_Two_0_0:
        int a1
    cdef union pxdgen_anon_Two_0:
        pxdgen_anon_pxdgen_anon_Two_0_0 s1
        int b1
    ctypedef struct pxdgen_anon_pxdgen_anon_Two_1_0:
        int a2
    cdef union pxdgen_anon_Two_1:
        pxdgen_anon_pxdgen_anon_Two_1_0 s2
        int b2
    ctypedef struct Two:
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_Two_0 not hoisted
        #  pxdgen_anon_pxdgen_anon_Two_0_0 s1
        #  int b1
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_Two_1 not hoisted
        #  pxdgen_anon_pxdgen_anon_Two_1_0 s2
        #  int b2
        pass
    # ctypedef Two Two
    ctypedef struct pxdgen_anon_pxdgen_anon_ArrAnon_0_0:
        int r
    cdef union pxdgen_anon_ArrAnon_0:
        pxdgen_anon_pxdgen_anon_ArrAnon_0_0 ar2[3]
        int z
    ctypedef struct ArrAnon:
        int k
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_ArrAnon_0 not hoisted
        #  pxdgen_anon_pxdgen_anon_ArrAnon_0_0 ar2[3]
        #  int z
    # ctypedef ArrAnon ArrAnon
    ctypedef struct pxdgen_anon_NamedAnon_0:
        int q
    ctypedef struct NamedAnon:
        int k
        pxdgen_anon_NamedAnon_0 f
    # ctypedef NamedAnon NamedAnon
    cdef union pxdgen_anon_NamedAnonU_0:
        int i
        float fl
    ctypedef struct NamedAnonU:
        pxdgen_anon_NamedAnonU_0 u
    # ctypedef NamedAnonU NamedAnonU
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_0:
        int v
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_1:
        int c
    ctypedef struct pxdgen_anon_pxdgen_anon_PtrAnon_0_2:
        int e
    cdef union pxdgen_anon_pxdgen_anon_PtrAnon_0_3:
        int ui
        float uf
    cdef union pxdgen_anon_PtrAnon_0:
        pxdgen_anon_pxdgen_anon_PtrAnon_0_0* pp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_1** ppp
        pxdgen_anon_pxdgen_anon_PtrAnon_0_2* parr[2]
        pxdgen_anon_pxdgen_anon_PtrAnon_0_3* pu
    ctypedef struct PtrAnon:
        int k
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_PtrAnon_0 not hoisted
        #  pxdgen_anon_pxdgen_anon_PtrAnon_0_0* pp
        #  pxdgen_anon_pxdgen_anon_PtrAnon_0_1** ppp
        #  pxdgen_anon_pxdgen_anon_PtrAnon_0_2* parr[2]
        #  pxdgen_anon_pxdgen_anon_PtrAnon_0_3* pu
    # ctypedef PtrAnon PtrAnon
    ctypedef struct pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0:
        int t
    cdef union pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0:
        pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        int u3
    ctypedef struct pxdgen_anon_pxdgen_anon_Three_0_0:
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0 not hoisted
        #  pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        #  int u3
        int s3
    cdef union pxdgen_anon_Three_0:
        # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_pxdgen_anon_Three_0_0 not hoisted
        #  # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0 not hoisted
        #  #  pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        #  #  int u3
        #  int s3
        int z3
    ctypedef struct Three:
        # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_Three_0 not hoisted
        #  # pxdgen: unsupported: C++ anonymous struct member pxdgen_anon_pxdgen_anon_Three_0_0 not hoisted
        #  #  # pxdgen: unsupported: C++ anonymous union member pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0 not hoisted
        #  #  #  pxdgen_anon_pxdgen_anon_pxdgen_anon_pxdgen_anon_Three_0_0_0_0 deep
        #  #  #  int u3
        #  #  int s3
        #  int z3
        pass
    # ctypedef Three Three
    ctypedef struct pxdgen_anon_Only_0:
        int v
    ctypedef struct Only:
        pxdgen_anon_Only_0 only
    # ctypedef Only Only
    ctypedef struct pxdgen_anon_pxdgen_anon_Nest_0_0:
        int n
    ctypedef struct pxdgen_anon_Nest_0:
        pxdgen_anon_pxdgen_anon_Nest_0_0 inner
    ctypedef struct Nest:
        pxdgen_anon_Nest_0 out
    # ctypedef Nest Nest
    ctypedef struct pxdgen_anon_BareAnon_0:
        int b
    ctypedef struct BareAnon:
        pxdgen_anon_BareAnon_0 f
    ctypedef struct pxdgen_anon_UOwn_0:
        int a
    cdef union UOwn:
        pxdgen_anon_UOwn_0 s
        int x
    # ctypedef UOwn UOwn
    ctypedef struct pxdgen_anon_PtrArr_0:
        int m
    ctypedef struct PtrArr:
        pxdgen_anon_PtrArr_0 pa[2]*
    # ctypedef PtrArr PtrArr
    int anon_member_get(FxS*, Deep*, U*, Clash*, Two*, ArrAnon*, NamedAnon*)
    int anon_member_more(NamedAnonU*, PtrAnon*, Three*, Only*, Nest*, BareAnon*, UOwn*, PtrArr*)


"""

# Address-of through a typed pointer forces a compile-time member
# lookup (plain attribute access on a struct value can fall back to a
# Python conversion), as the U7 s07 stub does.
STUB = """# cython: language_level=3
cimport main as m

cdef int probe(m.FxS *s, m.Deep *d, m.U *u, m.Clash *c,
               m.Two *w, m.ArrAnon *a, m.NamedAnon *n):
    cdef int *pk = &s.kind
    cdef int *pai = &s.ai
    cdef float *paf = &s.af
    cdef int *px = &s.x
    cdef int *py = &s.y
    cdef int *plo = &d.lo
    cdef int *phi = &d.hi
    cdef long long *pboth = &d.both
    cdef short *ph0 = &u.h0
    cdef short *ph1 = &u.h1
    cdef int *pt = &c._type
    cdef int *pb1 = &w.b1
    cdef int *pb2 = &w.b2
    cdef int *pz = &a.z
    cdef int *pn = &n.f.q
    pai[0] = pk[0] + px[0] + py[0] + plo[0] + phi[0] + pt[0]
    pai[0] += pb1[0] + pb2[0] + pz[0] + pn[0]
    paf[0] = <float>pboth[0] + ph0[0] + ph1[0]
    return m.anon_member_get(s, d, u, c, w, a, n)

# qemu:U155: the review found `cdef Two d; return d` failed gcc with
# `unknown type name` once the anonymous-typed fields were hoisted.
# A by-value return converts every field, so it spells the fake type if
# the hoisted copy still named it.
cdef m.Deep pass_deep(m.Deep d):
    return d

cdef m.Two pass_two(m.Two w):
    return w

cdef m.ArrAnon pass_arr(m.ArrAnon a):
    return a

# qemu:U161 (D31): the anonymous-typed fields are declared, under
# synthetic types whose cnames name the real C types; a by-value
# conversion of each record spells them in C.
cdef m.NamedAnon pass_named(m.NamedAnon n):
    return n

cdef m.NamedAnonU pass_named_u(m.NamedAnonU nu):
    return nu

cdef m.Three pass_three(m.Three t):
    return t

cdef m.Only pass_only(m.Only o):
    return o

cdef m.Nest pass_nest(m.Nest ne):
    return ne

cdef m.BareAnon pass_bare(m.BareAnon b):
    return b

cdef m.UOwn pass_uown(m.UOwn uo):
    return uo

cdef m.PtrAnon pass_ptr(m.PtrAnon p):
    return p

cdef m.PtrArr pass_ptr_arr(m.PtrArr pa):
    return pa

def convert():
    cdef m.Deep d
    cdef m.Two w
    cdef m.ArrAnon a
    cdef m.NamedAnon n
    cdef m.NamedAnonU nu
    cdef m.Three t
    cdef m.Only o
    cdef m.Nest ne
    cdef m.BareAnon b
    cdef m.UOwn uo
    return (pass_deep(d), pass_two(w), pass_arr(a), pass_named(n),
            pass_named_u(nu), pass_three(t), pass_only(o), pass_nest(ne),
            pass_bare(b), pass_uown(uo))

# A record with a pointer field has no Python conversion; the pointer
# shapes are spelled in C through by-value copies, locals of the
# synthetic types and the member accesses through them.
def pointers():
    cdef m.PtrAnon p
    cdef m.PtrAnon q
    cdef m.PtrArr pa
    cdef m.PtrArr pb
    cdef m.pxdgen_anon_pxdgen_anon_PtrAnon_0_0 v
    cdef m.pxdgen_anon_pxdgen_anon_PtrAnon_0_1 c
    cdef m.pxdgen_anon_pxdgen_anon_PtrAnon_0_1 *pc = &c
    cdef m.pxdgen_anon_pxdgen_anon_PtrAnon_0_2 e
    cdef m.pxdgen_anon_pxdgen_anon_PtrAnon_0_3 uv
    v.v = 1
    c.c = 2
    e.e = 3
    uv.uf = 4
    p.pp = &v
    q = pass_ptr(p)
    q.ppp = &pc
    q.parr[0] = &e
    q.parr[1] = &e
    q.pu = &uv
    pb = pass_ptr_arr(pa)
    return (q.pp.v + q.ppp[0][0].c + q.parr[1].e + <int>q.pu.uf,
            sizeof(m.PtrAnon), sizeof(v), sizeof(c), sizeof(e),
            sizeof(uv), sizeof(m.PtrArr), sizeof(pb))

def run():
    cdef m.FxS s
    cdef m.Deep d
    cdef m.U u
    cdef m.Clash c
    cdef m.Two w
    cdef m.ArrAnon a
    cdef m.NamedAnon n
    s.ai = 1
    d.lo = 2
    u.h1 = 3
    w.b1 = 4
    n.f.q = 5
    return (probe(&s, &d, &u, &c, &w, &a, &n), sizeof(m.FxS),
            sizeof(m.Deep), sizeof(m.U), sizeof(m.Two), sizeof(m.ArrAnon))
"""

INCLUDES = [a for d in EXTRA_INCLUDE for a in ("-I", d)]


class AnonMember(unittest.TestCase):
    def run_pxdgen(self, out, argv, language="c"):
        proc = run_cli(["-x", language, "-o", out, "-j", "1"] + INCLUDES + argv)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("Traceback", proc.stderr)
        return read_tree(out)

    def generate(self, argv, language="c"):
        out = tempfile.mkdtemp(prefix="pxdgen-anon-member-")
        try:
            return self.run_pxdgen(out, argv, language)
        finally:
            shutil.rmtree(out)

    def test_file_mode(self):
        # Before U154: FxS held only `kind`, Deep only `a`, U only `w`,
        # Clash only `_type`, and pxdgen_anon_Deep_0 lacked lo/hi.
        # qemu:U161 pins the __typeof__ cnames of the direct (NamedAnon.f,
        # NamedAnonU.u) and hoisted (Deep.p, Two.s1/s2, ArrAnon.ar2,
        # Three.deep) fields, and the marker left on PtrArr.pa.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN]),
                         {"main.pxd": MAIN_PXD})

    def test_directory_mode(self):
        files = self.generate(["-p", CASE_DIR, "-P", CASE_DIR, "-r", "-w",
                               os.path.join(CASE_DIR, "**"), MAIN])
        self.assertEqual(files, {"main.pxd": MAIN_PXD})

    def test_cplusplus_marked(self):
        # qemu:U156: the members are not declared in the parent, but the
        # drop is explicit and the anonymous body is kept commented out.
        self.assertEqual(self.generate(["-p", CASE_DIR, "-P", CASE_DIR, MAIN],
                                       language="c++"),
                         {"main.pxd": CXX_PXD})

    def test_stub_compiles(self):
        cc = next(filter(None, map(shutil.which, ("cc", "gcc"))), None)
        if not cc:
            self.skipTest("no cc or gcc on PATH")
        out = tempfile.mkdtemp(prefix="pxdgen-anon-member-cy-")
        try:
            self.run_pxdgen(out, ["-p", CASE_DIR, "-P", CASE_DIR, MAIN])
            pyx = os.path.join(out, "use_anon_member.pyx")
            with open(pyx, "w") as f:
                f.write(STUB)
            target = pyx[:-len(".pyx")] + ".c"
            cy = subprocess.run([sys.executable, "-m", "cython", "-3",
                                 "-I", out, "-o", target, pyx],
                                capture_output=True, text=True, timeout=300)
            self.assertEqual(cy.returncode, 0, cy.stdout + cy.stderr)
            c = subprocess.run([cc, "-fsyntax-only", "-I", CASE_DIR,
                                "-I", sysconfig.get_paths()["include"],
                                target],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        finally:
            shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()
