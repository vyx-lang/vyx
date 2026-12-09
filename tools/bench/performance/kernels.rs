use std::ffi::c_void;

unsafe extern "C" {
    fn getchar() -> i32;
    fn putchar(c: i32) -> i32;
    fn malloc(size: usize) -> *mut c_void;
    fn free(address: *mut c_void);
}

fn scalar(seed: u32) -> u32 {
    let mut state = seed;
    let mut i = 0;
    while i < 48000000 {
        state = state.wrapping_mul(1664525).wrapping_add(1013904223).wrapping_add(state / 65536);
        i += 1;
    }
    state
}

fn memory(seed: u32) -> u32 {
    let count = 262144u32;
    // Every entry is initialized before traversal, and every stored index is below count.
    unsafe {
        let links = malloc(count as usize * size_of::<u32>()).cast::<u32>();
        if links.is_null() { return 0; }
        let increment = 1013904223 + seed * 2;
        let mut i = 0u32;
        while i < count {
            links.add(i as usize).write(i.wrapping_mul(1664525).wrapping_add(increment) % count);
            i += 1;
        }
        let mut index = seed % count;
        let mut step = 0;
        while step < 20000000 {
            index = *links.add(index as usize);
            step += 1;
        }
        free(links.cast());
        index
    }
}

fn main() {
    let workload = unsafe { getchar() };
    let seed = unsafe { getchar() };
    if seed < 0 { std::process::exit(1); }
    let value = match workload {
        65 => scalar(seed as u32),
        66 => memory(seed as u32),
        _ => std::process::exit(1),
    };
    let mut divisor = 268435456u32;
    while divisor > 0 {
        let digit = ((value / divisor) % 16) as i32;
        unsafe { putchar(if digit < 10 { 48 + digit } else { 55 + digit }); }
        divisor /= 16;
    }
    unsafe { putchar(10); }
}
