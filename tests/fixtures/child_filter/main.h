/* qemu:U169: the main header; only its top-level cursors, and the
 * record hoisted from Outer, reach _child_filter. */
#include "other.h"
struct Outer {
    struct Inner {
        int i;
    } inner;
    other_t o;
};
int main_fn(struct Outer *p);
