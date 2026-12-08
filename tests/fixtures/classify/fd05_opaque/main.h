#include "other.h"
/*
 * Forward_Decl 0.5: the typedef repeated in the main header (the
 * monitor/monitor.h Monitor shape); Opaque is defined nowhere.  Local is
 * an incomplete main-header record and stays Forward_Decl 3.
 */
typedef struct Opaque Opaque;
typedef struct Local Local;
void use(Opaque *o, Local *l);
