/* qemu:U169: declarations outside the main header; Namespace must not
 * pass them to _child_filter. */
typedef int other_t;
struct Other {
    int v;
};
int other_fn(other_t x);
