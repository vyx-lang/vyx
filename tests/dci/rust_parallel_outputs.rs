use std::mem::MaybeUninit;
use writer::Ticket;

pub fn produce(
    first: &mut MaybeUninit<Ticket>,
    second: &mut MaybeUninit<Ticket>,
    third: &mut MaybeUninit<Ticket>,
    mode: i32,
    lane: i32,
) -> i32 {
    if mode == 7 {
        let gate = std::sync::Barrier::new(3);
        std::thread::scope(|s| {
            // Both workers start writing only when the parent begins unwinding.
            struct Release<'a>(&'a std::sync::Barrier);
            impl Drop for Release<'_> {
                fn drop(&mut self) {
                    self.0.wait();
                }
            }
            s.spawn(|| {
                gate.wait();
                writer::raw(first, 1, lane);
            });
            s.spawn(|| {
                gate.wait();
                unsafe { second.as_mut_ptr().write(writer::ticket(2, lane)) };
            });
            let _release = Release(&gate);
            writer::direct(third, 3, lane);
            panic!("parent before concurrent writes");
        });
    }
    std::thread::scope(|s| {
        // These workers share no output, and join provides a deterministic
        // completion order regardless of which OS thread starts first.
        let t = s.spawn(move || {
            writer::raw(third, if mode == 0 { 0 } else { 3 }, lane);
            if mode == 1 {
                panic!("worker after one");
            }
        });
        if mode == 6 {
            writer::rendezvous();
        }
        t.join().unwrap();
        s.spawn(move || writer::direct(first, 1, lane))
            .join()
            .unwrap();
        if mode == 2 || (mode == 6 && lane == 1) {
            panic!("parent after two");
        }
        if mode == 3 {
            return;
        }
        s.spawn(move || {
            writer::raw(second, 2, lane);
            if mode == 4 {
                panic!("worker after three");
            }
        });
    });
    42
}

pub fn read(ticket: &Ticket) -> i32 {
    ticket.value
}

pub fn trace(lane: i32) -> i32 {
    writer::trace(lane)
}

pub fn concurrent() -> bool {
    writer::concurrent()
}
