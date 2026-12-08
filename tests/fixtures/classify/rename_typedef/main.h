#include "other.h"
/*
 * U84: main-header typedefs naming, under another name, a record that has
 * no definition and is declared only in other.h.  Foo (a renaming), PT (a
 * pointer) and FR (a function pointer's result) are forwarded opaque
 * (Forward_Decl 0.5); FP, the function pointer's parameter, keeps the U87
 * declarator rule (Forward_Decl 0.7).  lconv keeps its standard import and
 * Local, an incomplete main-header record, stays Forward_Decl 3.
 */
struct Local;
typedef struct Foo Bar;
typedef struct PT *PTp;
typedef struct FR *(*FnRet)(struct FP *p);
typedef struct lconv LC;
typedef struct Local LocalAlias;
void use(Bar *b, PTp p, FnRet f, LC *c, LocalAlias *l);
