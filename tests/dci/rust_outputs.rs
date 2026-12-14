use std::mem::MaybeUninit;
use std::sync::Arc as Shared;
type SharedToken = Shared<Token>;
type TokenSlot = MaybeUninit<Token>;
use std::sync::atomic::{AtomicI32, Ordering::SeqCst};
static TRACE: AtomicI32 = AtomicI32::new(0);
pub struct Token {
    value: i32,
}
impl Drop for Token {
    fn drop(&mut self) {
        TRACE.store(TRACE.load(SeqCst) * 10 + self.value, SeqCst);
    }
}
macro_rules! put {
    ($dst:expr,$v:expr) => {
        $dst.write(Token { value: $v })
    };
}
impl Token {
    pub fn get(&self) -> i32 {
        self.value
    }
    pub fn build(
        first: &mut MaybeUninit<Token>,
        second: &mut MaybeUninit<Token>,
        third: &mut MaybeUninit<Token>,
        mode: i32,
    ) -> i32 {
        let alias = third;
        if mode == 0 {
            panic!("none");
        }
        initialize(alias, 3);
        if mode == 1 {
            panic!("one");
        }
        put!(first, 1);
        if mode == 2 {
            panic!("two");
        }
        if mode == 3 {
            return -1;
        }
        second.write(Token { value: 2 });
        if mode == 4 {
            panic!("all");
        }
        42
    }
}
pub fn trace() -> i32 {
    TRACE.swap(0, SeqCst)
}
pub fn one(out: &mut TokenSlot) {
    initialize(out, 4);
}
pub fn mixed(
    code: &mut core::mem::MaybeUninit<i32>,
    item: &mut MaybeUninit<Box<Token>>,
    shared: &mut MaybeUninit<SharedToken>,
    stop: bool,
) -> Token {
    shared.write(std::sync::Arc::new(Token { value: 7 }));
    code.write(42);
    item.write(Box::new(Token { value: 6 }));
    if stop {
        panic!("mixed");
    }
    Token { value: 5 }
}
pub fn inspect(item: &Box<Token>, shared: &SharedToken) -> i32 {
    item.value * 10 + shared.value
}
fn initialize(out: &mut MaybeUninit<Token>, n: i32) {
    out.write(Token { value: n });
}
