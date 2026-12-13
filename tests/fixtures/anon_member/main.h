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
 * and a named anonymous-typed field directly in a named record
 * (NamedAnon).
 *
 * qemu:U161 (D31): each of those fields is now declared with its
 * synthetic type, whose cname names the real C type through
 * `__typeof__(((Owner *)0)->path)`.  The U162 shapes: an anonymous
 * union field (NamedAnonU), pointer, pointer-to-pointer,
 * array-of-pointer and anonymous-union pointer fields in an anonymous
 * member (PtrAnon), a field promoted through three levels of
 * anonymous members (Three), a parent whose only member is the
 * anonymous-typed field (Only), an anonymous field inside an anonymous
 * field (Nest), a bare struct tag and a union owner (BareAnon, UOwn),
 * and a pointer to an array of an anonymous record, which no element
 * path spells and stays marked (PtrArr: its only member, so the body
 * is `pass`). */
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
typedef struct NamedAnonU {
    union {
        int i;
        float fl;
    } u;
} NamedAnonU;
typedef struct PtrAnon {
    int k;
    union {
        struct {
            int v;
        } *pp;
        struct {
            int c;
        } **ppp;
        struct {
            int e;
        } *parr[2];
        union {
            int ui;
            float uf;
        } *pu;
    };
} PtrAnon;
typedef struct Three {
    union {
        struct {
            union {
                struct {
                    int t;
                } deep;
                int u3;
            };
            int s3;
        };
        int z3;
    };
} Three;
typedef struct Only {
    struct {
        int v;
    } only;
} Only;
typedef struct Nest {
    struct {
        struct {
            int n;
        } inner;
    } out;
} Nest;
struct BareAnon {
    struct {
        int b;
    } f;
};
typedef union UOwn {
    struct {
        int a;
    } s;
    int x;
} UOwn;
typedef struct PtrArr {
    struct {
        int m;
    } (*pa)[2];
} PtrArr;
int anon_member_get(FxS *s, Deep *d, U *u, Clash *c, Two *w,
                    ArrAnon *a, NamedAnon *n);
int anon_member_more(NamedAnonU *nu, PtrAnon *p, Three *t, Only *o,
                     Nest *ne, struct BareAnon *b, UOwn *uo, PtrArr *pa);
#endif
