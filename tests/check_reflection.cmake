set(dir "${work}/reflection")
file(MAKE_DIRECTORY "${dir}")
file(WRITE "${dir}/members.attr" [[attribute api.inspect {
    version: 1; targets: [field, function]; arguments {} consequence: reflect;
}]])
file(WRITE "${dir}/model.vyx" [[@[version("2.0.0")] module model;
pub struct Counter {
    @[api.inspect] @[migrate("1.0.0","2.0.0","old")] pub current: i32,
    @[reflect] secret: i32,
    pub unregistered: i32
}
impl Counter {
    @[reflect] pub fn add(&self, n: i32) -> i32 { return self.current + n; }
    pub fn add(&self, yes: bool) -> i32 { return 0; }
    @[reflect] pub fn read(&self, yes: bool) -> i32 { return self.current; }
    @[reflect] pub fn read(&self, delta: i32) -> i32 { return self.current + delta; }
    @[api.inspect] pub fn sub(&self, n: i32) -> i32 { return self.current - n; }
    @[reflect] pub fn update(&mut self, n: i32) -> void { self.current = n; }
    @[reflect] private fn hidden(&self) -> i32 { return self.secret; }
}
pub fn make() -> Counter { return Counter { current: 0, secret: 99, unregistered: 2 }; }
pub fn subtraction() -> i32 { return Type.of(Counter).findMethod("sub"); }
]])
file(WRITE "${dir}/client.vyx" [[module client;
use model;
fn choose(t: TypeInfo<Counter>, name: &str, c: &Counter) -> i32 {
    let f: fn(i32) -> i32 = t.method(name).bind(c);
    return f(1);
}
fn main() -> i32 {
    var c = make(); let t = getType(c);
    if (t.fieldCount() != 1 || t.methodCount() != 5) { return 1; }
    if (t.findField("old") != t.findField("current") || t.findField("old") < 0) { return 2; }
    if (t.findField("secret") != -1 || t.findField("unregistered") != -1) { return 3; }
    if (t.findMethod("hidden") != -1) { return 4; }
    { let set = Type.of(Counter).method("update").bind(&mut c); set(21); }
    let r = t.field("old").borrow(&c); if (*r != 21) { return 5; }
    let direct = t.method("add").bind(&c); if (direct(0) != 21) { return 6; }
    let by_flag: fn(bool) -> i32 = t.method("read").bind(&c);
    let by_delta: fn(i32) -> i32 = t.method("read").bind(&c);
    if (by_flag(true) != 21 || by_delta(2) != 23) { return 8; }
    if (subtraction() != t.findMethod("sub")) { return 7; }
    let sub: fn(i32) -> i32 = t.bind(subtraction(), &c);
    return choose(t, "add", &c) + sub(1);
}
]])
set(schema --attr "${dir}/members.attr")
run("${COMPILER}" "${dir}/model.vyx" ${schema} --emit=vyi -o "${dir}/moved.vyi")
run("${COMPILER}" "${dir}/model.vyx" ${schema} --emit=obj -o "${dir}/model.o")
run("${COMPILER}" "${dir}/client.vyx" ${schema} --interface "${dir}/moved.vyi" --emit=obj -o "${dir}/client.o")
run("${CLANG}" "${dir}/client.o" "${dir}/model.o" "${RUNTIME}" -o "${dir}/linked${EXE}")
check_program("${dir}/linked${EXE}")
run("${COMPILER}" "${dir}/client.vyx" ${schema} --module-source "${dir}/model.vyx" --emit=exe -o "${dir}/source${EXE}")
check_program("${dir}/source${EXE}")
function(reject_reflection code expected)
    file(WRITE "${dir}/invalid.vyx" "module probe; use model; ${code}")
    execute_process(COMMAND "${COMPILER}" "${dir}/invalid.vyx" ${schema} --interface "${dir}/moved.vyi"
        RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
    if(NOT status STREQUAL "1" OR NOT error MATCHES "${expected}")
        message(FATAL_ERROR "Expected ${expected}, got ${status}: ${error}")
    endif()
endfunction()
reject_reflection("fn f(c: Counter) -> fn(i32) -> i32 { return getType(c).method(\"add\").bind(&c); }" "outlives")
reject_reflection("fn f(c: Counter) -> i32 { let f = getType(c).method(\"hidden\").bind(&c); return f(); }" "inaccessible")
reject_reflection("fn f(c: Counter) -> i32 { let r = getType(c).field(\"unregistered\").borrow(&c); return *r; }" "not registered")
file(WRITE "${dir}/generic.vyx" [[struct Cell<T> { @[reflect] value: T }
impl<T> Cell<T> {
    @[reflect] fn identity(&self, n: i32) -> i32 { return n; }
}
fn main() -> i32 {
    let c = Cell<String> { value: String::from("x") };
    let f = Type.of::<Cell<String>>().method("identity").bind(&c);
    let desc = getType(c); if (desc.fieldCount() != 1) { return 1; }
    return f(41) + str_len(&c.value);
}
]])
run("${COMPILER}" "${dir}/generic.vyx" --emit=exe -o "${dir}/generic${EXE}")
check_program("${dir}/generic${EXE}")

reject_reflection([[fn f(c: Counter) -> i32 { let g = getType(c).method("read").bind(&c); return g(0); }]] "ambiguous reflected method")
reject_reflection([[fn f(c: Counter) -> i32 { let g: fn(u64) -> i32 = getType(c).method("read").bind(&c); return 0; }]] "no registered method matches")

# A dynamic lookup through the published SDK keeps its result tied to the instance.
run("${COMPILER}" "${SOURCE}/../stdlib/std/reflect.vyx" --emit=vyi -o "${dir}/reflect.vyi")
file(WRITE "${dir}/escape.vyx" [[module probe;
use model;
use std.reflect;
fn bad() -> Option<&'static i32> {
    let c = make();
    return borrowField::<Counter,i32>(&c, "current");
}
]])
execute_process(COMMAND "${COMPILER}" "${dir}/escape.vyx" ${schema}
    --interface "${dir}/moved.vyi" --interface "${dir}/reflect.vyi" --emit=obj -o "${dir}/escape.o"
    RESULT_VARIABLE status ERROR_VARIABLE error)
if(NOT status STREQUAL "1" OR NOT error MATCHES "outlives")
    message(FATAL_ERROR "Expected dynamic field borrow to expire with its owner, got ${status}: ${error}")
endif()
