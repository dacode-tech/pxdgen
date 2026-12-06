/* Each declaration is visible only when one --clang-arg took effect;
 * see test_clang_args.PassthroughEffect. */
#if __has_include(<pxd_sys_probe.h>)
#include <pxd_sys_probe.h>
#endif

#ifdef PXD_SYS
int ok_isystem(void);
#endif

#ifdef PXD_JOINED
int ok_isystem_joined(void);
#endif

#ifdef PXD_FORCED
int ok_include(void);
#endif

#if defined(__STDC_VERSION__) && __STDC_VERSION__ == 201112L
int ok_std_gnu11(void);
#endif

#ifdef __GNUC__
#ifdef __STRICT_ANSI__
int bad_strict_ansi(void);
#endif
#endif

#ifdef __OPTIMIZE__
int ok_optimize(void);
#endif

#if defined(__LP64__) || defined(_LP64)
int ok_lp64(void);
#endif

#if defined(__ILP32__) || (defined(__SIZEOF_POINTER__) && __SIZEOF_POINTER__ == 4)
int ok_ilp32(void);
#endif

#ifdef _REENTRANT
int ok_reentrant(void);
#endif

#ifdef PXD_UNDEF
int ok_not_undefined(void);
#endif

#ifdef PXD_A
int ok_define_a(void);
#endif

#if defined(PXD_B) && PXD_B == 2
int ok_define_b(void);
#endif
