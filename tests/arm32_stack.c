#include <stddef.h>
#include <stdint.h>

typedef struct { _Bool ready; int8_t tag; int16_t count; } Packet;
#pragma pack(push, 1)
typedef struct { uint8_t key[2]; int16_t count; } Packed;
#pragma pack(pop)
typedef Packet (*Callback)(double, double, Packet, int32_t);

Packet vyx_stack_packet(double first, double second, Packet packet, int32_t extra);
int32_t vyx_stack_checks(void);

int32_t c_read_packet(const Packet *packet) {
    return packet->ready && packet->tag == -13 && packet->count == 31 ? 42 : 0;
}

Packed c_stack_packed(double first, double second, Packed packet, int32_t extra) {
    if (first != 1.25 || second != 2.5) return (Packed){0};
    packet.count += extra;
    return packet;
}

static Packet c_stack_packet(double first, double second, Packet packet, int32_t extra) {
    if (first != 1.25 || second != 2.5 || !c_read_packet(&packet)) return (Packet){0};
    packet.count += extra;
    return packet;
}

Callback c_stack_callback(void) { return c_stack_packet; }

int32_t c_stack_invoke(Callback callback) {
    Packet result = callback(1.25, 2.5, (Packet){1, -13, 31}, 11);
    return result.ready && result.tag == -13 && result.count == 42 ? 42 : 2;
}

int main(void) {
    Packet result = vyx_stack_packet(1.25, 2.5, (Packet){1, -13, 31}, 11);
    if (!result.ready || result.tag != -13 || result.count != 42) return 1;
    return vyx_stack_checks();
}

#ifdef VYX_ARM32_FREESTANDING
void *memset(void *dest, int value, size_t size) {
    unsigned char *out = dest;
    for (size_t i = 0; i < size; ++i) out[i] = value;
    return dest;
}

void _start(void) {
    // Linux user-mode QEMU supplies the kernel exit syscall without Bionic.
    register int status __asm__("r0") = main();
    register int syscall __asm__("r7") = 1;
    __asm__ volatile("svc 0" : : "r"(status), "r"(syscall) : "memory");
    __builtin_unreachable();
}
#endif
