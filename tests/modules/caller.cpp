namespace app::views {
struct Counter { int n; };
int count(const Counter&);
}
extern "C" int module_abi_check() { return app::views::count({42}); }
