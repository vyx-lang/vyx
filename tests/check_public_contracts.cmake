# Imported contracts must work with only interfaces and separately linked objects.
set(contracts "${work}/public-contracts")
set(apis "${contracts}/api")
file(MAKE_DIRECTORY "${apis}")
file(WRITE "${contracts}/shapes.vyx" [[module shapes;
pub class Counter {
    n: i32;
    pub fn new(n: i32) -> Self { return Self { n: n }; }
    pub fn read(&self) -> i32 { return self.n; }
    fn secret(&self) -> i32 { return 87134; }
}
pub trait Metric { fn measure(&self) -> i32; fn extra(&self) -> i32 { return 2; } }
impl Metric for Counter { fn measure(&self) -> i32 { return self.n; } }
pub interface Tag { fn tag(&self) -> i32 { return 4; } }
trait Hidden { fn hidden(&self) -> i32; }
impl Hidden for Counter { fn hidden(&self) -> i32 { return 0; } }
pub class Cell<T> { pub value: T; pub fn take(self) -> T { return self.value; } }
pub fn wrap<T>(v: T) -> Cell<T> { return Cell::<T>{value:v}; }
]])
file(WRITE "${contracts}/facade.vyx" [[module facade;
pub use shapes;
pub use Number = shapes.Counter;
pub use shapes as original;
]])
file(WRITE "${contracts}/client_api.vyx" "module client.api; pub use facade;")
file(WRITE "${contracts}/entry.vyx" [[module entry; use client.api as api;
struct Other {}
impl api.Tag for Other {}
fn dispatch(x: &dyn api.Metric) -> i32 { return x.measure() + x.extra(); }
fn constrained<T>(x: T) -> i32 where T: api.Tag { return x.tag(); }
fn main() -> i32 {
    let c = api.Number(18);
    return dispatch(&c) + api.original.wrap(c.read()).take() + constrained(Other{});
}
]])
foreach(part IN ITEMS shapes facade client_api)
    run("${COMPILER}" "${contracts}/${part}.vyx" --interface-root "${apis}" --emit=vyi -o "${apis}/${part}.vyi")
    run("${COMPILER}" "${contracts}/${part}.vyx" --interface-root "${apis}" --emit=obj -o "${contracts}/${part}.o")
endforeach()
file(READ "${apis}/shapes.vyi" api_text)
if(api_text MATCHES "87134" OR NOT api_text MATCHES "return self.value" OR NOT api_text MATCHES "return 4")
    message(FATAL_ERROR "Interface did not preserve the correct concrete, generic or default body")
endif()
run("${COMPILER}" "${contracts}/entry.vyx" --interface-root "${apis}" --emit=obj -o "${contracts}/entry.o")
run("${CLANG}" "${contracts}/shapes.o" "${contracts}/facade.o" "${contracts}/client_api.o" "${contracts}/entry.o" "${RUNTIME}" -o "${contracts}/linked${EXE}")
check_program("${contracts}/linked${EXE}")
run("${COMPILER}" "${contracts}/entry.vyx" --module-source "${contracts}/facade.vyx"
    --module-source "${contracts}/client_api.vyx" --module-source "${contracts}/shapes.vyx" --emit=exe -o "${contracts}/combined${EXE}")
check_program("${contracts}/combined${EXE}")
foreach(member IN ITEMS secret hidden)
    file(WRITE "${contracts}/invalid.vyx" "module entry; use client.api; fn bad() -> i32 { return Number(1).${member}(); }")
    execute_process(COMMAND "${COMPILER}" "${contracts}/invalid.vyx" --interface-root "${apis}"
        OUTPUT_QUIET ERROR_VARIABLE err RESULT_VARIABLE status)
    if(status STREQUAL "0" OR NOT err MATCHES "unknown method")
        message(FATAL_ERROR "Re-export exposed private method ${member}: ${err}")
    endif()
endforeach()

# Homonymous protocols are distinct identities, including on the same receiver.
foreach(pair IN ITEMS first second)
    if(pair STREQUAL "first")
        set(n 30)
    else()
        set(n 12)
    endif()
    file(WRITE "${contracts}/${pair}.vyx" "module ${pair}; pub trait Value { fn read(&self)->i32 { return ${n}; } }")
    run("${COMPILER}" "${contracts}/${pair}.vyx" --emit=vyi -o "${apis}/${pair}.vyi")
endforeach()
file(WRITE "${contracts}/homonyms.vyx" [[module homonyms; use first as a; use second as b;
struct Item {}
impl a.Value for Item {} impl b.Value for Item {}
fn one(x:&dyn a.Value)->i32 { return x.read(); }
fn two(x:&dyn b.Value)->i32 { return x.read(); }
fn main()->i32 { let x=Item{}; return one(&x)+two(&x); }
]])
run("${COMPILER}" "${contracts}/homonyms.vyx" --interface-root "${apis}" --emit=exe -o "${contracts}/homonyms${EXE}")
check_program("${contracts}/homonyms${EXE}")
file(WRITE "${contracts}/ambiguous.vyx" "module combined; pub use first; pub use second;")
run("${COMPILER}" "${contracts}/ambiguous.vyx" --interface-root "${apis}" --emit=vyi -o "${apis}/combined.vyi")
file(WRITE "${contracts}/invalid.vyx" "module entry; use combined; fn test(x: &dyn Value)->i32 {return 0;}")
execute_process(COMMAND "${COMPILER}" "${contracts}/invalid.vyx" --interface-root "${apis}"
    OUTPUT_QUIET ERROR_VARIABLE err RESULT_VARIABLE status)
if(status STREQUAL "0" OR NOT err MATCHES "ambiguous re-exported name")
    message(FATAL_ERROR "Expected ambiguous protocol re-export: ${err}")
endif()

# Imported names follow public edges in cycles; a diamond preserves identity.
file(WRITE "${contracts}/left.vyx" "module left; pub use right; pub use shapes;")
file(WRITE "${contracts}/right.vyx" "module right; pub use left; pub use shapes;")
file(WRITE "${contracts}/cycle.vyx" "module cycle; use left; fn main()->i32 {return NumberOfDays();} fn NumberOfDays()->i32 {return Counter(42).read();}")
run("${COMPILER}" "${contracts}/cycle.vyx" --module-source "${contracts}/left.vyx" --module-source "${contracts}/right.vyx"
    --interface-root "${apis}" --emit=obj -o "${contracts}/cycle.o")
run("${CLANG}" "${contracts}/shapes.o" "${contracts}/cycle.o" "${RUNTIME}" -o "${contracts}/cycle${EXE}")
check_program("${contracts}/cycle${EXE}")

# A concrete class initializer belongs to the producer. Generic class statics
# share storage and their guard across all objects instantiating the same owner.
file(WRITE "${contracts}/storage.vyx" [[module storage;
extern "C" { fn putchar(x:i32)->i32; }
fn seed()->i32 { putchar(88); return 1; }
pub class Catalog {
    pub struct Entry { pub value:i32 }
    struct Hidden {}
    pub static var count:i32 = seed();
}
pub class Bucket<T> { pub static var count:i32 = 1; }
pub struct Counter<T> { pub static var count:i32 = 0; }
impl<T> Counter<T> {
    pub static var hits:i32 = 0;
    static let secret:i32 = 1;
}
impl Counter<i32> { pub static var offset:i32 = seed(); }
pub fn initialize()->i32 {
    Catalog::count=10; Bucket<i32>::count=15;
    Counter<i32>::count=10; Counter<i32>::hits=4;
    Counter<i32>::offset = Counter<i32>::secret + 1;
    return 1;
}
]])
file(WRITE "${contracts}/storage-client.vyx" [[module entry; use storage;
fn main()->i32 {
    let extra=initialize();
    let sum=Catalog::count+Bucket<i32>::count+Counter<i32>::count;
    let sample=Catalog::Entry {value:sum+Counter<i32>::hits+Counter<i32>::offset};
    return sample.value+extra;
}
]])
run("${COMPILER}" "${contracts}/storage.vyx" --emit=vyi -o "${apis}/storage.vyi")
run("${COMPILER}" "${contracts}/storage.vyx" --emit=obj -o "${contracts}/storage.o")
run("${COMPILER}" "${contracts}/storage-client.vyx" --interface-root "${apis}" --emit=obj -o "${contracts}/storage-client.o")
run("${CLANG}" "${contracts}/storage.o" "${contracts}/storage-client.o" "${RUNTIME}" -o "${contracts}/storage-app${EXE}")
execute_process(COMMAND "${contracts}/storage-app${EXE}" RESULT_VARIABLE status OUTPUT_VARIABLE stdout)
if(NOT status STREQUAL "42" OR NOT stdout STREQUAL "XX")
    message(FATAL_ERROR "Cross-module static initialization returned ${status}, printed '${stdout}'")
endif()
# Generate both target objects on the same host without a target linker or SDK.
foreach(triple IN ITEMS x86_64-pc-windows-msvc arm64-apple-darwin)
    set(windows 0)
    if(triple MATCHES "windows")
        set(windows 1)
    endif()
    set(ir "${contracts}/storage-${triple}.ll")
    run("${CMAKE_COMMAND}" -E env "VYX_TARGET_TRIPLE=${triple}"
        "VYX_TARGET_LAYOUT=64,8,1,2,4,8,4,8,${windows}"
        "${COMPILER}" "${contracts}/storage.vyx" --emit=llvm -o "${ir}")
    file(READ "${ir}" llvm)
    if((windows AND NOT llvm MATCHES "comdat any") OR (NOT windows AND llvm MATCHES "comdat any"))
        message(FATAL_ERROR "Unexpected static COMDAT selection for ${triple}")
    endif()
    run("${CLANG}" "--target=${triple}" -Wno-override-module -x ir -c "${ir}" -o "${ir}.o")
endforeach()
file(WRITE "${contracts}/invalid.vyx" "module entry; use storage; fn test(x: Catalog::Hidden)->i32 {return 0;}")
execute_process(COMMAND "${COMPILER}" "${contracts}/invalid.vyx" --interface-root "${apis}"
    OUTPUT_QUIET ERROR_VARIABLE err RESULT_VARIABLE status)
if(status STREQUAL "0" OR NOT err MATCHES "class item is not visible")
    message(FATAL_ERROR "Expected private nested type to remain hidden: ${err}")
endif()
file(WRITE "${contracts}/invalid.vyx" "module entry; use storage; fn test()->i32 {return Counter<i32>::secret;}")
execute_process(COMMAND "${COMPILER}" "${contracts}/invalid.vyx" --interface-root "${apis}"
    OUTPUT_QUIET ERROR_VARIABLE err RESULT_VARIABLE status)
if(status STREQUAL "0" OR NOT err MATCHES "static member is not visible")
    message(FATAL_ERROR "Expected private impl static to remain hidden: ${err}")
endif()

# Optimized callers can each inline the same template or its closure.
file(WRITE "${contracts}/memo.vyx" [[module memo;
pub fn advance<T>(delta:i32)->i32 { static var count = 0; count += delta; return count; }
pub fn reader<T>(initial:i32)->fn() -> i32 {
    return [initial]() { static let cached = initial; return cached; };
}
pub fn seed()->i32 { return advance::<i32>(19) + reader::<i32>(21)(); }
]])
file(WRITE "${contracts}/memo-client.vyx" [[module entry; use memo;
fn main()->i32 {
    if (seed() != 40 || advance::<bool>(7) != 7) { return 1; }
    return advance::<i32>(2) + reader::<i32>(0)();
}
]])
run("${COMPILER}" "${contracts}/memo.vyx" --emit=vyi -o "${apis}/memo.vyi")
run("${COMPILER}" "${contracts}/memo.vyx" -O2 --emit=obj -o "${contracts}/memo.o")
run("${COMPILER}" "${contracts}/memo-client.vyx" --interface-root "${apis}" -O2 --emit=obj -o "${contracts}/memo-client.o")
run("${CLANG}" "${contracts}/memo.o" "${contracts}/memo-client.o" "${RUNTIME}" -o "${contracts}/memo-app${EXE}")
check_program("${contracts}/memo-app${EXE}")
