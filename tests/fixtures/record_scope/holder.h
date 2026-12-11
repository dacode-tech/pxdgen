/* A record tag first declared by an elaborated `struct X *` inside a
 * record body (qemu:U118, the CPUState::kvm_dirty_gfns shape).  C
 * declares the tag at file scope; it must not be dotted through the
 * containing record (`Holder.Undef`).  See test_record_scope. */
#ifndef HOLDER_H
#define HOLDER_H

typedef struct Holder {
    int fd;
    /* never defined: an opaque forward */
    struct Undef *undef;
    /* defined below, after the first declaration here */
    struct Later *later;
    /* first declared inside an anonymous union member */
    union {
        struct InUnion *in_union;
        long raw;
    } u;
} Holder;

struct Later {
    int value;
};

struct Undef *holder_undef(Holder *h);

#endif
