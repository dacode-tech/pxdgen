/*
 * A record tag defined inside a record body belongs to the enclosing
 * scope in C (qemu:U138, qemu:U148).
 */

/* The file-scope forward typedef of target/arm/cpu.h ARMISARegisters. */
typedef struct Isar Isar;

typedef struct Outer {
    int a;
    struct Inner {
        int x;
    } inner;
    struct Isar {
        unsigned int mvfr0;
        unsigned long long idregs[4];
    } isar;
    struct Deep {
        struct Deeper {
            int d;
        } deeper;
        int e;
    } deep;
    union NU {
        int i;
        float f;
    } nu;
    enum Mode {
        MODE_A,
        MODE_B = 4
    } mode;
    struct {
        struct InAnon {
            int q;
        } ia;
    } anon;
    struct Inner *ip;
} Outer;

/* A typedef of a nested tag after its definition. */
typedef struct Inner Inner;

/* The definition alone, without a declarator: Lone is a file-scope tag. */
typedef struct Bare {
    struct Lone {
        int l;
    };
    int b;
} Bare;

int nested_get(Outer *o, Inner *in, Isar *isar, struct Lone *lone,
               Bare *bare);
