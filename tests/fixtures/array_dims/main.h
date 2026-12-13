/* qemu:U165: a multi-dimensional constant array keeps its dimensions
 * outermost first: a struct field, a global, a typedef, an anonymous
 * enum field (retyped through get_underlying_type) and an anonymous
 * struct field (its __typeof__ cname strips one level per [0]). */
#ifndef ARRAY_DIMS_MAIN_H
#define ARRAY_DIMS_MAIN_H
struct S {
    int g[2][3];
    enum { AD_A, AD_B } e[2][3];
    struct { int x; } a[2][3];
};
extern int m[2][3];
typedef int t3[2][3][4];
#endif
