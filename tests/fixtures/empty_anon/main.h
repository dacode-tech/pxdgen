/* qemu:U146: an empty anonymous record as a named field, the
 * `struct {} end_reset_fields;` marker of target/arm/cpu.h, in a struct
 * and in a union. */
#ifndef EMPTY_ANON_MAIN_H
#define EMPTY_ANON_MAIN_H
typedef struct S {
    int a;
    struct {} end;
    int b;
} S;
typedef union U {
    int x;
    union {} none;
} U;
int empty_anon_get(S *s, U *u);
#endif
