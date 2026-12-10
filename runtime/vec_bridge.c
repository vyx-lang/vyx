// Older seeds supply the four C callbacks directly. The archive linker
// selects this adapter only for compilers that export Itanium names.
extern int _ZN4vyxc7buffers12boot_vec_newEv(void);
extern int _ZN4vyxc7buffers12boot_vec_lenEi(int);
extern int _ZN4vyxc7buffers12boot_vec_getEii(int, int);
extern int _ZN4vyxc7buffers13boot_vec_pushEii(int, int);
extern const int *_ZN4vyxc7buffers13boot_vec_dataEi(int);

const int *boot_vec_data(int id) { return _ZN4vyxc7buffers13boot_vec_dataEi(id); }

int boot_vec_new(void) { return _ZN4vyxc7buffers12boot_vec_newEv(); }
int boot_vec_len(int id) { return _ZN4vyxc7buffers12boot_vec_lenEi(id); }
int boot_vec_get(int id, int index) { return _ZN4vyxc7buffers12boot_vec_getEii(id, index); }
int boot_vec_push(int id, int value) { return _ZN4vyxc7buffers13boot_vec_pushEii(id, value); }
