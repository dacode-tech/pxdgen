/* -r -w <dir>: the U54 closure walks counter_t, whose sig_atomic_t is a
 * standard import declared in the same file as its importer. */
#include "ext.h"
void bump(counter_t c);
