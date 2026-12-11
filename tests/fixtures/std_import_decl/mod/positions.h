/* qemu:U103: ext.h's sig_atomic_t in the positions Cython resolves: a
 * typedef's underlying type, a struct field and a variable. */
#include "../ext.h"
typedef sig_atomic_t counter_t;
typedef struct Holder {
    sig_atomic_t x;
} Holder;
extern sig_atomic_t pos_flag;
counter_t pos_get(Holder *h);
