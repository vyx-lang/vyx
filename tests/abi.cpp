int combine(int, int);
int shared(int const&, int const&);
int indirect(int*, int*);
template<class T> T identity(T);
extern "C" int abi_check() {
    int a = 19, b = 23;
    if (combine(a, b) != 42 || shared(a, b) != 42 || indirect(&a, &b) != 42) return 1;
    return identity(42);
}
