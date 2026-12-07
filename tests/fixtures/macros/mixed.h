/* -f defines: numeric literals are emitted, every other macro is dropped
 * and reported; see test_macros. */
#ifndef MIXED_H
#define MIXED_H
#define M_INT 42
#define M_NEG -7
#define M_UNSIGNED 10u
#define M_HEX 0x1F
#define M_FLOAT 1.5
#define M_FLOAT_F 2.25f
#define M_STR "pxdgen"
#define M_CHAR 'x'
#define M_FN(x) ((x) + 1)
#define M_FN0() 3
#define M_EXPR (M_INT << 2)
#define M_PAREN (5)
#define M_IDENT M_INT
int mixed_dummy(void);
#endif
