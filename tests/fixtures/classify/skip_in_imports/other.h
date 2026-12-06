/* Skip in_imports: a record forwarded through its typedef, then named. */
struct Obj {
    int x;
};
typedef struct Obj Obj;
