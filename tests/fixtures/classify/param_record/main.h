#include "other.h"
/*
 * U87: main-header parameters naming a record that has no definition and
 * is declared only in other.h.  Ext is forwarded opaque once (Forward_Decl
 * 0.7); the second reference is a DROP.  lconv keeps its standard import.
 * Local, an incomplete main-header record, stays Forward_Decl 3.
 */
struct Local;
void take(struct Ext *e);
void take_again(const struct Ext *e, struct Local *l);
void take_std(struct lconv *c);
