/* qemu:U103 control: a direct extern parameter, which Cython accepts even
 * for an unknown type name. */
#include "../ext.h"
void direct_set(sig_atomic_t v);
