// find_namespaces fixture: spaces declared outside the main header.
namespace other {
class OC {
    int x;
};
namespace deep {
class DC {};
}
}

namespace shared {
class FromOther {};
}
