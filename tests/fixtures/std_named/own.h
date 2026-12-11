/*
 * qemu:U102: top-level declarations of the main header that reuse
 * standard-library names.  They are this header's own declarations, so
 * the pxd declares them locally and imports nothing.
 */
struct tm;
typedef int sig_atomic_t;
typedef unsigned int uint32_t;

int own_use_tm(struct tm *t);
sig_atomic_t own_get_sig(void);
uint32_t own_get_u32(void);
