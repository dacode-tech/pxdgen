/* Skip 3: a libc-named record imported before its typedef is walked. */
struct lconv {
    int x;
};
typedef struct lconv lconv_t;
