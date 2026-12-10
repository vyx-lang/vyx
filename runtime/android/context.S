/* Android's libc has no swapcontext. On entry, save the outgoing ABI
 * nonvolatile state on its own stack and publish SP through argument 1.
 * Argument 2 is a saved SP or the aligned top of a new stack. Argument 3
 * is non-null only for a new stack; its entry never returns. */
.text
.p2align 2
.global vyx_android_switch
.hidden vyx_android_switch
.type vyx_android_switch, %function
#if defined(__arm__)
.syntax unified
.arm
.fpu neon
#endif
vyx_android_switch:
#if defined(__aarch64__)
    stp x18, x19, [sp, #-16]!
    stp x20, x21, [sp, #-16]!
    stp x22, x23, [sp, #-16]!
    stp x24, x25, [sp, #-16]!
    stp x26, x27, [sp, #-16]!
    stp x28, x29, [sp, #-16]!
    stp d8, d9, [sp, #-16]!
    stp d10, d11, [sp, #-16]!
    stp d12, d13, [sp, #-16]!
    stp d14, d15, [sp, #-16]!
    mrs x9, fpcr
    stp x9, x30, [sp, #-16]!
    mov x9, sp
    str x9, [x0]
    mov sp, x1
    cbz x2, 1f
    // x18 is reserved by Android for the shadow call stack.
    mov x29, xzr
    mov x18, x3
    blr x2
    brk #0
1:
    ldp x9, x30, [sp], #16
    msr fpcr, x9
    ldp d14, d15, [sp], #16
    ldp d12, d13, [sp], #16
    ldp d10, d11, [sp], #16
    ldp d8, d9, [sp], #16
    ldp x28, x29, [sp], #16
    ldp x26, x27, [sp], #16
    ldp x24, x25, [sp], #16
    ldp x22, x23, [sp], #16
    ldp x20, x21, [sp], #16
    ldp x18, x19, [sp], #16
    ret
#elif defined(__arm__)
    push {r4-r11, lr}
    vmrs r3, fpscr
    push {r3}
    vpush {d8-d15}
    str sp, [r0]
    mov sp, r1
    cmp r2, #0
    beq 1f
    mov r7, #0
    mov r11, #0
    blx r2
    udf #0
1:
    vpop {d8-d15}
    pop {r3}
    vmsr fpscr, r3
    pop {r4-r11, pc}
#elif defined(__x86_64__)
    pushq %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    subq $8, %rsp
    stmxcsr (%rsp)
    fnstcw 4(%rsp)
    movq %rsp, (%rdi)
    movq %rsi, %rsp
    testq %rdx, %rdx
    jz 1f
    xorl %ebp, %ebp
    call *%rdx
    ud2
1:
    ldmxcsr (%rsp)
    fldcw 4(%rsp)
    addq $8, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
#elif defined(__i386__)
    movl 4(%esp), %eax
    movl 8(%esp), %ecx
    movl 12(%esp), %edx
    pushl %ebp
    pushl %ebx
    pushl %esi
    pushl %edi
    subl $8, %esp
    stmxcsr (%esp)
    fnstcw 4(%esp)
    movl %esp, (%eax)
    movl %ecx, %esp
    testl %edx, %edx
    jz 1f
    xorl %ebp, %ebp
    call *%edx
    ud2
1:
    ldmxcsr (%esp)
    fldcw 4(%esp)
    addl $8, %esp
    popl %edi
    popl %esi
    popl %ebx
    popl %ebp
    ret
#else
#error Unsupported Android task ABI
#endif
.size vyx_android_switch, .-vyx_android_switch
.section .note.GNU-stack,"",%progbits
