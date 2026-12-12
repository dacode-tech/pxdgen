/* qemu:U154: C11 anonymous struct and union members, whose members
 * belong to the containing record: the U7 s07 shape (FxS), members
 * nested through anonymous members (Deep), a named anonymous-typed
 * field inside one (Deep.p), an anonymous member of a union (U), and
 * a name that only Cython's keyword renaming makes collide (Clash:
 * `type` is declared `_type`). */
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
int anon_member_get(FxS *s, Deep *d, U *u, Clash *c);
#endif
