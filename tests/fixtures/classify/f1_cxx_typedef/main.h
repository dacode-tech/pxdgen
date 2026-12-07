/* F1 (C++): a main-header typedef inside a namespace, named from another
 * header; the C namespace's roots do not reach it. */
#include "dep.h"
namespace N {
typedef Dep *T;
}
#include "other.h"
void use(U u);
