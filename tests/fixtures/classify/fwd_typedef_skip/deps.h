/*
 * The forward typedef closure declares no record without a name or a file
 * of its own: the compiler's __va_list_tag behind __builtin_va_list (the
 * qom/object.h, qapi/error.h va_list shape) and an anonymous record behind
 * a pointer.  A typedef naming an anonymous record directly still names it.
 */
typedef void (*vlog_fn)(const char *fmt, __builtin_va_list ap);
typedef struct { int x; } *anon_p;
typedef struct { int y; } anon_t;
typedef anon_t *anon_tp;
