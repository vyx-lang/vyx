// Producer-side output transaction. The observer runs synchronously after a
// MaybeUninit::write returns, even inside a helper or a macro expansion.
use std::ptr;

extern "C" {
    #[link_name = "__dci_swap_SUFFIX"]
    fn swap_active(next: *mut Frame) -> *mut Frame;
}

struct Slot {
    address: *mut u8,
    destroy: unsafe fn(*mut u8),
    previous: Option<usize>,
    live: bool,
}

impl Slot {
    fn new<T>(address: *mut T) -> Self {
        Self {
            address: address.cast(),
            destroy: |p| unsafe { ptr::drop_in_place(p.cast::<T>()) },
            previous: None,
            live: false,
        }
    }
}

#[repr(C)]
struct Frame {
    notify: unsafe extern "C" fn(*mut Frame, *mut u8),
    slots: *mut Slot,
    count: usize,
    last: Option<usize>,
    completed: usize,
    duplicate: bool,
}

unsafe extern "C" fn written(frame: *mut Frame, address: *mut u8) {
    let frame = &mut *frame;
    for index in 0..frame.count {
        let slot = &mut *frame.slots.add(index);
        if slot.address == address {
            if slot.live {
                frame.duplicate = true;
                return;
            }
            slot.live = true;
            slot.previous = frame.last;
            frame.last = Some(index);
            frame.completed += 1;
            return;
        }
    }
}

struct Active(*mut Frame);
impl Drop for Active {
    fn drop(&mut self) {
        unsafe {
            swap_active(self.0);
        }
    }
}

impl Frame {
    fn new(slots: &mut [Slot]) -> Self {
        Self {
            notify: written,
            slots: slots.as_mut_ptr(),
            count: slots.len(),
            last: None,
            completed: 0,
            duplicate: false,
        }
    }

    unsafe fn invoke<R>(&mut self, call: impl FnOnce() -> R) -> R {
        // The frame stays on this stack until the previous observer is
        // restored. In particular, detach before entering any destructor.
        let _scope = Active(swap_active(self));
        call()
    }

    fn complete(&self) -> bool {
        !self.duplicate && self.completed == self.count
    }
    fn commit(&mut self) {
        self.last = None;
    }
}

impl Drop for Frame {
    fn drop(&mut self) {
        while let Some(index) = self.last {
            unsafe {
                let slot = &mut *self.slots.add(index);
                self.last = slot.previous;
                (slot.destroy)(slot.address);
            }
        }
    }
}
