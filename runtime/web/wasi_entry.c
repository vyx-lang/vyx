/* WASI libc calls these startup symbols; Vyx retains the C symbol main. */
#ifdef VYX_MAIN_WITH_ARGS
extern int vyx_entry(int argc, char **argv) __asm__("main");
int __main_argc_argv(int argc, char **argv) { return vyx_entry(argc, argv); }
#else
extern int vyx_entry(void) __asm__("main");
int __main_void(void) { return vyx_entry(); }
#endif
