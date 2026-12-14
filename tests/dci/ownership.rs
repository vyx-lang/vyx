use std::sync::{Arc, atomic::{AtomicI32, Ordering::SeqCst}};

static DROPS: AtomicI32 = AtomicI32::new(0);
pub struct Owned { value: i32 }

impl Drop for Owned {
    fn drop(&mut self) { DROPS.fetch_add(1, SeqCst); }
}

impl Owned {
    pub fn new(value: i32) -> Self { Self { value } }
    pub fn read(&self) -> i32 { self.value }
    pub fn add(&mut self, x: i32) { self.value += x; }
    pub fn take(self) -> i32 { self.value }
}
pub fn dropped() -> i32 { DROPS.load(SeqCst) }
pub fn create(n: i32) -> Owned { Owned::new(n) }
pub fn consume(x: Owned) -> i32 { x.value }
pub fn boxed(n: i32) -> Box<Owned> { Box::new(Owned::new(n)) }
pub fn from_box(x: Box<Owned>) -> i32 { x.value }
pub fn shared(n: i32) -> Arc<Owned> { Arc::new(Owned::new(n)) }
pub fn share(x: Arc<Owned>) -> i32 { Arc::strong_count(&x) as i32 }
pub fn refs(x: &Arc<Owned>) -> i32 { Arc::strong_count(x) as i32 }
pub fn fail_owned(_x: Owned) -> i32 { panic!("moved") }
pub fn keep_alive(_a: Arc<Owned>) -> i32 { panic!("shared") }
