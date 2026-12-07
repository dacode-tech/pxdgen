/* Only function-like macros (registerfields.h shape): nothing is
 * emitted and each macro is reported; see test_macros. */
#define REG32(reg, addr) enum { A_ ## reg = (addr) };
#define FIELD(reg, field, shift, length) \
    enum { R_ ## reg ## _ ## field ## _SHIFT = (shift) };
#define FIELD_EX32(storage, reg, field) ((storage) >> (reg))
