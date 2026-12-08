/* Skip 2 (C++): a main-header record reached as the child of a main-header
 * typedef that no root of the C namespace reaches.  U names N::T, whose
 * underlying typedef T0 is visited from U; T0's child is the record it
 * defines, which the main header declares itself. */
namespace N {
typedef struct S { int q; } T0;
typedef T0 T;
}
typedef N::T U;
void use(U *p);
