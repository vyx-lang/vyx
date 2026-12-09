set(dir "${work}/method-variants")
file(MAKE_DIRECTORY "${dir}")
file(WRITE "${dir}/api.vyx" [=[@[version("1.2.3")] module meter;
pub struct Counter { pub n: i32 }
impl Counter {
    pub fn tick(&self, x: i32) -> i32 { return self.n + x; }
    @[variant("fast")] pub fn tick(&mut self, x: i32) -> i32 { self.n = self.n + x; return self.n; }
    @[variant("fast")] @[reflect] pub fn tick(&self, yes: bool) -> i32 { return 7; }
    @[variant("fast")] pub fn make(n: i32) -> Counter { return Counter { n: n }; }
    @[variant("fast")] pub fn generic<T>(&self, x: T) -> T { return x; }
    @[variant("hidden")] fn secret(&self) -> i32 { return 99; }
}
]=])
file(WRITE "${dir}/client.vyx" [=[use meter;
fn main() -> i32 {
    var c = Counter::make@1.2.3["fast"](1);
    let b = c.tick@1.2.3["fast"](2);
    let name = "tick@1.2.3[\"fast\"]";
    if (getType(c).findMethod(name) < 0) { return 1; }
    let f: fn(bool) -> i32 = getType(c).bind(name, &c);
    if (f(true) != c.tick@1.2.3["fast"](true)) { return 2; }
    return c.tick@1.2.3(2) + f(true) + b + c.generic@1.2.3["fast"]::<i32>(27);
}
]=])
run("${COMPILER}" "${dir}/client.vyx" --module-source "${dir}/api.vyx" --emit=exe -o "${dir}/combined${EXE}")
check_program("${dir}/combined${EXE}")
run("${COMPILER}" "${dir}/api.vyx" --emit=vyi -o "${dir}/api.vyi")
run("${COMPILER}" "${dir}/api.vyx" --emit=obj -o "${dir}/api.o")
run("${COMPILER}" "${dir}/client.vyx" --interface "${dir}/api.vyi" --emit=obj -o "${dir}/client.o")
run("${CLANG}" "${dir}/client.o" "${dir}/api.o" "${RUNTIME}" -o "${dir}/linked${EXE}")
check_program("${dir}/linked${EXE}")
foreach(call IN ITEMS [=[tick@9.0.0["fast"](true)]=] [=[tick@1.2.3["absent"](true)]=] [=[secret@1.2.3["hidden"]()]=])
    file(WRITE "${dir}/invalid.vyx" "use meter; fn main() -> i32 { let c = Counter { n: 0 }; return c.${call}; }")
    execute_process(COMMAND "${COMPILER}" "${dir}/invalid.vyx" --interface "${dir}/api.vyi"
        RESULT_VARIABLE code ERROR_VARIABLE error OUTPUT_QUIET)
    if(code STREQUAL "0" OR NOT error MATCHES "unknown method")
        message(FATAL_ERROR "Expected method lookup to reject ${call}, got ${code}: ${error}")
    endif()
endforeach()
file(WRITE "${dir}/trait.vyx" [=[@[version("1.2.3")] module scoring;
struct Counter {}
class Sample {
    fn value(&self) -> i32 { return 1; }
    @[variant("fast")] virtual fn value(&self) -> i32 { return 20; }
}
class Derived: Sample { @[variant("fast")] override fn value(&self) -> i32 { return 42; } }
fn class_value(v: &dyn Sample) -> i32 { return v.value@1.2.3["fast"](); }
trait Score { fn read(&self) -> i32; @[variant("fast")] fn read(&self) -> i32; }
impl Score for Counter {
    fn read(&self) -> i32 { return 1; }
    @[variant("fast")] fn read(&self) -> i32 { return 20; }
}
fn erased(x: &dyn Score) -> i32 { return x.read@1.2.3["fast"](); }
fn bounded<T>(x: T) -> i32 where T: Score { return x.read@1.2.3["fast"](); }
fn main() -> i32 {
    let x = Counter {}; let s = Sample {};
    if (s.value@1.2.3["fast"]() != 20 || s.value() != 1) { return 3; }
    let child = Derived { Sample: Sample {} };
    if (class_value(&child) != 42) { return 4; }
    return x.read() + x.read@1.2.3() + erased(&x) + bounded(x);
}
]=])
run("${COMPILER}" "${dir}/trait.vyx" --emit=exe -o "${dir}/trait${EXE}")
check_program("${dir}/trait${EXE}")
