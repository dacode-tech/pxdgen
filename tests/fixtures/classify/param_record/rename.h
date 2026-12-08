#include "other.h"
/*
 * The U84 shape: a main-header renaming typedef of an undefined external
 * record is not a parameter (the U87 declarator rule takes no decision),
 * but the opaque typedef rule forwards Ext (Forward_Decl 0.5).
 */
typedef struct Ext Renamed;
void use_renamed(Renamed *r);
