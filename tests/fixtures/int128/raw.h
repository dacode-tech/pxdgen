/* A host 128-bit integer spelled without a typedef cannot be named in
 * Cython and a narrower stand-in would truncate it: the declarations
 * are rejected (commented out), the typedef'd ones still map.  See
 * test_int128. */
#ifndef RAW_H
#define RAW_H

typedef __int128 Ok;
typedef __int128 *RawPtr;
typedef void (*raw_cb)(unsigned __int128 v);

typedef struct Raw {
    Ok ok;
    __int128 value;
    unsigned __int128 arr[2];
    __int128 (*knr)();
    _Atomic __int128 atomic;
} Raw;

unsigned __int128 raw_fn(__int128 a);
/* a function pointer without a prototype and an _Atomic: the same
 * keyword behind wrappers other than pointers, arrays and prototypes */
__int128 (*raw_knr)();
typedef __int128 (*raw_knr_t)();
_Atomic __int128 raw_atomic;
_Atomic(unsigned __int128) *raw_atomic_ptr;
Ok ok_fn(Ok a);

#endif
