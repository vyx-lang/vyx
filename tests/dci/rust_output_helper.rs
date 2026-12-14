//! A separately compiled dependency. All writes and the payload's Drop live here.
use std::mem::MaybeUninit;
use std::sync::atomic::{AtomicI32, Ordering::SeqCst};
use std::sync::Barrier;

static TRACE: [AtomicI32; 4] = [const { AtomicI32::new(0) }; 4];
pub struct Ticket {
    pub value: i32,
    lane: usize,
}

pub fn ticket(value: i32, lane: i32) -> Ticket {
    Ticket {
        value,
        lane: lane as usize,
    }
}

impl Drop for Ticket {
    fn drop(&mut self) {
        TRACE[self.lane]
            .fetch_update(SeqCst, SeqCst, |n| Some(n * 10 + self.value))
            .unwrap();
    }
}

pub fn trace(lane: i32) -> i32 {
    TRACE[lane as usize].swap(0, SeqCst)
}

#[inline(never)]
pub fn raw(slot: &mut MaybeUninit<Ticket>, value: i32, lane: i32) {
    let dst = slot.as_mut_ptr();
    if value == 0 {
        panic!("obtained pointer only");
    }
    unsafe { dst.write(ticket(value, lane)) };
}

#[inline(never)]
pub fn direct(slot: &mut MaybeUninit<Ticket>, value: i32, lane: i32) {
    slot.write(ticket(value, lane));
}

// Synchronize two independent calls while both have live output transactions.
static BOTH: std::sync::LazyLock<Barrier> = std::sync::LazyLock::new(|| Barrier::new(2));
pub fn rendezvous() {
    BOTH.wait();
}

extern "C" {
    fn check_outputs(lane: i32) -> i32;
}

pub fn concurrent() -> bool {
    std::thread::scope(|s| {
        let a = s.spawn(|| unsafe { check_outputs(1) });
        let b = s.spawn(|| unsafe { check_outputs(2) });
        a.join().unwrap() == 42 && b.join().unwrap() == 42
    })
}
