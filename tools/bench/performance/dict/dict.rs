use std::collections::HashMap;

extern "C" {
    fn bench_init() -> u32;
    fn bench_keys() -> *const u32;
    fn bench_hits() -> *const u32;
    fn bench_misses() -> *const u32;
    fn bench_stamp();
    fn bench_finish(sum: u64, false_hits: u32, updated: u64, removed: u32, initial: u32, remaining: u32) -> i32;
}

fn main() {
    // The fixture owns the three immutable arrays until bench_finish.
    let (keys, hits, misses) = unsafe {
        let n = bench_init() as usize;
        (std::slice::from_raw_parts(bench_keys(), n),
         std::slice::from_raw_parts(bench_hits(), n),
         std::slice::from_raw_parts(bench_misses(), n))
    };
    let mut map = HashMap::<u32, u32>::new();
    let mut sum = 0u64;
    let mut updated = 0u64;
    let mut removed = 0u32;
    let mut false_hits = 0u32;

    unsafe { bench_stamp() };
    for (i, &key) in keys.iter().enumerate() { map.insert(key, i as u32 + 1); }
    let initial = map.len() as u32;
    unsafe { bench_stamp() };
    for key in hits {
        if let Some(&value) = map.get(key) { sum += value as u64; }
    }
    unsafe { bench_stamp() };
    for key in misses { false_hits += map.contains_key(key) as u32; }
    unsafe { bench_stamp() };
    for key in hits {
        if let Some(value) = map.get_mut(key) {
            *value += 1;
            updated += *value as u64;
        }
    }
    unsafe { bench_stamp() };
    for key in hits.iter().rev() {
        removed += map.remove(key).is_some() as u32;
    }
    unsafe { bench_stamp() };
    let code = unsafe { bench_finish(sum, false_hits, updated, removed, initial, map.len() as u32) };
    if code != 0 { std::process::exit(code); }
}
