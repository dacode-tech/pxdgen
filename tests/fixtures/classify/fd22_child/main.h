/* qemu:U60: the underlying typedef of Bar is a namespace child. */
typedef struct Foo { int x; } Foo;
#include "other.h"
void use(Bar *b);
