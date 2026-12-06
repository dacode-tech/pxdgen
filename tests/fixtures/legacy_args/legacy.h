/* Pins the -I/-D/-i/-x/-P mapping; see test_clang_args.LegacyArgs. */
#include "legacy_inc.h"

#ifdef LEGACY_A
int legacy_a(legacy_int_t x);
#endif

#if defined(LEGACY_B) && LEGACY_B == 3
int legacy_b(void);
#endif

#ifdef LEGACY_FORCED
int legacy_forced(void);
#endif

#ifdef __cplusplus
int legacy_cplusplus(void);
#endif

struct legacy_s {
    legacy_int_t v;
};
