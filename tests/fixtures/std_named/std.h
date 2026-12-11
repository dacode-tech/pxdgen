/*
 * qemu:U102 control: the same names taken from the standard headers keep
 * their libc cimports.
 */
#include <signal.h>
#include <stdint.h>
#include <time.h>

int std_use_tm(struct tm *t);
sig_atomic_t std_get_sig(void);
uint32_t std_get_u32(void);
