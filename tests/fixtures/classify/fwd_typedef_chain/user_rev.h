#include "deps.h"
/* user.h's uses, the closure first: the typedef chains then find it done. */
void user_node(NodeFn f);
void user_node_alias(NodeFnAlias f);
void user_raise(qemu_irq irq);
void user_alias(irq_alias a);
