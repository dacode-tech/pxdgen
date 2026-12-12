/* Anonymous enum constants (qemu:U64, D24 amended): the REG32/FIELD
 * expansion shape.  A namespace-level anonymous enum that no
 * declaration names is emitted as typed constants; one that a variable
 * or field names (qemu:U108) too, the declaration taking the enum's
 * underlying integer type; see test_anon_enum. */
#ifndef REGS_H
#define REGS_H

#define REG32(reg, addr) \
    enum { A_ ## reg = (addr) }; \
    enum { R_ ## reg = (addr) / 4 };
#define FIELD(reg, field, shift, length) \
    enum { R_ ## reg ## _ ## field ## _SHIFT = (shift) }; \
    enum { R_ ## reg ## _ ## field ## _LENGTH = (length) }; \
    enum { R_ ## reg ## _ ## field ## _MASK = \
           (~0ULL >> (64 - (length))) << (shift) };

REG32(CTRL, 0x04)
    FIELD(CTRL, EN, 0, 1)
    FIELD(CTRL, BUSY, 31, 1)
REG32(WIDE, 0x18)
    FIELD(WIDE, HI, 32, 32)

enum { E_ONE, E_TWO, E_NEG = -1 };
enum { REF_A = 7 } ref_var;
struct Holder { enum { INNER = 5 } kind; };
enum Named { NAMED_A = 1, NAMED_B = 2 };
#ifdef __cplusplus
/* An underlying type with no Cython spelling (qemu:U108). */
enum : wchar_t { W_A = 1 } wide_var;
#endif

#endif
