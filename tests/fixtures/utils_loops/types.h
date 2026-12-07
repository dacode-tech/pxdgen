/* get_underlying_type matrix, C: pointers and arrays, including VLAs. */
typedef int t_int;
typedef int *t_p1;
typedef int **t_p2;
typedef int ***t_p3;
typedef const int *const *t_cpc;
typedef int t_inc[];
typedef int t_c1[4];
typedef int t_c23[2][3];
typedef int t_c234[2][3][4];
typedef int *t_ap[4];
typedef int *t_ap23[2][3];
typedef int (*t_pa)[3];
typedef int (**t_ppa)[3];
typedef int *(*t_pinc)[];
typedef int (*(*t_papa)[2])[3];
typedef int (*t_fp)(int);
typedef t_p1 *t_typedef_ptr;
typedef t_c1 t_typedef_arr[5];
struct s { int x; };
typedef struct s *t_sp[2];

void vla_scope(int n)
{
    typedef int t_v[n];
    typedef int *t_vp[n];
    typedef int (*t_pv)[n];
    typedef int t_v2[n][2];
    typedef int t_2v[2][n];
    typedef int *(*t_pvp)[n];
}
