// One registry in the observed static library, shared by its codegen units.
// Only integer keys and completion numbers cross threads. No pointers into
// the caller's stack or access to the payload are needed by a worker.
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{LazyLock, Mutex};

#[derive(Default)]
struct Registry {
    slots: HashMap<usize, i64>,
    sequence: i64,
}

static ACTIVE: LazyLock<Mutex<Registry>> = LazyLock::new(Mutex::default);
static HAS_OUTPUTS: AtomicBool = AtomicBool::new(false);

#[export_name = "__dci_register_SUFFIX"]
pub extern "C" fn register(address: usize) {
    let mut state = ACTIVE.lock().unwrap();
    // Live Box allocations for non-zero-sized outputs cannot overlap.
    if state.slots.insert(address, 0).is_some() {
        std::process::abort();
    }
    if state.slots.len() == 1 {
        HAS_OUTPUTS.store(true, Ordering::Release);
    }
}

#[export_name = "__dci_written_SUFFIX"]
pub extern "C" fn written(address: *mut u8) {
    // Raw pointer writes also occur in ordinary code outside out calls.
    if !HAS_OUTPUTS.load(Ordering::Acquire) {
        return;
    }
    let mut state = ACTIVE.lock().unwrap();
    let Registry { slots, sequence } = &mut *state;
    if let Some(order) = slots.get_mut(&(address as usize)) {
        *sequence = sequence
            .checked_add(1)
            .unwrap_or_else(|| std::process::abort());
        // A negative completion number flags a protocol violation. Only the
        // last value still occupies the slot and can be safely dropped.
        *order = if *order == 0 { *sequence } else { -*sequence };
    }
}

#[export_name = "__dci_finish_SUFFIX"]
pub extern "C" fn finish(address: usize) -> i64 {
    let mut state = ACTIVE.lock().unwrap();
    let order = state.slots.remove(&address).unwrap();
    if state.slots.is_empty() {
        HAS_OUTPUTS.store(false, Ordering::Release);
        state.sequence = 0;
    }
    order
}
