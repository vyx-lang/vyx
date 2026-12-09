cmake_minimum_required(VERSION 3.20)
file(MAKE_DIRECTORY "${WORK}")
file(WRITE "${WORK}/cursor.vyx" [[module test.cursor;
pub struct Once<T> { pub value: *T, pub available: bool }
impl<T> Iterator for Once<T> {
    type Item = T;
    fn next(&mut self) -> Option<T> {
        if (!self.available) { return None; }
        self.available = false;
        return Some(ptr_read(self.value));
    }
}
pub fn first<I>(it: I) -> Option<I::Item> where I: Iterator {
    var cursor = it;
    return cursor.next();
}
]])
file(WRITE "${WORK}/client.vyx" [[use test.cursor;
extern "C" { fn malloc(n: usize) -> rawptr; fn free(p: rawptr) -> void; }
fn main() -> i32 {
    let p = malloc(sizeof::<(i32, i32)>()) as *(i32, i32);
    ptr_write(p, (19, 23));
    let sample = Once<(i32, i32)> { value: p, available: true };
    let item = first(sample);
    var score = match item { case Some(pair) => pair.0, case None => 0 };
    let cursor = Once<(i32, i32)> { value: p, available: true };
    for pair in cursor { score = score + pair.1; }
    free(p as rawptr);
    return score;
}
]])
function(run)
    execute_process(COMMAND ${ARGV} COMMAND_ERROR_IS_FATAL ANY)
endfunction()
run("${COMPILER}" "${WORK}/cursor.vyx" --emit=vyi -o "${WORK}/cursor.vyi")
run("${COMPILER}" "${WORK}/cursor.vyx" --emit=obj -o "${WORK}/cursor.o")
run("${COMPILER}" "${WORK}/client.vyx" --interface "${WORK}/cursor.vyi" --emit=obj -o "${WORK}/client.o")
run("${CLANG}" "${WORK}/client.o" "${WORK}/cursor.o" -o "${WORK}/example${EXE}")
execute_process(COMMAND "${WORK}/example${EXE}" RESULT_VARIABLE result)
if(NOT result STREQUAL "42")
    message(FATAL_ERROR "Cross-module iterator returned ${result}, expected 42")
endif()

function(reject text diagnostic)
    file(WRITE "${WORK}/invalid.vyx" "${text}")
    execute_process(COMMAND "${COMPILER}" "${WORK}/invalid.vyx" --emit=mlir OUTPUT_QUIET
        RESULT_VARIABLE result ERROR_VARIABLE error)
    if(result STREQUAL "0" OR NOT error MATCHES "${diagnostic}")
        message(FATAL_ERROR "Expected ${diagnostic}, got ${result}: ${error}")
    endif()
endfunction()
reject([[struct Bad {}
impl Iterator for Bad { type Item = i32; fn next(&self) -> Option<i32> { return None; } }
]] "trait method signature mismatch")
reject([[struct Bad {}
impl Iterator for Bad { type Item = i32; fn next(&mut self) -> Option<bool> { return None; } }
]] "trait method signature mismatch")
reject([[struct Bad {}
impl Iterator for Bad { fn next(&mut self) -> Option<i32> { return None; } }
]] "missing required trait member")
set(borrowing_cursor [[struct Lending { value: i32, done: bool }
impl Iterator for Lending {
    type Item = &i32;
    fn next(&mut self) -> Option<&i32> {
        if (self.done) { return None; }
        self.done = true;
        return Some(&self.value);
    }
}
]])
file(WRITE "${WORK}/borrow.vyx" "${borrowing_cursor}" [[fn main() -> i32 {
    var sum = 0;
    for item in Lending { value: 42, done: false } { sum = sum + *item; }
    return sum;
}
]])
run("${COMPILER}" "${WORK}/borrow.vyx" --emit=exe -o "${WORK}/borrow${EXE}")
execute_process(COMMAND "${WORK}/borrow${EXE}" RESULT_VARIABLE result)
if(NOT result STREQUAL "42")
    message(FATAL_ERROR "Borrowed iterator item returned ${result}, expected 42")
endif()
reject("${borrowing_cursor}
fn escape(fallback: &i32) -> &i32 {
    for item in Lending { value: 42, done: false } { return item; }
    return fallback;
}" "borrow outlives its owner")
file(WRITE "${WORK}/local.vyx" [[trait Iterator { fn value(&self) -> i32; }
struct Local {}
impl Iterator for Local { fn value(&self) -> i32 { return 42; } }
fn main() -> i32 { return Local {}.value(); }
]])
run("${COMPILER}" "${WORK}/local.vyx" --emit=mlir -o "${WORK}/local.mlir")

file(WRITE "${WORK}/bound.vyx" [[struct Cursor { ready: bool }
impl Cursor {
    fn iter(&self) -> Cursor { return Cursor { ready: false }; }
    fn next(&mut self) -> i32 { return 7; }
}
impl Iterator for Cursor {
    type Item = i32;
    fn next(&mut self) -> Option<i32> {
        if (!self.ready) { return None; }
        self.ready = false;
        return Some(42);
    }
}
fn first<I>(cursor: I, fallback: I::Item) -> I::Item where I: Iterator {
    for value in cursor { return value; }
    return fallback;
}
fn main() -> i32 {
    for value in Cursor { ready: true } {
        if (value != 42) { return 1; }
        return first(Cursor { ready: true }, 0);
    }
    return 2;
}
]])
run("${COMPILER}" "${WORK}/bound.vyx" --emit=exe -o "${WORK}/bound${EXE}")
execute_process(COMMAND "${WORK}/bound${EXE}" RESULT_VARIABLE result)
if(NOT result STREQUAL "42")
    message(FATAL_ERROR "Generic for-in failed to use the constrained iterator (got ${result})")
endif()
