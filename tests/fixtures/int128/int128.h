/* Host 128-bit integers reached through typedefs (qemu:U119, the
 * include/qemu/int128.h `typedef __int128_t Int128;` shape used by
 * include/system/memory.h).  The compiler's builtin __int128_t and
 * __uint128_t are typedefs of __int128 and unsigned __int128, which
 * Cython cannot name; they map to a Cython integer of the same
 * signedness while the C side keeps naming the typedef.  See
 * test_int128. */
#ifndef INT128_H
#define INT128_H

typedef __int128_t Int128;
typedef __uint128_t UInt128;
/* a header's own typedef of the keyword */
typedef unsigned __int128 Wide;

typedef struct Span {
    Int128 start;
    UInt128 mask;
    Wide bits;
} Span;

Int128 span_len(Span s, Int128 extra);
typedef int (*span_cb)(Int128 start, Int128 len, void *opaque);

#endif
