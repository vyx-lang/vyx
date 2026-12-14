// The expression owns the final storage and all cleanup. Worker threads
// publish only completion numbers through the producer's shared registry.
extern "C" {
    #[link_name = "__dci_register_SUFFIX"]
    fn register(address: usize);
    #[link_name = "__dci_finish_SUFFIX"]
    fn finish(address: usize) -> i64;
}

struct Slot {
    address: *mut u8,
    destroy: unsafe fn(*mut u8),
    order: i64,
}

impl Slot {
    fn new<T>(address: *mut T) -> Self {
        Self {
            address: address.cast(),
            destroy: |p| unsafe { std::ptr::drop_in_place(p.cast::<T>()) },
            order: 0,
        }
    }
}

struct Active<'s>(&'s mut [Slot]);

impl Drop for Active<'_> {
    fn drop(&mut self) {
        // All scoped workers have joined, including during unwinding.
        // Detach every address before running any user destructor.
        for slot in &mut *self.0 {
            slot.order = unsafe { finish(slot.address as usize) };
        }
    }
}

struct Frame<'s> {
    slots: &'s mut [Slot],
    committed: bool,
}

impl<'s> Frame<'s> {
    fn new(slots: &'s mut [Slot]) -> Self {
        Self {
            slots,
            committed: false,
        }
    }

    unsafe fn invoke<R>(&mut self, call: impl FnOnce() -> R) -> R {
        for slot in &*self.slots {
            register(slot.address as usize);
        }
        let _scope = Active(self.slots);
        call()
    }

    fn complete(&self) -> bool {
        self.slots.iter().all(|slot| slot.order > 0)
    }

    fn commit(&mut self) {
        self.committed = true;
    }
}

impl Drop for Frame<'_> {
    fn drop(&mut self) {
        if !self.committed {
            self.slots
                .sort_unstable_by_key(|slot| slot.order.unsigned_abs());
            for slot in self.slots.iter().rev() {
                if slot.order != 0 {
                    unsafe { (slot.destroy)(slot.address) };
                }
            }
        }
    }
}
