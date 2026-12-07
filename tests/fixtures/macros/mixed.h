/* -f defines: numeric literals, optionally signed and wrapped in balanced
 * parentheses, are emitted; every other macro (expressions included) is
 * dropped and reported as a warning; see test_macros. */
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
#define M_L 5L
#define M_UL 1UL
#define M_LU 2lu
#define M_LL 3LL
#define M_ULL 1ULL
#define M_LLU 4llu
#define M_HEX_UL 0xFFUL
#define M_HEX_L 0x10L
#define M_HEX_ULL 0xFFFFFFFFFFFFFFFFULL
#define M_HEX_LL 0x7fLL
#define M_OCT 010
#define M_NEG_HEX -0x1
#define M_NEG_HEX_ULL -0x1ULL
#define M_NEG_U -3u
#define M_EXP 1e3
#define M_EXP_NEG 1E-3
#define M_DOT_LEAD .5
#define M_DOT_TRAIL 1.
#define M_FLOAT_L 1.5L
#define M_EXP_F 2.5e+2f
#define M_BAD_SUFFIX_MIX 7lL
#define M_BAD_FLOAT 123f
#define M_PAREN_NEG (-5)
#define M_PAREN2 ((5))
#define M_PAREN_HEX_NEG (((-0x1F)))
#define M_PAREN_HEX ((0x1FULL))
#define M_PAREN_FLOAT (-1.5e3f)
#define M_PLUS +5
#define M_PLUS_HEX (+0x10)
#define M_PAREN_EMPTY ( ( ) )
#define M_PAREN_UNBAL ((5)
#define M_PAREN_SPLIT (1) + (2)
#define M_NOT (~0ULL)
#define M_OR (1 | 2)
#define M_SIGN2 -(5)
#define M_DSIGN (+-5)
#define M_PAREN_IDENT (M_INT)
#define M_PAREN_COMMENT ( /* c */ 5 )
#define M_PAREN_COMMENT_AFTER (5 /* c */)
#define M_COMMENT_ONLY /* c */
#define M_PAREN_NONE ()
#define M_DNEG --5
#define M_PLUS_PAREN +(5)
#define M_PAREN_STR ("(")
#define M_TWO_LITERALS 1 2
#define M_PAREN_TWO (1 2)
#define M_SPACED_NEG - 5
#define M_SPACED_PLUS + 0x10
int mixed_dummy(void);
#endif
