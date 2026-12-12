/* qemu:U154: C11 anonymous struct and union members, whose members
 * belong to the containing record: the U7 s07 shape (FxS), members
 * nested through anonymous members (Deep), a named anonymous-typed
 * field inside one (Deep.p), an anonymous member of a union (U), and
 * a name that only Cython's keyword renaming makes collide (Clash:
 * `type` is declared `_type`).
 *
 * qemu:U155: the review's by-value shape (Two, a named anonymous-typed
 * field in each anonymous union: `cdef Two d; return d` failed gcc
 * with `unknown type name` once U154 hoisted the field into Two), an
 * array of an anonymous record inside an anonymous member (ArrAnon),
 * and a control: a named anonymous-typed field directly in a named
 * record (NamedAnon) keeps its `pxdgen_anon_` spelling. */
#ifndef ANON_MEMBER_MAIN_H
#define ANON_MEMBER_MAIN_H
typedef struct FxS {
    int kind;
    union {
        int ai;
        float af;
    };
    struct {
        int x;
        int y;
    };
} FxS;
typedef struct Deep {
    int a;
    union {
        struct {
            int lo;
            int hi;
        };
        long long both;
        struct {
            int px;
        } p;
    };
} Deep;
typedef union U {
    int w;
    struct {
        short h0;
        short h1;
    };
} U;
typedef struct Clash {
    int _type;
    union {
        int type;
        float ftype;
    };
} Clash;
typedef struct Two {
    union {
        struct {
            int a1;
        } s1;
        int b1;
    };
    union {
        struct {
            int a2;
        } s2;
        int b2;
    };
} Two;
typedef struct ArrAnon {
    int k;
    union {
        struct {
            int r;
        } ar2[3];
        int z;
    };
} ArrAnon;
typedef struct NamedAnon {
    int k;
    struct {
        int q;
    } f;
} NamedAnon;
int anon_member_get(FxS *s, Deep *d, U *u, Clash *c, Two *w,
                    ArrAnon *a, NamedAnon *n);
#endif
