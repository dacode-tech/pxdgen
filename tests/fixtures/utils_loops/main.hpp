// find_namespaces fixture: nested, reopened and cross-header spaces.
#include "other.hpp"

namespace a {
namespace b {
class C {
public:
    int f();
    class CInner {};
};
}
class D {};
namespace b {
class E {};
}
template <typename T> class TC {};
}

namespace shared {
class FromMain {};
}

class Top {
    class Inner {
        class Innermost {};
    };
};

// A struct is never a C++ class to is_cppclass(), so it is not walked.
struct PlainStruct {
    int z;
    class Hidden {};
};
