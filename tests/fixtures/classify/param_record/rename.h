#include "other.h"
/*
 * The U84 shape, unchanged by U87: a main-header renaming typedef of an
 * undefined external record is not a parameter, so Ext is not forwarded.
 */
typedef struct Ext Renamed;
void use_renamed(Renamed *r);
