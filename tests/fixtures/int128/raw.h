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
} Raw;

unsigned __int128 raw_fn(__int128 a);
Ok ok_fn(Ok a);

#endif
