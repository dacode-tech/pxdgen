#include "other.h"
/*
 * U90: a main-header struct field naming a record that has no definition
 * and is declared only in other.h.  Fld is forwarded opaque
 * (Forward_Decl 0.7), the shape a parameter records (U87); the second
 * reference is a DROP.  lconv keeps its standard import.
 */
struct Holder {
    struct Fld *f;
    struct Fld *g[2];
    struct lconv *c;
};
