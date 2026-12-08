/*
 * The forward typedef closure through typedef chains, function results,
 * function parameters and arrays.  Node closes a cycle through its member,
 * which the closure does not enter: the record is forwarded opaque.
 */
typedef struct IRQState *qemu_irq;
typedef qemu_irq irq_alias;
typedef struct Node Node;
struct Opaque;
typedef void (*NodeFn)(Node *n, struct Opaque *o);
struct Node {
    NodeFn fn;
    struct Member *m;
};
typedef NodeFn NodeFnAlias;
typedef struct Ret *(*Getter)(unsigned long n);
typedef Getter GetterArr[2];
