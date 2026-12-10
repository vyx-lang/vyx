#ifndef VYX_BOOT_VEC_H
#define VYX_BOOT_VEC_H

#include <stdint.h>

/* The C host code links the Vyx buffer module's Itanium symbols directly. */
#define boot_vec_new _ZN4vyxc7buffers12boot_vec_newEv
#define boot_vec_len _ZN4vyxc7buffers12boot_vec_lenEi
#define boot_vec_get _ZN4vyxc7buffers12boot_vec_getEii
#define boot_vec_push _ZN4vyxc7buffers13boot_vec_pushEii
#define boot_vec_data _ZN4vyxc7buffers13boot_vec_dataEi

int32_t boot_vec_new(void);
int32_t boot_vec_len(int32_t id);
int32_t boot_vec_get(int32_t id, int32_t index);
int32_t boot_vec_push(int32_t id, int32_t value);
const int32_t *boot_vec_data(int32_t id);

#endif
