/* qemu:U160: a union or enum with no tag, named by a typedef, has no
 * `union U`/`enum E` spelling in C, only the typedef name: it must be
 * declared `ctypedef union U:`/`ctypedef enum E:`, which Cython spells
 * `U`/`E`.  Tagged unions and enums, with or without a same-name
 * typedef (TaggedU, TaggedE, TU, TE), keep the `cdef` form, which
 * Cython spells `union X`/`enum X`.  An anonymous struct behind a
 * typedef (ST) already takes the ctypedef form.
 *
 * qemu:U167: the D31 cname of an anonymous record field of such a
 * union (UT.s) is reached through `UT`, not `union UT`. */
#ifndef ANON_TYPEDEF_MAIN_H
#define ANON_TYPEDEF_MAIN_H
typedef union { int i; float f; } U;
typedef enum { A = 1, B = 2 } E;
typedef union { struct { int a; } s; int x; } UT;
typedef struct { struct { int a; } s; } ST;
union TaggedU { int t; };
enum TaggedE { TA = 3 };
typedef union TU { int q; } TU;
typedef enum TE { TQ = 4 } TE;
struct Holder {
    U u;
    E e;
    UT ut;
    ST st;
    union TaggedU tu;
    enum TaggedE te;
    TU tu2;
    TE te2;
};
extern U anon_u;
extern E anon_e;
U anon_get_u(U u, E e);
E anon_get_e(E e, UT *ut, ST *st, union TaggedU *tu, enum TaggedE te,
             TU *tu2, TE te2);
#endif
