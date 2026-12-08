/* -f defines (D14): the probed canonical type decides the declaration;
 * see test_macros.  Types without a Cython builtin spelling, non-narrow
 * strings, non-constant and overflowing bodies and names already
 * declared are dropped and reported.  T_POISON poisons the probe's
 * declaration macro for every later probe line: the solo re-probe must
 * still accept the macros after it. */
#ifndef TYPES_H
#define TYPES_H
enum t_color { T_RED, T_GREEN = 5 };
struct t_rec { int a; };
extern int t_var;
int t_fn(void);
#define T_CHAR ((char)1)
#define T_SCHAR ((signed char)1)
#define T_UCHAR ((unsigned char)1)
#define T_SHORT ((short)1)
#define T_USHORT ((unsigned short)1)
#define T_BOOL ((_Bool)1)
#define T_ENUM_CONST T_GREEN
#define T_ENUM_CAST ((enum t_color)1)
#define T_STR_PTR ("abc" + 1)
#define T_STR_CAT "a" "b"
#define T_WIDE L"w"
#define T_U32 U"w"
#define T_NULL ((void *)0)
#define T_ADDR (&t_var)
#define T_INT128 ((__int128)1)
#define T_VAR t_var
#define T_FN t_fn
#define T_TYPE int
#define T_STRUCT struct t_rec
#define T_STATIC static
#define T_TYPEDEF typedef
#define T_DECL int t_x =
#define T_COMMA 1, 2
#define T_UNDECLARED (t_nowhere + 1)
#define T_STMT do { } while (0)
#define T_BRACKET (t_arr[0)
#define T_POISON _Pragma("GCC poison __pxdgen_probe_decl")
#define T_AFTER (1U << 3)
#define T_OVERFLOW (0x7fffffff + 1)
#define T_SHIFT_COUNT (1 << 32)
#define T_SHIFT_OVERFLOW (4 << 30)
#define T_SIGN_BIT (1 << 31)
#define T_RED T_RED
#define T_REDEF 1
#undef T_REDEF
#define T_REDEF 2ULL
#define T_GONE 1
#undef T_GONE
int types_dummy(void);
#endif
