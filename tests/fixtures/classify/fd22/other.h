/* Forward_Decl 2.2: a typedef of a typedef outside the parsed headers. */
struct A {
    int x;
};
typedef struct A A_t;
typedef A_t B_t;
