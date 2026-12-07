// get_underlying_type matrix, C++: lvalue/rvalue references mixed with
// pointers and arrays.
typedef int &t_lref;
typedef int &&t_rref;
typedef int *&t_plref;
typedef int **&&t_pprref;
typedef int (&t_lref_arr)[5];
typedef int (&&t_rref_arr)[2][3];
typedef int (*&t_lref_pa)[3];
typedef int *(&t_lref_ap)[4];
typedef int (&t_lref_inc)[];
typedef const int *const &t_cplref;
