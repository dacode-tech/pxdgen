#include "other.h"
/*
 * U90: a main-header function result naming a record that has no
 * definition and is declared only in other.h.  Ret is forwarded opaque
 * (Forward_Decl 0.7), the shape a parameter records (U87); the second
 * reference is a DROP.  lconv keeps its standard import.
 */
struct Ret *get_ret(void);
const struct Ret *get_ret_again(int i);
struct lconv *get_std(void);
