/* Before U89, Skip 2: a record in a parsed header, reached through a
 * typedef elsewhere.  Under the main-only collector scope (U88) types.h is
 * external and S is Forward_Decl 0; Skip 2 is main-header only
 * (skip2_main). */
struct S {
    int x;
};
