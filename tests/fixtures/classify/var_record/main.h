#include "other.h"
/*
 * U90: a main-header variable naming a record that has no definition and
 * is declared only in other.h.  VUndef is forwarded opaque
 * (Forward_Decl 0.7), the shape a parameter records (U87); the second
 * reference is a DROP.  lconv keeps its standard import.
 */
extern struct VUndef *gvar;
extern struct VUndef *gvar_again[2];
extern struct lconv *gstd;
