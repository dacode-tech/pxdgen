/* -f defines (D14) in C++: the probe is `static constexpr`, so a
 * dynamic initializer is not a constant, and a scoped enumeration does
 * not convert to an integer; see test_macros. */
#ifndef CXX_HPP
#define CXX_HPP
int cxx_dyn();
constexpr int cxx_const() { return 3; }
enum class CxxScoped : unsigned { ONE = 1 };
enum CxxPlain { CXX_TWO = 2 };
#define CXX_DYN cxx_dyn()
#define CXX_CONSTEXPR cxx_const()
#define CXX_SCOPED (CxxScoped::ONE)
#define CXX_PLAIN CXX_TWO
#define CXX_STR "abc"
#define CXX_STR_PTR ("abc" + 1)
#define CXX_BIT (1U << 5)
#define CXX_CAST static_cast<unsigned long>(1)
#define CXX_OVERFLOW (0x7fffffff + 1)
#endif
