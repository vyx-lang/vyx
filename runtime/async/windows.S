/* The Windows SDK implements GetCurrentFiber via the thread's NT_TIB.
 * The x86 Fiber callback has a system epilogue and calls the Vyx C entry. */
.text
#if defined(__i386__)
.globl _rt_windows_current_fiber
_rt_windows_current_fiber:
    movl %fs:0x10, %eax
    retl
.globl _rt_windows_fiber_entry
_rt_windows_fiber_entry:
    pushl 4(%esp)
    calll _rt_windows_enter_fiber
    addl $4, %esp
    retl $4
#elif defined(__x86_64__)
.globl rt_windows_current_fiber
rt_windows_current_fiber:
    movq %gs:0x20, %rax
    retq
.globl rt_windows_fiber_entry
rt_windows_fiber_entry:
    jmp rt_windows_enter_fiber
#elif defined(__aarch64__)
.globl rt_windows_current_fiber
rt_windows_current_fiber:
    ldr x0, [x18, #0x20]
    ret
.globl rt_windows_fiber_entry
rt_windows_fiber_entry:
    b rt_windows_enter_fiber
#else
#error Unsupported Windows processor for the fiber backend
#endif
