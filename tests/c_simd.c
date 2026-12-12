typedef double d2 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
extern d2 vyx_vector(d2 x, d2 y);
d2 c_scale(d2 x) { return x * (d2){3.0, -2.0}; }
f4 c_apply(f4 (*f)(f4), f4 x) { return f(x); }
int c_check(void) {
    d2 v = vyx_vector((d2){2.0, 4.0}, (d2){5.0, 1.0});
    return v[0] == 11.0 && v[1] == -7.0 ? 42 : 2;
}
