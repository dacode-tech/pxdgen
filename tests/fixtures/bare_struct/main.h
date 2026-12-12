/* qemu:U92: a C struct tag with no same-name typedef has no C name `X`,
 * only `struct X` (the ClockPortInitElem shape of
 * include/hw/core/qdev-clock.h), beside the shapes that keep one. */
#ifndef BARE_STRUCT_MAIN_H
#define BARE_STRUCT_MAIN_H
struct BFld;
struct BHolder {
    struct BFld *f;
    int n;
};
struct BUser {
    struct BHolder h;
    struct BHolder *hp;
};
typedef struct BHolder BHolderArray[];
typedef struct BTyped BTyped;
struct BTyped {
    struct BHolder *h;
};
typedef struct BLate {
    int y;
} BLate;
struct BAfter {
    int z;
};
typedef struct BAfter BAfter;
typedef struct {
    int w;
} BAnon;
typedef struct BTag {
    int v;
} BOther;
int bare_get(struct BHolder *h, struct BUser *u, BTyped *t, BLate *l,
             BAfter *a, BAnon *n, BOther *o);
#endif
