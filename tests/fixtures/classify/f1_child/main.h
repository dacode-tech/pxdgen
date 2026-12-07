#include "other.h"
#include "dep.h"
void use(Obj *o);
struct Obj {
    struct Dep *dep;
};
