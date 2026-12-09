// qemu:U66: find_namespaces prints each scanned namespace/class only
// under -v. No templates (B1).
namespace outer {
namespace inner {
int inner_fn(int x);
}
class Widget {
public:
    int size;
};
}

int top_fn(int x);
