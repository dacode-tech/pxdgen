/* F1: the definition is nested in a main-header record, not a root. */
#include "other.h"
#include "dep.h"
void use(Inner *p);
struct Outer {
    struct Inner {
        struct Dep d;
    } i;
};
