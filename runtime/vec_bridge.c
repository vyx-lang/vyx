// Older seeds supply the four C callbacks directly. The archive linker
// selects this adapter only for compilers that export Itanium names.
extern int _Z12boot_vec_newv(void);
extern int _Z12boot_vec_leni(int);
extern int _Z12boot_vec_getii(int, int);
extern int _Z13boot_vec_pushii(int, int);

int boot_vec_new(void) { return _Z12boot_vec_newv(); }
int boot_vec_len(int id) { return _Z12boot_vec_leni(id); }
int boot_vec_get(int id, int index) { return _Z12boot_vec_getii(id, index); }
int boot_vec_push(int id, int value) { return _Z13boot_vec_pushii(id, value); }
