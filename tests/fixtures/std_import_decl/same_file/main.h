/* -r -w <dir>: counter_p is forwarded from ext.h, and the import of its
 * sig_atomic_t is resolved against counter_p, in the same file. */
#include "ext.h"
void same_file_set(counter_p p);
