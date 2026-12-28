get_filename_component(compiler_name "${COMPILER}" NAME_WE)
set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/${compiler_name}")
file(MAKE_DIRECTORY "${work}")
set(exe "${work}/native")
if(CMAKE_HOST_WIN32)
    set(exe "${exe}.exe")
endif()
execute_process(COMMAND "${COMPILER}" "${SOURCE}/native.vyx" --emit=exe -o "${exe}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status OUTPUT_VARIABLE stdout)
if(NOT status STREQUAL "42" OR NOT stdout STREQUAL "AB")
    message(FATAL_ERROR "native.vyx returned ${status} and printed '${stdout}', expected 42 and AB")
endif()

function(reject program error)
    set(path "${work}/invalid.vyx")
    file(WRITE "${path}" "${program}\n")
    execute_process(COMMAND "${COMPILER}" "${path}" RESULT_VARIABLE status
                    ERROR_VARIABLE diagnostic OUTPUT_VARIABLE ir)
    if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "${error}" OR NOT ir STREQUAL "")
        message(FATAL_ERROR "expected rejection matching '${error}', got ${status}: ${diagnostic}")
    endif()
endfunction()
reject([[fn f() -> i32 {
    let x = 1;
    let x = 2;
    return x;
}]] [[invalid.vyx:3:9: error\[E0201\]: duplicate local 'x'.*invalid.vyx:2:9: note: previous declaration]])
reject("fn f(x:i32,x:i32)->i32{return x;}" [[invalid.vyx:1:12: error\[E0201\]: duplicate parameter]])
reject("fn f()->i32{return 1}" [[error\[E0101\]: expected ;]])
file(WRITE "${work}/first.vyx" "module checks;\nfn helper() -> i32 { return 1; }\n")
file(WRITE "${work}/second.vyx" "module checks;\n\nfn helper() -> i32 { return 2; }\n")
execute_process(COMMAND "${COMPILER}" "${work}/first.vyx" "${work}/second.vyx"
    RESULT_VARIABLE status ERROR_VARIABLE diagnostic)
if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "second.vyx:3:[0-9]+: error\\[E0202\\]"
   OR NOT diagnostic MATCHES "first.vyx:2:[0-9]+: note: previous declaration"
   OR NOT diagnostic MATCHES "help: give the overload distinct parameters")
    message(FATAL_ERROR "Unexpected cross-file overload diagnostic: ${diagnostic}")
endif()
reject("fn f() -> i32 { let x: i32 = 1; x = 2; return x; }" "assignment requires var")
reject("fn f() -> i32 { if (1) { return 1; } return 0; }" "expected bool, found i32")
reject("fn f(n: i32) -> i32 { if (n == 0) { return 1; } }" "missing return")
reject("fn f() -> i32 { return missing(); }" "unknown function")
reject("fn f(x: i32) -> i32 { return f(); }" "wrong argument count")
reject([[fn f(a: i32, ...) -> i32 { return a; }]] "C varargs are only allowed in extern C declarations")
reject([[fn f(p: *u16) -> u16 { return ptr_atomic_load(p); }]] "atomic storage requires a pointer to a 32-bit or 64-bit integer")
reject([[fn f(p: *usize) -> void { ptr_atomic_load(p, "release"); }]] "atomic load cannot use release")
reject([[fn f(p: *i64) -> void { ptr_atomic_store(p, 0, "acq_rel"); }]] "atomic store cannot use acquire")
reject([[fn f() -> void { ptr_atomic_fence("relaxed"); }]] "atomic fence cannot use relaxed")
reject([[fn f() -> void { ptr_atomic_fence("mystery"); }]] "unknown atomic memory order")
reject([[fn f(p: *i32, order: &str) -> void { ptr_atomic_load(p, order); }]] "atomic memory order must be a string literal")
reject([[fn f(p: *i32) -> void { ptr_atomic_compare_exchange(p, 0, 1, "release", "acquire"); }]] "invalid compare-exchange failure order")
reject([[fn f(p: *i32) -> void { ptr_atomic_compare_exchange(p, 0, 1, "seq_cst", "release"); }]] "invalid compare-exchange failure order")
reject([[fn f(p: **i32) -> void { ptr_atomic_fetch_add(p, 1); }]] "atomic fetch_add requires integer storage")
reject([[fn pick(x: *i32) -> void {} fn pick(x: *i64) -> void {} fn f() -> void { pick(null); }]] "ambiguous")
reject([[fn pick(x: *i32) -> void {} fn pick(x: i32) -> void {} fn f(x: rawptr) -> void { pick(x); }]] "no matching overload")
reject([[extern "C" { fn f(...) -> i32; }]] "requires a fixed parameter")
reject([[extern "C" { fn f(a: i32, ...) -> i32; }
    fn main() -> i32 { return f(0, String::new()); }]] "unsupported variadic C argument")
reject([[fn main() -> i32 {
    extern_data::<i32>("external_value");
    extern_data::<i64>("external_value");
    return 0;
}]] "conflicting types for C data symbol")
reject("fn f() -> i32 { /* unclosed" "unterminated comment")

reject("extern \"C\" fn f() -> i32;" "expected")
reject("extern \"C\" { fn f() -> i32 { return 0; } }" "expected")
reject("extern \"C\" { fn f() -> i32; fn f(x: i32) -> i32; }" "duplicate declaration")
reject("extern \"C\" { fn f() -> i32;" "expected")
reject("extern \"C\" { let x: i32 = 1; }" "expected")
reject([[export "Rust" { fn f() -> i32 { return 0; } }]] "expected C export ABI")
reject([[export "C" { fn f() -> i32; }]] "expected \\{")
reject([[export fn identity<T>(x: T) -> T { return x; }]] "C exports require closed signatures")
reject([[export fn bad() -> String { return String::new(); }]] "unsupported C export result")
reject([[export fn bad(x: &i32) -> i32 { return *x; }]] "unsupported C export parameter")
reject([[export fn clash(x: i32) -> i32 { return x; }
export fn clash(x: u32) -> u32 { return x; }]] "duplicate C export symbol")
reject([[module conflict; export fn clash() -> i32 { return 0; }
extern "C" { fn clash() -> i32; }]] "C export conflicts with existing native linkage")
reject([[struct Plain { n: i32 } extern "C" { fn f(x: Plain) -> void; }]] "require a concrete repr\\(C\\) struct")
reject([[@[packed(1)] struct Packed { n: i32 } export fn f(x: Packed) -> Packed { return x; }]] "require a concrete repr\\(C\\) struct")
reject([[@[repr(C)] struct Owner { data: String }
export fn f(x: Owner) -> Owner { return x; }]] "require trivial fields")
reject([[@[repr(C)] struct Resource { n: i32 }
extern "C" { fn f(x: Resource) -> void; } impl Resource { fn drop(&mut self) -> void {} }]] "require trivial fields")
reject([[struct Inner { n: i32 } @[repr(C)] struct Outer { inner: Inner }
extern "C" { fn f() -> Outer; }]] "require a concrete repr\\(C\\) struct")

execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_RUNTIME=missing-runtime-for-string-test"
                "${COMPILER}" "${SOURCE}/ownership.vyx" --emit=exe -o "${exe}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "ownership.vyx returned ${status}")
endif()
reject("fn f() -> str { return \"x\"; }" "bare str is unsized")
reject("fn f(x: String) -> String { let y: String = x; return x; }" "moved")
reject("fn f(x: String) -> &str { return &x; }" "outlives")
reject("fn f(x: String) -> String { let a: &str = &x; let y: String = x; str_len(a); return y; }" "borrowed")
reject("fn f() -> i32 { var x: String = String::from(\"x\"); let a: &str = &x; str_make_ascii_uppercase(&mut x); return str_len(a); }" "borrowed")
reject("fn f(x: String) -> i32 { str_make_ascii_uppercase(&mut x); return 0; }" "requires var")
reject("fn f(v: &str) -> i32 { return str_make_ascii_uppercase(v); }" "exclusive")
reject("fn f(x: String) -> i32 { if (true) { let y: String = x; } return str_len(&x); }" "moved")
reject("fn f(x: String) -> i32 { while (true) { let y: String = x; } return 0; }" "backedge")
reject("fn bad(x: String, n:i32) -> void { while(n>0){ let y=x; continue; } }" "loop changes ownership across backedge")
reject("fn bad(a: &i32) -> i32 { var pair=(1,a); pair.1=&pair.0; return *pair.1; }" "cannot store a borrow into its own aggregate")
reject("fn bad(x:i32, p: *&i32) -> void { ptr_write(p,&x); }" "raw storage requires static borrows")
reject("fn f() -> i32 { var v: &str = \"a\"; { let x: String = String::from(\"x\"); v = &x; } return str_len(v); }" "outlives")
reject("fn id(x: &str) -> &str { return x; } fn f(x: String) -> &str { return id(&x); }" "outlives")
reject([[fn bad() -> i32 { var text = String::new(); let view = &text; { text.push('!'); } return str_len(view); }]] "borrow")
reject("fn f(x: i32) -> &i32 { return &x; }" "outlives")
reject("fn f(x: &i32) -> i32 { *x = 9; return 0; }" "exclusive")
reject("fn f() -> i32 { var x: i32 = 0; let r: &mut i32 = &mut x; let a: i32 = x; return *r + a; }" "exclusively borrowed")
reject("fn f(x: &mut str) -> i32 { let r: &mut str = x; return str_len(x); }" "moved")
reject([[struct V<'a> { text: &'a str, n: i32 }
fn f() -> i32 { var v = V { text: "ok", n: 42 }; let r = &mut v; let copy = v; r.n = 0; return copy.n; }]] "exclusively borrowed")
reject([[struct V<'a> { number: &'a mut i32, n: i32 }
fn f() -> i32 { var n = 1; let v = V { number: &mut n, n: 42 }; let r = &v; let moved = v; return r.n; }]] "owner is borrowed")
reject("fn g(a: &mut i32, b: &i32) -> i32 { return *b; } fn f(x: &mut i32) -> i32 { return g(x, x); }" "borrow")
reject("fn g(a: &str, b: String) -> i32 { return 0; } fn f(x: String) -> i32 { return g(&x, x); }" "borrow")

string(ASCII 192 175 invalid_utf8)
reject("fn f() -> &str { return \"${invalid_utf8}\"; }" "invalid UTF-8")

reject("fn f<'a, 'b>(a: &'a str, b: &'b str) -> &'a str { return b; }" "violates declared lifetime")
reject("fn f(a: &str, b: &str) -> &str { return a; }" "ambiguous return lifetime")
reject("fn f(a: &'a str) -> i32 { return 0; }" "undeclared lifetime")
reject("fn f<'a, 'a>() -> i32 { return 0; }" "duplicate lifetime")
reject("fn f(a: &str) -> &'static str { return a; }" "violates declared lifetime")
reject("fn g(a: &'static str) -> i32 { return 0; } fn f(x: String) -> i32 { return g(&x); }" "requires a static borrow")
reject("fn g<'a>(a: &'a str, b: &'a str) -> &'a str { return a; } fn f(a: &str, b: String) -> &str { return g(a, &b); }" "outlives")

execute_process(COMMAND "${COMPILER}" "${SOURCE}/generics.vyx" --emit=exe -o "${exe}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "generics.vyx returned ${status}")
endif()
execute_process(COMMAND "${COMPILER}" "${SOURCE}/generics.vyx"
                OUTPUT_VARIABLE module COMMAND_ERROR_IS_FATAL ANY)
string(REGEX MATCHALL "func.func @_Z8identityI[^ (]+" instances "${module}")
list(LENGTH instances count)
if(NOT count EQUAL 3 OR module MATCHES "@_Z6unusedI")
    message(FATAL_ERROR "expected one identity definition for each of i32, bool and String")
endif()
reject("fn id<T>(x: T) -> T { return x; } fn f(x: String) -> String { id(x); return x; }" "moved")
reject("fn twice<T>(x: T) -> T { let y: T = x; return x; } fn f(s: String) -> String { return twice(s); }" "moved")
reject("fn g<T>(a: T, b: T) -> T { return a; } fn f() -> i32 { return g(1, false); }" "expected i32")
reject("fn g<T>() -> i32 { return 1; } fn f() -> i32 { return g(); }" "cannot infer type argument")
reject("fn g<T>(x: T) -> T { return x; } fn f() -> i32 { return g::<i32, i32>(1); }" "wrong type argument count")
reject("fn g<T, T>() -> i32 { return 1; }" "duplicate type parameter")
reject("extern \"C\" { fn g<T>(a: T) -> T; }" "generic C")
reject("fn pick<'a,T>(a: &'a T) -> &'a T { return a; } fn f(s: String) -> &str { return pick(&s); }" "outlives")

function(run_example filename)
    execute_process(COMMAND "${COMPILER}" "${SOURCE}/${filename}.vyx" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${exe}" ${ARGN} RESULT_VARIABLE status)
    if(NOT status STREQUAL "42")
        message(FATAL_ERROR "${filename} returned ${status}, expected 42")
    endif()
endfunction()
run_example(loops)
reject([[fn bad() -> void { break; }]] "enclosing loop")
reject([[fn bad() -> void { 'a: while (true) { continue 'b; } }]] "matching label")
reject([[fn bad() -> void { 'a: while (true) { 'a: for (;;) { break; } } }]] "duplicate active")
reject([[fn bad() -> void { for (var i = 0; i; i = i + 1) {} }]] "expected bool, found i32")
reject([[fn bad(s: String) -> void { for (;;) { let gone = s; continue; } }]] "backedge")
reject([[fn bad() -> void { var x = 0; for (;; x = true) { break; } }]] "expected i32, found bool")
reject([[fn bad(s: String, flag: bool) -> String { while (flag) { let gone = s; break; } return s; }]] "moved")
reject([[fn bad() -> i32 { for (var i = 0; i < 1; i = i + 1) {} return i; }]] "unknown value")
reject([[struct Counter {} impl Counter { fn next(&mut self) -> i32 { return 1; } }
fn bad(c: Counter) -> void { for item in c {} }]] "iterator next")
reject([[fn bad() -> void { var a = [1, 2]; for v in &a { *v = 1; } }]] "exclusive")
run_example(bindings)
reject("fn f() -> i32 { let x = 1; x = 2; return x; }" "assignment requires var")
reject("fn f() -> i32 { let x = 1; let r = &mut x; return *r; }" "requires var")
reject("fn f() -> i32 { var flag = true; flag = 2; return 0; }" "expected bool, found i32")
reject("fn f(x: &String) -> String { return *x; }" "borrowed place")
reject("fn f(x: &String, y: String) -> i32 { *x = y; return 0; }" "exclusive")
run_example(constants)
reject("const A = B; const B = A;" "cyclic constant")
reject("const A = 1 / 0;" "division by zero")
reject("const A = 2147483647 + 1;" "constant overflow")
reject("const A = (-2147483647 - 1) / -1;" "constant overflow")
reject("const A: bool = 1;" "expected bool, found i32")
reject("static_assert(2 == 3);" "static assertion failed")
reject("fn f(x: i32) -> i32 { static_assert(x > 0); return x; }" "compile-time constant")
reject("const N = -1; fn f(a: [i32; N]) -> i32 { return 0; }" "negative array length")
reject("fn f(a: [i32; 2]) -> i32 { return a[2]; }" "out of bounds")
reject("fn f() -> [i32; 1] { return [1, 2]; }" "length mismatch")
reject("const N = 3; fn f(N: i32) -> i32 { static_assert(N == 3); return 0; }" "compile-time constant")

run_example(scalars)
run_example(borrowed_arithmetic)
reject("fn bad(a: &i32, b: &i64) -> bool { return a + b; }" "expected bool")
reject("fn bad(a: i32, b: &bool) -> i32 { return a + b; }" "expected i32")
reject("fn bad(a: i32, b: &i32) -> i32 { return a & b; }" "expected i32")
reject("fn bad(a: i32, b: *i32) -> i32 { return a + b; }" "expected i32")
reject("fn f() -> i8 { return -129; }" "out of range")
reject("fn f() -> u8 { return -1; }" "negative unsigned|implicit integer conversion")
reject("fn f() -> i64 { return 9223372036854775808; }" "out of range")
reject("fn f() -> u64 { return 18446744073709551616; }" "out of range")
reject("fn f(x: void) -> void { return; }" "void parameter")
reject("fn f() -> void { return 1; }" "void return")
reject("fn f() -> i32 { return; }" "missing return value")
reject("fn noop() -> void {} fn f() -> void { let x = noop(); }" "void binding")
reject("fn noop() -> void {} fn consume<T>(x: T) -> void {} fn f() -> void { consume(noop()); }" "void parameter")
reject("fn f(dst: &mut u8) -> void { *dst = 256; }" "out of range")
reject("const N: u64 = 18446744073709551615 + 1;" "constant overflow")
reject("const N: i64 = -9223372036854775808 / -1;" "constant overflow")
reject("const N: u8 = 0 - 1;" "constant overflow")
reject("const N: i8 = 64 * 2;" "constant overflow")
reject("const N: f32 = 1e39;" "floating literal out of range")
reject("fn f() -> f64 { return 1e309; }" "floating literal out of range")

run_example(literals)
reject("fn f() -> u8 { return 0x100; }" "out of range")
reject("const A = 0x10000000000000000;" "out of range")
reject("const A = 0b102;" "invalid digit")
reject("const A = 0x;" "expected digits")
reject("const A = 0o8;" "invalid digit")
reject("const A = 9u7;" "invalid numeric suffix")
reject("const A = 1.5u16;" "integer suffix")
reject("fn f() -> u8 { return 256u16; }" "implicit integer conversion")
reject("fn f() -> u8 { return \"text\" as u8; }" "invalid scalar cast")
reject("const A = 55296u32 as char;" "invalid scalar cast")

run_example(interpolation)
reject([=[fn f(x: i32) -> &'static str { return "x=${x}"; }]=] "expected shared str borrow")
reject([=[fn f() -> String { return "${}"; }]=] "empty string interpolation")
reject([=[fn f(a: rawptr) -> String { return "${a}"; }]=] "unsupported interpolation type")
run_example(string)
reject([=[fn f() -> void { let s = String::new(); s.push('x'); }]=] "requires var")
reject([=[fn f() -> void { var s = String::new(); s.push_str(s.as_str()); }]=] "borrow")
reject([=[fn f() -> i32 { var s = String::new(); let view = s.as_str(); s.push('x'); return str_len(view); }]=] "borrow")
reject([=[fn f() -> void { var s = String::new(); let moved = s; s.push('x'); }]=] "moved")
run_example(aggregates)
reject("fn f() -> (i32,) { return (1); }" "tuple type mismatch")
reject("fn f(x: (i32, bool)) -> i32 { return x.2; }" "position out of bounds")
reject("fn f() -> void { let a = [1, 2]; a[0] = 42; }" "assignment requires var")
reject("fn f() -> String { let p = (String::new(), 1); let s = p.0; return p.0; }" "moved")
reject("fn f(c: bool) -> (String,) { let p = (String::new(),); if (c) { let s = p.0; } return p; }" "moved")
reject("fn f() -> (&str,) { let s = String::new(); return (&s,); }" "outlives")

reject([=[fn f() -> void { var p = (String::new(), ""); p.1 = &p.0; }]=] "its own aggregate")
reject("fn f() -> i32 { var a = [1, 2]; let r = &a[0]; a[0] = 9; return *r; }" "borrow")
reject("fn f(a: [u8; 4], n: bool) -> u8 { return a[n]; }" "requires an integer")
set(bounds_src "${work}/bounds.vyx")
file(WRITE "${bounds_src}" "fn f(i: i64) -> i32 { let a = [42]; return a[i]; } fn main() -> i32 { return f(-1); }")
execute_process(COMMAND "${COMPILER}" "${bounds_src}" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE bounds_status)
if(bounds_status STREQUAL "0" OR bounds_status STREQUAL "42")
    message(FATAL_ERROR "dynamic array index failed to trap")
endif()
# One executable checks both the borrowed view and owned String paths. Use
# argc so the failing index and the selected operation are runtime values.
file(WRITE "${bounds_src}" [=[
fn main(argc: i32, argv: rawptr) -> i32 {
    let s = String::from("界a");
    let i = argc as usize;
    if (i == 1) { let a = s[i..]; }
    if (i == 2) { let b = s.as_str()[..i]; }
    if (i == 3) { let c = s[i]; }
    if (i == 4) { let d = s.as_str()[i]; }
    if (i == 5) { let e = s.slice(0, i); }
    if (i == 6) { let f = s.slice(i - 3, 0); }
    return 42;
}
]=])
execute_process(COMMAND "${COMPILER}" "${bounds_src}" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
set(text_args)
foreach(index RANGE 1 6)
    execute_process(COMMAND "${exe}" ${text_args} RESULT_VARIABLE bounds_status)
    if(bounds_status STREQUAL "0" OR bounds_status STREQUAL "42")
        message(FATAL_ERROR "invalid string access ${index} failed to trap")
    endif()
    list(APPEND text_args x)
endforeach()
reject("fn f() -> i32 { var s = String::from(\"abc\"); let a = (&s,); let r = &a; let b = *r; s = String::new(); return str_len(b.0); }" "borrow")
reject("fn bad(p: &mut (&str,)) -> void { let s = String::new(); *p = (&s,); }" "outlives")
reject("fn wrong<'a,'b>(p: (&'a str, &'b str)) -> &'a str { return p.1; }" "violates declared lifetime")
reject("fn wrong<'a,'b>(a: &'a str, b: &'b str) -> (&'a str, &'b str) { return (b, a); }" "violates declared lifetime")
reject([=[fn g<'a>(p: (&'a str, &'static str)) -> i32 { return 1; } fn f(s: String) -> i32 { return g(("ok", &s)); }]=] "static borrow")
run_example(callables)
reject("type A = B; type B = A;" "cyclic type alias")
reject("@[align(3)] struct Bad { x: u8 }" "alignment must be a power of two")
reject("@[packed] struct P { x: u8, y: i32 } fn bad(p: &P) -> &i32 { return &p.y; }" "cannot borrow an unaligned packed field")
reject("type Invalid = cfn(String) -> i32; fn f(x: Invalid) -> void {}" "unsupported C callback parameter")
reject([[extern "C" { fn wrong(x: vector<f64,4>) -> void; }]] "C SIMD requires")
reject([[type Invalid = cfn(vector<i32,4>) -> void; fn f(x: Invalid) -> void {}]] "C SIMD requires")
reject([[struct Plain { value: i32 } type Invalid = cfn() -> Plain;]] "require a concrete repr\\(C\\) struct")
reject([[@[repr(C)] struct Empty {} type Invalid = cfn(Empty) -> void;]] "require at least one field")
reject([[@[repr(C)] struct Owned { data: String } type Invalid = cfn(Owned) -> void;]] "require trivial fields")
reject([[@[repr(C)] struct Borrowed { data: &'static str } type Invalid = cfn(Borrowed) -> void;]] "require trivial fields")
reject([[@[repr(C)] struct Resource { value: i32 } type Invalid = cfn() -> Resource;
impl Resource { fn drop(&mut self) -> void {} }]] "require trivial fields")
reject("fn f(x: i32) -> i32 { return x; } fn g() -> cfn(i64) -> i32 { return f; }" "function signature mismatch")
reject("fn g(n: i32) -> cfn(i32) -> i32 { return [n](x: i32) -> i32 { return n + x; }; }" "C callback lambda cannot capture")
reject("fn g(n: i32) -> cfn(i32) -> i32 { return [](x) { return n + x; }; }" "unknown value")
reject("fn g() -> cfn(i32) -> i32 { return []() { return 1; }; }" "function signature mismatch")
reject("fn g() -> cfn(i32) -> i32 { return [](x: i64) { return x as i32; }; }" "function signature mismatch")
reject("fn g() -> cfn(i32) -> i32 { return [](x) -> i64 { return x as i64; }; }" "function signature mismatch")
reject("fn f() -> void { let x = 1; let parts = c_callback::<cfn(rawptr) -> i32>([&x]() { *x }); }" "c_callback requires static borrows")
reject("fn f() -> void { let parts = c_callback::<cfn(i32) -> i32>([](n) { n }); }" "userdata parameter must be rawptr")
reject("fn f() -> void { let parts = c_callback::<cfn(rawptr) -> i32, 1>([]() { 42 }); }" "userdata index out of bounds")
reject("fn f() -> void { let step: fn() -> i32 = []() { 42 }; let parts = c_callback::<cfn(rawptr) -> i32>(step); step(); }" "moved")
file(WRITE "${work}/c_lambda_pruning.vyx" [[
module c_lambda_pruning;
extern "C" { fn unused_foreign(n: i32) -> i32; }
fn unused_callback() -> cfn(i32) -> i32 { return [](n) { unused_foreign(n) }; }
fn main() -> i32 {
    let live: cfn(i32) -> i32 = [](n) { n + 2 };
    return live(40);
}
]])
execute_process(COMMAND "${COMPILER}" "${work}/c_lambda_pruning.vyx" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "c_lambda_pruning.vyx returned ${status}, expected 42")
endif()
reject("fn f(x: bool) -> i32 { return 1; } fn g() -> fn(i32) -> i32 { return f; }" "function signature mismatch")
reject("fn save(f: fn<'static>() -> i32) -> void {} fn f(n: i32) -> void { let store = save; store([&n](){ *n; }); }" "static borrow")
reject("fn save(f: fn<'static>() -> i32) -> void {} fn bad() -> fn(fn() -> i32) -> void { return save; }" "function signature mismatch")
run_example(closures)
run_example(consuming_closures)
run_example(borrowed_callables)
run_example(callback_inference)
reject("fn pick(f:fn(i32)->i32)->i32 { f(40) } fn pick(f:fn(f64)->f64)->i32 { f(40.0) as i32 } fn bad()->i32 { pick([](x){ x+2 }) }" "ambiguous overload")
reject("fn pick(f:fn(i32)->i32)->i32 { f(40) } fn pick(x:i32)->i32 { x } fn bad()->i32 { pick([](x,y){ x+y }) }" "no matching overload")
reject("fn pick(f:cfn(i32)->i32)->i32 { f(40) } fn pick(x:i32)->i32 { x } fn bad()->i32 { let y=2; pick([y](x){ x+y }) }" "no matching overload")
reject("fn pick(f:cfn(i32)->i32)->i32 { f(40) } fn pick(x:i32)->i32 { x } fn bad()->i32 { let g=[](x:i32){ x+2 }; pick(g) }" "no matching overload")
reject("fn map<T,R>(x:T,f:cfn(T)->R)->R { f(x) } fn bad()->i32 { let y=2; let n=map(40,[y](x){ x+y }); n }" "C callback lambda cannot capture")
reject("fn map<T,R>(x:T,f:cfn(T)->R)->R { f(x) } fn bad()->void { let s=map(40,[](x){ String::new() }); }" "unsupported C callback result")
reject("fn map<T,R>(x:T,f:cfn(T)->R)->R { f(x) } fn bad()->void { let n=map(String::new(),[](x){ 42 }); }" "unsupported C callback parameter")
reject("struct P { n:i32 } fn map<T,R>(x:T,f:cfn(T)->R)->R { f(x) } fn bad()->i32 { let n=map(P{n:42},[](x){ x.n }); n }" "require a concrete repr\\(C\\) struct")
reject("fn map<T,R>(x:T, f:fn(T)->R)->R { f(x) } fn bad()->i32 { let y=map(42,[](x,z){ x }); y }" "function signature mismatch")
reject("fn map<T,R>(x:T, f:fn(T)->R)->R { f(x) } fn bad()->i32 { let s=String::from(\"xx\"); let y=map(40,[s](x){ x+str_len(&s) }); str_len(&s) }" "borrow of moved value")
reject("fn keep<T,R>(x:T, f:fn<'static>(T)->R)->R { f(x) } fn bad()->i32 { let y=2; let x=keep(40,[&y](v){ v+*y }); x }" "static borrow")
reject("fn f() -> &fn() -> i32 { let g = []() { 42 }; return &g; }" "outlives")
reject("fn f() -> fn() -> i32 { let g = []() { 42 }; return [&g]() { g() }; }" "outlives")
reject("fn f() -> i32 { var g = []() { 42 }; let r = &mut g; g(); r() }" "exclusively borrowed")
reject("fn f() -> i32 { let g = []() { 42 }; let h = [&g]() { g() }; let moved = g; h() }" "owner is borrowed")
reject("fn f() -> i32 { let g = []() { 42 }; let moved = (g); g() }" "call of moved function value")
reject("fn f(g: &fn() -> i32) -> fn() -> i32 { *g }" "cannot move owner")
reject("fn f(g: &fn() -> i32) -> void { *g = []() { 42 }; }" "write requires exclusive borrow")
reject("fn f(g: &fn(i32) -> i32) -> i32 { g(false) }" "expected i32, found bool")
reject([[struct Handler { f: fn(i32) -> i32 }
fn replace(cb: &mut fn(i32) -> i32) -> i32 { *cb = [](x) { x + 3 }; 40 }
fn bad(h: &mut Handler) -> i32 { h.f(replace(&mut h.f)) }]] "owner is borrowed in this expression")
reject([[struct Handler { f: fn(i32) -> i32 }
impl Handler {
    fn reset(&mut self) -> i32 { self.f = [](x) { x + 3 }; 40 }
    fn bad(&mut self) -> i32 { self.f(self.reset()) }
}]] "owner is borrowed in this expression")
reject([[struct Handler { f: fn(i32) -> i32 }
fn bad() -> i32 {
    var n = 40;
    let handler = Handler { f: [&mut n](x) { *n += 2; x + *n } };
    let h = &handler;
    h.f(n)
}]] "owner is exclusively borrowed")
reject("fn f() -> i32 { var x = 0; let g = [&mut x]() { *x += 1; }; let r = &g; let n = x; r(); n }" "exclusively borrowed")
run_example(implicit_returns)
reject("fn empty()->void {} fn f()->void { let g=[](b:bool){ if(b){empty();}else{2;} }; }" "void return")
reject("fn empty()->void {} fn f()->void { let g=[](b:bool){ if(b){2;}else{empty();} }; }" "missing return value")
reject("fn f() -> i32 { false; }" "expected i32")
reject("fn f(b: bool) -> i32 { if (b) { 1; } }" "missing return")
reject("fn f() -> i32 { var n = 0; n = 42; }" "missing return")
reject("fn one() -> i32 { return 1; } fn f(b: bool) -> i32 { while (b) { one(); } }" "missing return")
reject("fn f() -> &i32 { let item = 1; &item; }" "outlives")
reject("fn f() -> String { let s = String::new(); let moved = s; s; }" "moved")
reject("struct R {} impl R { fn old(own self) -> void {} }" "use self for a by-value receiver")
reject("fn f(s: String) -> String { return own s; }" "values move by default")
reject("const BAD = comptime { let x = 1; own x };" "values move by default")
reject("fn f(n: i32) -> void { let bad = [n, &n]() { return n; }; }" "duplicate closure capture")
reject("fn f(n: i32) -> void { let bad = [n](n: i32) { return n; }; }" "parameter shadows closure capture")
reject("fn f() -> void { let bad = [missing]() { return 1; }; }" "unknown closure capture")
reject("fn f() -> fn()->&i32 { let n = 1; return [n]() { return &n; }; }" "borrow outlives its owner")
reject("fn f(s: String) -> void { let bad = [own s]() { return 1; }; }" "omit own")
reject("fn f() -> void { let bad = [](n) { return n; }; }" "lambda parameter needs a type")
reject("fn f() -> void { let bad = fn[]() -> void {}; }" "expected")
reject("fn f() -> void { let bad = [](b: bool) { if (b) { return 1; } return false; }; }" "expected i32")
reject("fn f() -> void { let bad = [](b: bool) { if (b) { return 1; } }; }" "missing return")
reject([[struct Observer<'a> { src: &'a str }
impl<'a> Observer<'a> { fn drop(&mut self) -> void { str_len(self.src); } }
fn bad() -> void {
 var owner = String::new();
 let guard = Observer { src: &owner };
 let callback = [guard]() -> i32 { return 1; };
 owner = String::new();
}
]] "borrow")
reject("fn f() -> fn() -> i32 { let x = 1; return [&x]() -> i32 { return *x; }; }" "outlives")
reject("fn f() -> i32 { let x = 1; let g = []() -> i32 { return x; }; return g(); }" "unknown value")
reject("fn f() -> i32 { var x = 1; let g = [&mut x]() -> i32 { return *x; }; x = 2; return g(); }" "borrow")
reject("fn f(s: String) -> i32 { let g = [s]() -> i32 { return str_len(&s); }; return str_len(&s); }" "moved")
reject("fn f(s: String) -> fn() -> String { return [s]() -> String { return s; }; }" "move out of a closure capture")
reject("fn f(s: String) -> String { let take = [s]() { s }; take(); return take(); }" "moved function")
reject("fn f(g: &fn_once() -> i32) -> i32 { return g(); }" "fn_once through a borrow")
reject("struct Job { run:fn_once()->i32 } fn f(j:&Job)->i32 { return j.run(); }" "fn_once through a borrow")
reject("struct Job { run:fn_once()->i32 } fn f(j:Job)->i32 { j.run(); return j.run(); }" "moved")
reject("fn f(g:fn_once()->i32)->fn()->i32 { return g; }" "signature mismatch")
reject("fn f(g:fn_once(i32)->i32)->i32 { let n = 1 |> g(); return n |> g(); }" "moved function")
reject("type Static = &'static str; fn f(s: &str) -> Static { return s; }" "violates declared lifetime")
reject("fn f() -> fn() -> i32 { var x = 1; let g = [&mut x]() -> i32 { return *x; }; return g; }" "outlives")
reject("fn f() -> i32 { let n = 1; let g = [n]() -> i32 { return n; }; let h = g; return g(); }" "moved")

run_example(layout)
run_example(rtti)
reject([[fn f()->void {var info=typeof::<i32>();info.typeSize=100;}]] "type metadata is read-only")
run_example(pointers)
run_example(pointers second-slot)
run_example(pointer_loans)
run_example(pointer_loans second-slot)
run_example(shaped_data)
run_example(heap)
run_example(heap_owned)
reject("const A = sizeof::<void>();" "void has no object layout")
reject("const A = sizeof::<>();" "expected a type")
reject("const A = alignof::<3>();" "expected a type")
reject("fn f() -> void { data_zeros::<i32, i64>(); }" "expected >")
reject("fn f() -> void { extern_data::<i32...>(\"data\"); }" "expected >")
reject("fn f(a: *i32) -> *u32 { return a; }" "pointer target type mismatch")
reject("fn f(p: *void) -> i32 { return *p; }" "void pointer")
reject("fn f(p: rawptr, i: usize) -> i32 { return p[i]; }" "pointer indexing requires a typed pointer")
reject("fn f(p: *void, i: usize) -> void { p[i] = 1; }" "pointer indexing requires a sized element")
reject("fn f(p: *i32) -> i32 { return p[-1i32]; }" "negative|implicit integer conversion")
reject("fn f(p: *i32, i: usize) -> void { p[i] = true; }" "expected i32, found bool")
reject("fn f(p: *String, i: usize) -> String { return p[i]; }" "cannot move owner out")
reject("struct R { x: i32 } fn f(p: *R, i: usize) -> void { p[i].x = false; }" "expected i32, found bool")
reject("struct R { x: String } fn f(p: *R, i: usize) -> String { return p[i].x; }" "cannot move owner out of a borrowed field")
reject("struct R { x: i32 } fn f(p: *R, i: usize) -> i32 { return p[i].missing; }" "unknown struct field")
reject("struct R { cb: fn() -> i32 } fn f(p: *R, i: usize, n: i32) -> void { p[i].cb = [&n]() { *n }; }" "raw storage requires static borrows")
set(pointer_row [[
derive(Copy) struct R { x: i32 }
impl R {
    fn view(&self) -> &i32 { &self.x }
    fn view_mut(&mut self) -> &mut i32 { &mut self.x }
    fn set(&mut self, x: i32) -> void { self.x = x; }
}
struct Table { data: *R }
]])
reject("${pointer_row} fn f(p: *R, i: usize) -> &i32 { p[i].view() }" "borrow outlives its owner")
reject("${pointer_row} fn f() -> &i32 { let r=R{x:1}; let p=ptr_from_ref(&r); p[0].view() }" "borrow outlives its owner")
reject("${pointer_row} fn f(p: *R) -> i32 { let v=p[0].view(); p[0].set(1); *v }" "owner is borrowed")
reject("${pointer_row} fn f(p: *R, i: usize) -> i32 { let q=p; let v=p[i].view(); q[i].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p: *R, i: usize) -> i32 { let v=p[i].view_mut(); let w=p[i].view(); *v+*w }" "exclusively borrowed")
reject("${pointer_row} fn f(p: *R, i: usize) -> i32 { let v=p[i].view(); p[i]=R{x:1}; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p: *R, i: usize) -> i32 { let q=ptr_offset(p,i); let v=p[i].view(); q[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p: *R) -> i32 { let q=p as rawptr as *R; let v=p[0].view(); q[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(i:usize) -> i32 { var a=[R{x:0},R{x:1}]; let p=ptr_from_ref(&mut a[0]); let v=p[i].view(); a[i].x=0; *v }" "owner is borrowed")
reject("${pointer_row} fn f() -> i32 { let p=new::<R>(R{x:1}); let v=p[0].view(); delete(p); *v }" "owner is borrowed")
reject("${pointer_row} fn f(r:&R) -> i32 { let p=ptr_from_ref(r); let v=p[0].view_mut(); *v }" "exclusive source borrow")
reject("${pointer_row} fn f(r:&'static R) -> i32 { let p=ptr_from_ref(r); let v=p[0].view_mut(); *v }" "exclusive source borrow")
reject("${pointer_row} fn f(r:&R, b:bool) -> &i32 { let p=if (b) {ptr_from_ref(r)} else {new::<R>(R{x:0})}; p[0].view() }" "borrow outlives its owner")
reject("${pointer_row} fn f(p:*R) -> i32 { let t=Table{data:p}; let q=ptr_from_ref(&t); let v=q[0].data[1].view(); p[1].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R, i:usize) -> i32 { let table=[p,p]; let v=table[i][0].view(); p[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R, b:bool) -> i32 { var t=Table{data:ptr_offset(p,1)}; if (b) {t.data=p;} let v=t.data[0].view(); p[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var t=Table{data:ptr_offset(p,1)}; let r=&mut t; r.data=p; let v=t.data[0].view(); p[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var t=Table{data:ptr_offset(p,1)}; let q=ptr_from_ref(&mut t); q[0].data=p; let v=t.data[0].view(); p[0].x=1; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var q=p; let pp=ptr_from_ref(&mut q); let r=ptr_read(pp); let v=r[1].view(); p[1].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(r:&mut R) -> i32 { let p=ptr_from_ref(&mut r.x); let v=&mut p[0]; r.x=1; *v }" "field is borrowed")
reject("${pointer_row} fn f(p:*R, b:bool) -> i32 { var q=p; if (b) { q=ptr_offset(p,1); } let v=q[0].view(); p[1].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R, b:bool) -> i32 { let q=if (b) {p} else {ptr_offset(p,1)}; let v=q[0].view(); p[1].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var q=p; var j=0; while(j<1) { q=ptr_offset(p,1); j+=1; } let v=q[0].view(); p[1].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var q=p; var j=0; while(j<2) { q=ptr_offset(q,1); j+=1; continue; } let v=q[0].view(); p[2].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var t=Table{data:p}; var j=0; while(j<2) { t.data=ptr_offset(t.data,1); j+=1; } let v=t.data[0].view(); p[2].x=2; *v }" "owner is borrowed")
reject("${pointer_row} fn f(p:*R) -> i32 { var q=p; {var item=R{x:1}; q=ptr_from_ref(&mut item);} {let v=q[0].view(); *v} }" "pointer outlives its owner")
reject("${pointer_row} fn f(p:*R) -> i32 { let v=&mut p[0].x; let w=p[0].view_mut(); *v+*w }" "owner is borrowed")
reject("fn f(p:*i32) -> &i32 { &p[0] }" "borrow outlives its owner")
reject("fn f(p:*i32) -> i32 { let r=&p[0]; *p=1; *r }" "owner is borrowed")
reject("fn f(p:*i32) -> i32 { let r=&p[1]; ptr_write(ptr_offset(p,1),2); *r }" "owner is borrowed")
reject("fn f() -> i32 { var x=1; let r=&x; var i=0; while(i<2){ i+=*r; x=3; } i }" "owner is borrowed")
reject("fn f(b:bool) -> i32 { var x=1; let r=&x; if(b){x=2;} return *r; }" "owner is borrowed")
reject("fn f(n:i32) -> i32 { var x=1; let r=&x; var i=0; while(i<n){ i+=*r; x=3; continue; } i }" "owner is borrowed")
reject("fn f(b:bool) -> i32 { var x=1; var y=2; var r=&x; x=3; if(b){r=&y;} *r }" "owner is borrowed")
reject("fn f() -> i32 { var v=[1,2]; for x in &v { v[1]=3; break; } v[1] }" "owner is borrowed")
reject("fn f() -> i32 { var v=[1,2]; for x in &mut v { v[1]=3; } v[1] }" "owner is borrowed")
reject("fn f() -> i32 { var v=[1,2]; for x in &mut v { return v[1]; } v[1] }" "owner is exclusively borrowed")
reject("fn f() -> i32 { var v=[1,2]; for x in &v { while(true){ v[1]=3; break; } break; } v[1] }" "owner is borrowed")

# Every semantic output checks the original CFG, including dead arms at -O2.
file(WRITE "${work}/loan.vyx" "fn f() -> i32 { var x=1; let view=&x; if(false){ x=2; } return *view; }\n")
foreach(format IN ITEMS mir mlir obj effects)
    set(output "${work}/loan.${format}")
    file(WRITE "${output}" "untouched")
    execute_process(COMMAND "${COMPILER}" "${work}/loan.vyx" -O2 "--emit=${format}" -o "${output}"
                    RESULT_VARIABLE result ERROR_VARIABLE diagnostic)
    file(READ "${output}" contents)
    if(NOT result STREQUAL "1" OR NOT diagnostic MATCHES "E0403.*owner is borrowed" OR NOT contents STREQUAL "untouched")
        message(FATAL_ERROR "borrow pass failed for ${format}: ${diagnostic}")
    endif()
endforeach()
reject("fn f(x: Matrix<f32,2,2>) -> void {}" "unknown type")
reject("fn f(x: matrix<f32,2,2>) -> void { reshape::<vector<f32,5>>(x); }" "same number of elements")
reject("fn f(x: vector<i32,4>) -> void { reshape::<matrix<f32,2,2>>(x); }" "same element type")
reject("fn f() -> void { data_zeros::<i32>(); }" "expected vector, matrix or tensor")
reject("fn f() -> void { sqrt(1); }" "floating-point scalar")
reject("struct A<T,const D:usize...>{v:tensor<T,D...>} fn f(x:A<i32,2,f32>)->void{}" "constant dimension")
reject("struct A<T,const D:usize...>{v:tensor<T,D...>} fn f(x:A<i32>)->void{}" "at least one dimension")
reject("struct A<T,const D:usize...>{v:tensor<T,D...>} fn f(x:A<i32,3,0>)->void{}" "positive")
reject("fn f(p: rawptr) -> void { delete(p); }" "delete requires a typed pointer")
reject("fn f(x: i32) -> *&i32 { return new(&x); }" "static borrows")

execute_process(COMMAND "${COMPILER}" "${SOURCE}/abi.vyx" COMMAND_ERROR_IS_FATAL ANY OUTPUT_VARIABLE abi)
foreach(symbol IN ITEMS _Z7combineii _Z6sharedRKiS0_ _Z8indirectPiS_ _Z8identityIiET_S0_)
    string(FIND "${abi}" "func.func @${symbol}(" offset)
    if(offset EQUAL -1)
        message(FATAL_ERROR "missing Itanium definition ${symbol}")
    endif()
endforeach()

run_example(records)
run_example(classes)
run_example(class_bases)
run_example(class_virtual)
execute_process(COMMAND "${COMPILER}" "${SOURCE}/statics.vyx" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status OUTPUT_VARIABLE stdout)
if(NOT status STREQUAL "42" OR NOT stdout STREQUAL "SRF")
    message(FATAL_ERROR "statics returned ${status}, printed '${stdout}', expected 42 and SRF")
endif()
reject([[struct Count { n: i32 } static var value: Count = Count { n: 0 };
fn f() -> i32 { let view = &value.n; value.n = 1; return *view; }]] "borrowed")
reject([[static var s: String = String::new(); fn f() -> String { return s; }]] "cannot move out of static storage")
reject([[static var s: &str = ""; fn f(x: String) -> void { s = &x; }]] "static binding requires a static borrow")
reject([[static var s: String = String::new(); fn update() -> void { s.push('!'); } fn again() -> void { update(); } fn f() -> i32 { let view = &s; again(); return str_len(view); }]] "call conflicts with borrowed static storage")
reject([[static var cache: String = String::new();
struct Reset {}
impl Reset { fn drop(&mut self) -> void { cache = String::new(); } }
fn make() -> fn() -> i32 { let r = Reset {}; return [r]() -> i32 { return 0; }; }
fn run(f: fn() -> i32) -> void {}
fn main() -> i32 { let f = make(); let view = &cache; run(f); return str_len(view); }
]] "call conflicts with borrowed static storage")
reject([[static var a: i32 = read(); static var b: i32 = 0; fn read() -> i32 { return b; }]] "initializer accesses uninitialized static")
reject([[struct Box { s: String } static var b: Box = Box { s: String::new() }; fn f() -> String { return b.s; }]] "cannot move out of static storage")
reject([[struct Box { static let count: i32 = 0; } fn f() -> void { Box::count = 1; }]] "assignment requires var")
reject([[struct Box { static let count: i32 = 0; } impl Box { static var count: i32 = 1; }]] "duplicate static member")
reject([[struct Box { n: i32 } impl Box { static var state: String = String::new(); }
fn f() -> String { return Box::state; }]] "cannot move out of static storage")
reject([[struct Box<T> { n: T } impl<T> Box<T> where T: Copy { static let n: i32 = 0; }
fn f() -> i32 { return Box<String>::n; }]] "unknown|static member")
execute_process(COMMAND "${COMPILER}" "${SOURCE}/local_statics.vyx" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status OUTPUT_VARIABLE stdout)
if(NOT status STREQUAL "42" OR NOT stdout STREQUAL "AR")
    message(FATAL_ERROR "local statics returned ${status}, printed '${stdout}', expected 42 and AR")
endif()
reject([[fn f(s: String) -> void { static let view = s.as_str(); }]] "static binding requires a static borrow")
reject([[fn f() -> String { static let text = String::new(); return text; }]] "cannot move out of static storage")
reject([[fn f() -> void { static let n = 0; n = 1; }]] "assignment requires var")
reject([[fn f() -> void { static let n = 0; static var n = 1; }]] "duplicate local")
reject([[fn f() -> i32 { if (true) { static let n = 42; } return n; }]] "unknown value")
reject([[fn f(reenter: bool) -> i32 {
    static var text = String::new();
    if (reenter) { text.push('x'); }
    let view = text.as_str(); f(true); return str_len(view);
}]] "call conflicts with borrowed static storage")
reject([[comptime fn x() -> i32 { static let n = 42; return n; } static_assert(x() == 42);]] "static local requires runtime execution")
file(WRITE "${work}/recursive-static.vyx" [[
fn recurse() -> i32 { static let n = recurse(); return n; }
fn main() -> i32 { return recurse(); }
]])
execute_process(COMMAND "${COMPILER}" "${work}/recursive-static.vyx" --emit=exe -o "${exe}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${exe}" RESULT_VARIABLE status ERROR_VARIABLE diagnostic TIMEOUT 5)
if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "recursive initialization of a static local")
    message(FATAL_ERROR "Expected a recursive static initialization diagnostic, got ${status}: ${diagnostic}")
endif()

execute_process(COMMAND "${COMPILER}" "${SOURCE}/class_virtual.vyx"
                OUTPUT_VARIABLE class_ir COMMAND_ERROR_IS_FATAL ANY)
if(class_ir MATCHES "@_ZT(V|I|S|h|v)" OR NOT class_ir MATCHES "@__vyx_vtable_" OR NOT class_ir MATCHES "call_indirect ")
    message(FATAL_ERROR "class_virtual must use Vyx trait dispatch and ordinary record layout")
endif()
reject("class A { virtual fn f(&self) -> i32 { return 1; } } fn escaped() -> &'static dyn A { let a = A {}; return &a; }" "outlives|static borrow|violates declared lifetime")
reject("class A { virtual fn set(&mut self) -> void {} } fn bad(x: &dyn A) -> void { x.set(); }" "exclusive")
reject("class A { override fn f(&self) -> i32 { return 1; } }" "override requires matching virtual base method")
reject("class A { virtual fn f(&self) -> i32 { return 1; } } class B: A { override fn f(&mut self) -> i32 { return 2; } }" "override signature mismatch")
reject("class A { virtual fn f(self) -> i32 { return 1; } }" "virtual method requires borrowed self")
reject("class A<T> { virtual fn use(&self, n: T) -> i32 { return 1; } } fn read(x: &dyn A) -> i32 { return 0; }" "dyn trait signature depends on erased type parameter")
run_example(class_nested)
reject("class A { type X = i32; type X = bool; }" "duplicate nested declaration")
reject("class A { const N: i32 = N; }" "cyclic class item")
reject("class A { type T = T; }" "cyclic class item")
reject("class A { struct B { x: i32 } } fn f(x: B) -> i32 { return x.x; }" "unknown type")
reject("class A { x: i32; } class B { x: bool; } class C: A, B {} fn bad(c: &C) -> i32 { return c.x; }" "ambiguous inherited field")
reject("class A {} class B: A {} class C: A {} class D: B, C {} fn get(x: &A) -> i32 { return 1; } fn bad(x: &D) -> i32 { return get(x); }" "ambiguous base subobject")
reject("class C { static fn bad(&self) -> i32 { return 1; } }" "static method cannot have a receiver")
reject("class C { fn new() -> i32 { return 0; } }" "class constructor must return Self")
reject("class C { fn new(self) -> Self { return self; } }" "class constructor cannot have a receiver")
run_example(enums)
run_example(pattern_bindings)
run_example(conditionals)
run_example(comptime)
run_example(comptime_values)
run_example(comptime_calls)
run_example(comptime_ownership)
run_example(comptime_loans)
include("${SOURCE}/check_comptime_loans.cmake")
reject([[fn idle()->void {} const BAD=idle();]] "unsupported comptime value type")
reject([[fn f(x:i32=f())->i32 {return x;} const BAD=f();]] "comptime call depth exceeded")
reject([[fn choice(x:i8)->i32{return 1;} fn choice(x:u8)->i32{return 2;} const BAD=choice(1);]] "ambiguous overload")
reject([[fn choice(x:i32)->i32{return x;} fn choice(x:bool)->i32{return 2;} const BAD=choice(3u64);]] "no matching overload")
reject([[trait Mark{} impl Mark for bool {} fn f<T>(x:T)->i32 where T:Mark{return 1;} const BAD=f(3);]] "does not implement required trait")
reject([[fn f<T>(x:T)->T{return x;} const BAD=f::<i32,u8>(2);]] "wrong type argument count")
reject([[fn f<T>()->T{return 0 as T;} const BAD=f();]] "cannot infer type argument")
reject([[fn f<Ts...>(xs:Ts...)->i32{return (... + xs);} const BAD=f();]] "empty unary fold")
reject([[const BAD = str_byte("x", 1);]] "constant string byte index out of range")
reject([[const BAD = str_byte("x", -1);]] "constant string byte index out of range")
reject([[const BAD = "a" - "a";]] "unsupported string operator")
reject([[fn f(a:i32)->i32 { return a; } const BAD = f(b:1);]] "unknown named argument")
reject([[fn f(a:i32)->i32 { return a; } const BAD = f(a:1, a:2);]] "duplicate call argument")
reject([[fn f(a:i32,b:i32=0)->i32 { return a; } const BAD = f(b:2);]] "missing argument")
reject([[const BAD = [1, 2][2];]] "constant array index out of range")
reject([[const BAD = [42][-1];]] "negative array index")
reject([[const BAD = (1,).1;]] "tuple position out of range")
reject([[const BAD = comptime { let a = [0]; a[0] = 1; a };]] "assignment requires var")
reject([[const BAD = comptime { let (x, y) = (1,); x };]] "tuple binding arity mismatch")
run_example(comptime_loops)
run_example(comptime_iterator)
run_example(comptime_dynamic)
reject([[trait ReadWrite { fn read(&self)->i32; fn write(&mut self,n:i32)->void; }
struct Cell { n:i32 } impl ReadWrite for Cell {
fn read(&self)->i32 {return self.n;} fn write(&mut self,n:i32)->void {self.n=n;} }
const BAD=comptime { var c=Cell{n:1}; let view:&mut dyn ReadWrite=&mut c; view.write(view.read()); 0 };]]
    "conflicting temporary comptime borrow")
set(comptime_gauge [[trait Gauge { fn add(&mut self)->void; }
struct Meter { n:i32 } impl Gauge for Meter { fn add(&mut self)->void { self.n=self.n+1; } }]])
reject("${comptime_gauge} const BAD=comptime { let m=Meter{n:1}; let g:&dyn Gauge=&m; g.add(); 0 };" "dynamic receiver requires exclusive borrow")
reject("${comptime_gauge} const BAD=comptime { let m=Meter{n:1}; let g:&dyn Gauge=&m; g.missing() };" "unknown dynamic method")
reject("${comptime_gauge} struct Other {} const BAD=comptime { let o=Other{}; let g:&dyn Gauge=&o; 0 };" "type does not implement dynamic trait")
reject([[trait Mark {} struct Box<T>{ x:T } impl<T> Box<T> {
fn select<U>(&self, u:U)->T where U:Mark {return self.x;} }
const BAD=comptime { let box=Box { x:1 }; box.select(false) };]] "does not implement required trait")
reject([[struct Factory {} impl Factory { fn iter(&self)->i32 { return 1; } }
const N = comptime { for x in Factory {} { return x; } 0 };]] "iter must return a record")
reject([[struct Cell { n:i32 } impl Cell { fn set(&mut self,n:i32)->void { self.n=n; } }
const N = comptime { let c=Cell { n:0 }; c.set(1); c.n };]] "mutable receiver requires var")
reject([[struct Broken {} impl Broken { fn next(&mut self)->i32 { return 0; } }
const N = comptime { for item in Broken {} { return item; } 0 };]] "iterator next must return Some")
reject([[struct Empty {} const N = comptime { for item in Empty {} { return 0; } 0 };]] "iteration requires a next method")
run_example(comptime_resources)
run_example(comptime_text)
run_example(string_record)
run_example(string_borrows)
run_example(string_container)
run_example(string_slices)
reject([[fn f(s: &mut str) -> void { s[0] = 'a'; }]] "string indices are read-only")
reject([[fn f() -> void { var s = String::from("a"); s[0] = 'b'; }]] "string indices are read-only")
reject([[fn f() -> void { let s = String::from("a"); let p = s.as_ptr(); p[0] = 255u8; }]] "exclusive source borrow")
reject([[fn f() -> void { let p = "a".as_ptr(); p[0] = 255u8; }]] "exclusive source borrow")
reject([[fn f(s: &String) -> &str { return str_view(s.as_ptr(), 12usize, s); }]] "unknown function")
reject([[fn f() -> &str { let s = String::from("ab"); return s[1..]; }]] "outlives")
reject([[fn f() -> Option<&str> { let s = String::from("ab"); return s.get_slice(0,1); }]] "outlives")
reject([[fn f() -> usize { var s = String::from("ab"); let t = s[..]; s.push('c'); return t.len(); }]] "borrow")
reject([[fn f() -> usize { var s = String::from("ab"); let t = s[..]; let bytes = s.into_bytes(); return t.len(); }]] "borrow")
reject([[fn f(v: &mut str) -> usize { let a = v[0..2]; let b = v.slice_mut(1,2); str_make_ascii_uppercase(b); return a.len(); }]] "borrow")
reject([[fn f(s: &str) -> &mut str { return &mut s[0..1]; }]] "exclusive")
reject([[fn f() -> void { let s=String::from("abc"); for c in s {} print(s); }]] "moved")
reject([[fn f() -> void { var s=String::from("abc"); for c in &s { s.push('x'); } }]] "borrow")
reject([[fn f() -> void { var s=String::from("abc"); for c in &mut s { s.clear(); } }]] "borrow")
reject([[struct Doc { text: String } fn f() -> &str { let d = Doc { text: String::from("hi") }; return &d.text[1..]; }]] "outlives")
reject([[fn f() -> &mut str { return &mut "hello"[1..]; }]] "exclusive|expected")
reject([[const TEXT="abc"; fn f() -> &mut str { return &mut TEXT[..]; }]] "exclusive|expected")
reject([[const TEXT="abc"; const INVALID = &mut TEXT[..];]] "exclusive|expected")
reject([[fn keep(a: &str, b: bool) -> bool { return b; }
fn f() -> bool {
    var s = String::from("ab");
    return keep(s[..], s[..] == "ab" && str_make_ascii_uppercase(&mut s) == 2);
}]] "borrow")
reject([[fn keep(a: &str, b: i32, c: i32) -> i32 { return b + c; }
fn f() -> i32 {
    var s = String::from("ab");
    return keep(s[..], str_len(&s), str_make_ascii_uppercase(&mut s));
}]] "borrow")
reject([[fn f(s: str) -> void {}]] "bare str is unsized")
reject([[fn width<T>(v: &T) -> usize { sizeof::<T>() }
fn f() -> usize { width("a界") }]] "bare str is unsized")
reject([[fn width<T>(v: &T) -> usize { alignof::<T>() }
static_assert(width("a界") > 0);]] "bare str is unsized")
reject([[fn width<Ts...>(vs: &Ts...) -> usize { bitsizeof::<Ts[0]>() }
fn f() -> usize { width("a界") }]] "bare str is unsized")
reject([[fn take<T>(v: &T) -> T { *v }
fn f() -> void { let x = take("abc"); }]] "bare str is unsized")
reject([[fn copy<T>(v: &T) -> T where T: Clone { v.clone() }
fn f() -> void { let x = copy("a界"); }]] "type argument does not implement required trait")
reject([[fn keep<'a,T>(v:&'a T) -> &'a T { v }
fn f() -> &String { let x = String::new(); keep(&x) }]] "outlives")
reject([[fn f() -> usize { var x=String::from("ab"); let r=&mut x; let part=r[1..]; r.clear(); return part.len(); }]] "borrowed")
reject([[static_assert(comptime {var x = String::from("a界"); let r=&mut x; let v=r[1..];str_make_ascii_uppercase(r);v=="界"});]] "borrowed")
reject([[fn read<'a>(s: &'a str) -> &'a str { s[1..] }
fn f() -> usize {
    var s = String::from("ab");
    let write = &mut s;
    let view = read(write);
    write.clear();
    return view.len();
}]] "borrowed")
reject([[fn f() -> usize {
    var s = String::from("ab");
    let write = &mut s;
    let view: &str = write;
    let moved = (write, 42);
    str_make_ascii_uppercase(moved.0);
    return view.len();
}]] "borrowed")
reject([[fn f() -> usize {
    var s = String::from("ab");
    let pair = (&mut s, 42);
    let view = pair.0.as_str();
    pair.0.clear();
    return view.len();
}]] "borrowed")
reject([[fn f() -> usize {
    var s = String::from("ab");
    let pair = (&mut s, 42);
    let view = pair.0[..];
    let moved = pair;
    str_make_ascii_uppercase(moved.0);
    return view.len();
}]] "borrowed")
reject([[static_assert(comptime {
    var s = String::from("ab");
    let pair = (&mut s, 42);
    let view = pair.0.as_str();
    str_make_ascii_uppercase(pair.0);
    view == "ab"
});]] "borrowed")
reject([[static_assert(comptime {
    var s = String::from("ab");
    let write = s.as_mut_str();
    let view: &str = write;
    str_make_ascii_uppercase(write);
    view == "ab"
});]] "borrowed")
reject([[fn invalid() -> usize {
    var s = String::from("ab");
    var pair = (&mut s, 42);
    let r = &mut pair;
    let v: &str = r.0;
    r.0.clear();
    return v.len();
}]] "borrowed")
reject([[fn invalid(i: usize, j: usize) -> usize {
    var a = String::from("a");
    var b = String::from("b");
    var pair = [&mut a, &mut b];
    let r = &mut pair;
    let v: &str = r[i];
    r[j].push('!');
    return v.len();
}]] "borrowed")
reject([[static_assert(comptime {
    var s = String::from("ab");
    let pair = (&mut s, 42);
    let r = &pair;
    r.0.push('c');
    true
});]] "mutable String method requires")
reject([[static_assert(comptime {
    var s = String::from("ab");
    let pair = (&mut s, 42);
    let r = &pair;
    r.0 += "c";
    true
});]] "mutable receiver requires exclusive borrow")
reject([[static_assert(comptime {
    var s = String::from("ab");
    let pair = (s.as_mut_str(), 42);
    let r = &pair;
    str_make_ascii_uppercase(r.0.slice_mut(0, 1));
    true
});]] "write requires exclusive borrow")
reject([[const X = "a界"[2..4];]] "UTF-8 character boundaries")
reject([[const X = "abc"[2..1];]] "string slice out of bounds")
reject([[const X = "abc"[1..4];]] "string slice out of bounds")
reject([[const X = "界"[1];]] "index out of range")
reject([[const X=comptime { var a = String::from("abc"); let v = a.as_mut_str(); let s = v[0..2]; let b = v.slice_mut(0,1); str_make_ascii_uppercase(b); str_len(s) };]] "borrow")
reject("fn f(x: String) -> void { let raw = x.storage; }" "field is not visible")
reject("fn f(x: __text_buffer) -> void {}" "unknown type|expected type")
reject([[const X=comptime { let a=String::new(); let b=a; a.clone() };]] "moved")
reject([[const X=comptime { var a=String::from("s"); let b=a.as_str(); a.push('x'); str_len(b) };]] "borrow")
reject([[const X=comptime { let a=String::from("s"); &a };]] "outlives")
reject([[const X=comptime { var a=String::from("s"); a.push_str(&a); 1 };]] "borrow")
set(checked_drop [[struct R { n:i32 } impl R { fn drop(&mut self)->void { let must_run = 1/self.n; } }]])
reject("${checked_drop} const X=comptime { let r=R{n:0}; 1 };" "division by zero")
reject("${checked_drop} const X=comptime { var r=R{n:0}; r=R{n:1}; 1 };" "division by zero")
reject("${checked_drop} const X=comptime { for r in [R{n:1},R{n:0}] { break; } 1 };" "division by zero")
reject("${checked_drop} const X=comptime { let r=R{n:1}; let moved=r; r.n };" "moved")
reject("${checked_drop} fn sink<Ts...>(xs:Ts...)->void {} fn twice<Ts...>(xs:Ts...)->i32 { sink(xs...); sink(xs...); return 1; } const X=twice(R{n:1});" "moved")
reject("${checked_drop} impl R { fn see(&self)->&i32 { return &self.n; } } const X=comptime { let s=R{n:1}.see(); *s };" "outlives")
reject("${checked_drop} impl R { fn consume(self)->i32 { return self.n; } } const X=comptime { let r=R{n:1}; let p=&r; p.consume() };" "cannot consume a borrowed")
reject("${checked_drop} struct P { r:R } impl P { fn drop(&mut self)->void {} } const X=comptime { let p=P{r:R{n:1}}; let x=p.r; 1 };" "cannot move a field")
reject([[static_assert(comptime { let a: [(i32, i32); 0] = []; for (x, x) in a {} true });]] "duplicate comptime binding")
reject([[static_assert(comptime { break; true });]] "loop control requires an enclosing loop")
reject([[static_assert(comptime { a: while (true) { a: for (;;) { break; } } true });]] "duplicate active loop label")
reject([[fn other() -> bool { break caller; return true; } static_assert(comptime { caller: while (true) { return other(); } true });]] "loop control requires an enclosing loop")
reject([[static_assert(comptime { for n in 3 { break; } true });]] "comptime iteration requires an array")
reject([[static_assert(comptime { let a: [i32; 0] = []; for (x, y) in a {} true });]] "tuple binding requires a tuple")
reject([[static_assert(comptime { var i = 0; while (true) { i = i + 1; } return true; });]] "comptime step limit")
reject([[extern "C" { fn abs(x: i32) -> i32; } const BAD = comptime abs(2);]] "available Vyx function body")
reject([[fn f(x: i32) -> i32 { return comptime { x + 1 }; }]] "compile-time constant")
reject([[fn consume(s: String) -> bool { return true; } fn f(cond: bool, s: String) -> String { let b = cond && consume(s); return s; }]] "moved|uninitialized")
reject([[fn f(c: bool) -> &str { let s = String::new(); return if (c) { &s } else { "" }; }]] "outlives")
reject([[fn f(c: bool) -> bool { return c || 1; }]] "type|expected")
run_example(propagation)
run_example(control_composition)
reject([[fn bad(x: Option<i32>) -> i32 { return x?; }]] "matching Option or Result")
reject([[fn bad(x: i32) -> Option<i32> { return Some(try x); }]] "requires an Option or Result operand")
reject([[fn bad(x: Result<i32,bool>) -> Result<i32,String> { return Ok(x?); }]] "type")
reject([[fn bad(x: String) -> Result<i32,&'static str> { fail &x; }]] "outlives|static borrow|lifetime")
reject([[fn bad(x: Option<String>) -> Option<i32> { let moved = x?; let again = x?; return None; }]] "moved")
reject([[fn bad(x: bool) -> i32 { fail x; }]] "fail requires a Result context")
run_example(derive)
reject([[derive(Copy) struct Bad { text: String }]] "prevents derive")
reject([[derive(Copy) struct Bad {} impl Bad { fn drop(&mut self) -> void {} }]] "prevents derive")
reject([[struct Bad { text: String } impl Copy for Bad {}]] "Copy requires copyable fields")
reject([[derive(Clone) struct Bad<'a> { x: &'a mut i32 }]] "prevents derive")
reject([[derive(Eq, Eq) struct Repeated {}]] "duplicate derive")
reject([[derive(Missing) struct Unknown {}]] "unknown derive")
reject([[derive(Copy) enum Maybe<T> { None, Some(T) } fn take<T>(x:T) -> void where T: Copy {} fn f() -> void { take(Maybe::Some(String::new())); }]] "required trait")
reject([[derive(Clone) struct View<'a> { x: &'a str } fn escape() -> View<'static> { let owner = String::new(); let v = View { x: &owner }; return v.clone(); }]] "outlives|lifetime")

reject("enum E { A, A }" "duplicate.*variant")
reject("enum E { Point { x: i32, x: i32 } }" "duplicate.*field")
reject("enum E { A(E) } fn f(x: E) -> i32 { return 0; }" "recursive")
reject("enum E { A(i32), B } fn f() -> E { return E::A(true); }" "type|expected")
reject("enum E { A, B } fn f(x: E) -> i32 { return match x { case E::A => 1, }; }" "exhaustive|missing.*variant")
reject("enum E { A(i32), B } fn change(e: &mut E) -> bool { *e = E::B; return false; } fn f() -> i32 { var e = E::A(42); return match &e { case E::A(_) if change(&mut e) => 0, case E::A(n) => *n, default => 0, }; }" "borrow")
reject("enum V<'a> { Text(&'a str), Empty } fn change(s: &mut String) -> bool { s.push(65u8 as char); return false; } fn f() -> i32 { var s = String::new(); return match V::Text(&s) { case Text(_) if change(&mut s) => 0, case Text(v) => str_len(v), default => 0, }; }" "borrow")
reject("enum E { A, B } fn f(x: E) -> i32 { return match x { case E::A if true => 0, case E::B => 1, }; }" "exhaustive")
reject("enum E { A, B } fn f(x: E) -> i32 { return match x { case E::A => 1, case E::A => 2, default => 3, }; }" "unreachable")
reject("enum E { A(String), B } fn f(x: E) -> E { let y = x; return x; }" "moved")
reject("enum E { A(i32), B } fn f(x: E) -> i32 { return match x { case E::A(n) => n, case E::B => true, }; }" "type|expected")
reject("enum E<'a> { Text(&'a str) } fn f() -> E<'static> { let s = String::new(); return E::Text(&s); }" "outlives|static borrow|lifetime")
run_example(record_fields)
run_example(methods)
run_example(writebacks)
set(view_reader "struct Slot<'a> { text: &'a str } fn get<'a>(v: &Slot<'a>) -> &'a str { return v.text; }")
reject("${view_reader} fn escape() -> &str { let s = String::new(); let v = Slot {text:&s}; return get(&v); }" "outlives")
reject("${view_reader} fn static_only(s: &Slot<'static>) -> &'static str { return s.text; } fn bad(x: &str) -> &'static str { let v = Slot {text:x}; return static_only(&v); }" "static borrow")
reject([[struct Views<'a,'b> { a: &'a str, b: &'b str } fn bad<'a,'b>(v: &Views<'a,'b>) -> &'a str { return v.b; }]] "declared lifetime")
reject([[struct Slot<'a> { text: &'a str } impl<'a> Slot<'a> { fn get(&self) -> &'a str { return self.text; } } fn bad() -> &str { let s = String::new(); return Slot {text:&s}.get(); }]] "outlives")
set(split "struct Split<'a,'b> { first: &'a str, second: &'b str }")
reject("${split} fn change<'a,'b>(d: &mut Split<'a,'b>, s: &'b str) -> void { d.second = s; } fn bad<'a,'b>(x: &'a str, y: &'b str) -> &'a str { var d = Split {first:x, second:x}; change(&mut d,y); return d.second; }" "declared lifetime")
reject("${split} fn joined<'x>(d: &'x mut Split<'x,'x>) -> void { d.first = d.second; } fn bad<'a,'b>(d: &mut Split<'a,'b>) -> void { joined(d); }" "writable field lifetimes")
reject("${split} fn set_second<'a,'b>(d: &mut Split<'a,'b>, s: &'b str) -> void { d.second = s; } fn shuffle<'x>(d: &'x mut Split<'x,'x>) -> void { d.first = d.second; } fn bad(y: &str) -> &'static str { var d = Split {first:\"\", second:\"\"}; let r = &mut d; set_second(r,y); shuffle(r); return d.first; }" "declared lifetime|field is borrowed")
reject([[struct Slot<'a> { s: &'a str } struct Outer<'a> { slot: Slot<'a> }
fn expect_static(d: &mut Slot<'static>) -> void {}
fn bad(x: &str) -> void { var outer = Outer { slot: Slot { s:x } }; expect_static(&mut outer.slot); }]] "static borrow")
set(wb_method "struct Slot<'a> { value: &'a str } impl<'a> Slot<'a> { fn set(&mut self, s: &'a str) -> void { self.value = s; } }")
reject("${wb_method} fn misuse() -> i32 { var dst = Slot { value: \"\" }; { let s = String::new(); dst.set(&s); } return str_len(dst.value); }" "outlives")
reject("${wb_method} fn misuse<'a,'b>(d: &mut Slot<'a>, s: &'b str) -> void { d.set(s); }" "write-back")
reject([[struct Watched<'a> { s: &'a str } impl Watched { fn drop(&mut self) -> void { str_len(self.s); } } fn keep<'a>(d: &mut Watched<'a>, s: &'a str) -> void { d.s = s; } fn f() -> void { var d = Watched { s: "" }; let later = String::new(); keep(&mut d, &later); }]] "write-back cleanup")
set(wb "struct Slot<'a> { value: &'a str } fn install<'a>(out: &mut Slot<'a>, s: &'a str) -> void { out.value = s; }")
reject("${wb} fn f<'x, 'y>(out: &mut Slot<'x>, s: &'y str) -> void { install(out, s); }" "write-back")
reject("${wb} fn f(out: &mut Slot<'static>, s: &str) -> void { install(out, s); }" "write-back")
reject("${wb} fn f() -> i32 { var slot = Slot { value: \"\" }; { let s = String::new(); install(&mut slot, &s); } return str_len(slot.value); }" "outlives")
reject("${wb} fn f() -> i32 { let s = String::new(); var slot = Slot { value: \"\" }; let cb = install; cb(&mut slot, &s); let moved = s; return str_len(slot.value); }" "borrowed")
reject("struct View<'a> { n: &'a mut i32 } fn store<'a>(p: &mut View<'a>, n: &'a mut i32) -> void { p.n = n; } fn misuse() -> i32 { var a = 0; var b = 1; var view = View { n: &mut a }; let r = &mut b; store(&mut view, r); return *r; }" "moved")
run_example(overloads)
run_example(unary_operators)
reject([[struct S {} impl S { fn bitnot(&mut self)->i32 { 1 } } fn f()->i32 { let s=S{}; ~s }]] "mutable")
reject([[struct S { s:String } impl S { fn neg(self)->i32 { 1 } } fn f()->i32 { let v=S{s:String::new()}; let n=-v; -v }]] "moved")
reject([[static_assert((~false) == 1);]] "bitwise complement requires an integer")
run_example(operator_assignment)
reject("struct S { n:i32 } impl S { fn deref_mut(&self)->&i32 { &self.n } } fn f()->void { var s=S{n:0}; *s = 1; }" "exclusive")
reject("struct S {} impl S { fn deref(&self)->i32 { 1 } } fn f(s:S)->i32 { *s }" "must return a reference")
reject("struct S {} impl S { fn add_assign(&self, x:i32)->void {} } fn f()->void { var s=S{}; s += 1; }" "requires &mut self")
reject("fn f()->void { let n = 1; n += 1; }" "assignment requires var")
run_example(operator_bits)
reject([[fn f(x: f32) -> f32 { x | x }]] "bitwise operator requires integer")
reject([[static_assert((1.5 << 1.5) == 3.0);]] "bitwise operator requires integer")
run_example(operator_comparison)
reject([[struct S {} impl S { fn lt(&self, other: i32) -> bool { false } }
fn f(s: S) -> bool { s > 1 }]] "reversed comparison requires matching")
reject([[struct S {} impl S { fn eq(&self, other: i32) -> i32 { 0 } }
fn f(s: S) -> bool { s != 1 }]] "expected bool, found i32")
run_example(operator_call)
reject("struct S {} impl S { fn call(&mut self) -> i32 { 1 } } fn f()->i32 { let s=S{}; s() }" "mutable")
reject("struct S { t:String } impl S { fn call(self)->i32 { 0 } } fn f()->i32 { let s=S{t:String::new()}; s(); s() }" "moved")
reject("fn a(x:i32)->i32{return 1;} fn a(y:i32)->bool{return false;}" "duplicate declaration")
reject("fn a(x:bool)->i32{return 1;} fn a(y:i32)->bool{return false;} fn f()->bool{return a(2u64);}" "no matching overload")
reject("trait A{} trait B{} struct K{} impl A for K{} impl B for K{} fn pick<T>(x:T)->i32 where T:A{return 1;} fn pick<T>(x:T)->i32 where T:B{return 2;} fn f(x:K)->i32{return pick(x);}" "ambiguous overload")
reject("extern \"C\" { fn f(x:i32)->i32; fn f(y:i64)->i32; }" "duplicate declaration")
reject("struct Cell { n: i32 } impl Cell { fn put(&mut self) -> void { self.n = 42; } } struct Slot<'a> { cell: &'a mut Cell } fn bad(s: &Slot) -> void { s.cell.put(); }" "exclusive")
reject("struct P<'a,'b> { a: &'a str, b: &'b str } impl<'a,'b> P<'a,'b> { fn wrong(self) -> &'a str { return self.b; } }" "violates declared lifetime")
reject("struct R { s: String } impl R { fn view(&self) -> &str { return &self.s; } } fn escape() -> &str { return R { s: String::new() }.view(); }" "receiver borrow outlives temporary")
reject("struct R { s: String } impl R { fn take(self) -> String { return self.s; } } fn f(x: R) -> String { let s = x.take(); return x.take(); }" "moved")
reject("struct R { s: String } impl R { fn take(&self) -> String { return self.s; } }" "borrowed field")
reject("trait M { fn f(self) -> i32; } struct R {} impl M for R { fn f(&self) -> i32 { return 1; } }" "signature mismatch")
run_example(traits)
run_example(bounds)
run_example(type_generics)
run_example(container_foundation)
reject("fn f(p: *i32) -> &i32 { let anchor = 9; return ptr_borrow(p, &anchor); }" "borrow outlives its owner")
reject("fn f(p: *i32, anchor: &i32) -> &mut i32 { return ptr_borrow_mut(p, anchor); }" "exclusive owner reference")
reject("fn f(p: *i32) -> i32 { var owner=0; let r=ptr_borrow_mut(p, &mut owner); owner=1; return *r; }" "borrowed")
reject("fn f(p: &mut i32) -> i32 { return ptr_read(p); }" "typed pointer")
reject("fn f(p: *void) -> void { ptr_offset(p, 1); }" "sized element")
reject("fn f(p: *String, s: String) -> String { ptr_write(p, s); return s; }" "moved")
reject("fn f(p: *&str) -> void { let s = String::new(); ptr_write(p, &s); }" "static borrows")
reject([=[extern "C" { fn free(p: i32) -> void; } fn f() -> String { return String::new(); }]=] "incompatible C allocator")
reject([=[extern "C" { fn malloc() -> rawptr; } fn f() -> String { return String::new(); }]=] "incompatible C allocator")
run_example(packs)
run_example(pack_access)
run_example(pack_types)
execute_process(COMMAND "${COMPILER}" "${SOURCE}/pack_types.vyx" OUTPUT_VARIABLE pack_types_ir COMMAND_ERROR_IS_FATAL ANY)
if(NOT pack_types_ir MATCHES "@_Z5firstIJibEEDyT_Li0EDpS0_")
    message(FATAL_ERROR "Missing Itanium pack-index projection in first<i32, bool>")
endif()
reject([[fn f<Ts...>(xz: Ts...) -> Ts[0] { return xz[0]; } fn main() -> i32 { return f(); }]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(xz: Ts...) -> Ts[1] { return xz[0]; } const BAD = f(42);]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(xz: Ts...) -> Ts[-1] { return xz[0]; } fn main() -> i32 { return f(42); }]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(xz: Ts...) -> Ts[true] { return xz[0]; }]] "parameter pack index requires an integer constant")
reject([[fn f<Ts...>(i: i32, xz: Ts...) -> i32 { let value: Ts[i] = xz[0]; return value; }
const BAD = f(0, 42);]] "expected a compile-time constant")
reject([[fn f<Ts...>(xz: Ts...) -> Ts[0] { return xz[1]; } fn main() -> i32 { return f(42, true); }]] "expected i32")
reject([[fn first<Ts...>(xz: Ts...) -> Ts[0] { return xz[0]; }
fn wrong<'a, 'b>(left: &'a i32, right: &'b i32) -> &'b i32 { return first(left, right); }]] "violates declared lifetime")
reject([[fn f<Ts...>(xz: Ts...) -> i32 { return xz[0]; } fn main() -> i32 { return f(); }]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(xz: Ts...) -> i32 { return xz[-1]; } fn main() -> i32 { return f(1); }]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(xz: Ts...) -> i32 { return xz[2]; } const BAD = f(42, true);]] "parameter pack index out of bounds")
reject([[fn f<Ts...>(index: i32, xz: Ts...) -> i32 { return xz[index]; } fn main() -> i32 { return f(0, 42); }]] "expected a compile-time constant")
reject([[fn f<Ts...>(index: i32, xz: Ts...) -> i32 { return xz[index]; } const BAD = f(0, 42);]] "expected a compile-time constant")
reject([[fn f<Ts...>(xz: Ts...) -> i32 { let moved = xz[0]; return str_len(&xz[0]); }
fn main() -> i32 { return f(String::new()); }]] "moved")
reject([[fn f<Ts...>(xz: Ts...) -> i32 { for x in xz { break; } return str_len(&xz[0]); }
const BAD = f(String::new());]] "moved")
reject([[struct R { n: i32 } impl R { fn drop(&mut self) -> void { let check = 1 / self.n; } }
fn f<Ts...>(xz: Ts...) -> i32 { for x in xz { break; } return 42; }
const BAD = f(R { n: 1 }, R { n: 0 });]] "division by zero")
reject("fn f<Ts..., U>(x: U) -> U { return x; }" "type parameter pack must be last")
reject("fn f<Ts...>(xs: Ts..., x: i32) -> i32 { return x; }" "value parameter pack must be last")
reject("fn f<Ts...>(xs: Ts) -> i32 { return 0; }" "requires expansion")
reject("fn f<Ts...>(xs: Ts...) -> i32 { return (... + xs); } fn main() -> i32 { return f(); }" "empty unary fold")
reject("fn f<Ts...>(xs: Ts...) -> i32 { return 42; } fn main() -> i32 { return f::<bool>(true, 2); }" "wrong argument count")
reject("fn f<Ts...>(xs: Ts...) -> i32 { return 42; } fn main() -> i32 { return f::<bool>(1); }" "bool")
reject("fn sink(s: String) -> i32 { return 1; } fn twice<Ts...>(xs: Ts...) -> i32 { return sink(xs...) + sink(xs...); } fn f(s: String) -> i32 { return twice(s); }" "moved")
reject("trait Mark {} impl Mark for i32 {} fn f<Ts...>(xs: Ts...) -> i32 where Ts: Mark { return 0; } fn bad() -> i32 { return f(1, true); }" "does not implement")
reject("trait Mark {} impl Mark for i32 {} struct Box<Ts...> where Ts: Mark { values: (Ts...) } fn bad() -> Box<i32, bool> { return Box { values: (1, true) }; }" "does not implement")
run_example(dynamic)
reject([=[trait A {} fn f(x: &i32) -> &dyn A { return x; }]=] "does not implement dynamic trait")
reject([=[trait A {} impl A for i32 {} fn f() -> &dyn A { let x = 1; return &x; }]=] "outlives")
reject([=[trait A { fn read(&mut self) -> i32; } fn f(x: &dyn A) -> i32 { return x.read(); }]=] "requires exclusive borrow")
reject([=[trait A { fn read(&self) -> i32; } fn f(x: &mut dyn A) -> i32 { let y = x; return x.read(); }]=] "moved")
reject([=[trait A { fn read<T>(&self, x: T) -> i32; } fn f(x: &dyn A) -> void {}]=] "type parameters")
reject([=[trait A { fn consume(self) -> i32; } fn f(x: &dyn A) -> void {}]=] "borrowed self")
reject([=[trait A { fn construct(&self, v: [i32; 2]) -> Self; } fn f(x: &dyn A) -> void {}]=] "dyn trait method signature depends on Self")
reject([=[trait A { fn accept(&self, v: [i32; 2], f: fn((u8, &Self)) -> i32) -> i32; } fn f(x: &dyn A) -> void {}]=] "dyn trait method signature depends on Self")
reject([=[trait A { fn construct(&self) -> Self; } fn f(x: &dyn A) -> void {}]=] "depends on Self")
reject([=[trait A { fn point(&self) -> &i32; } struct R { n: i32 } impl A for R { fn point(&self) -> &i32 { return &self.n; } } fn p(x: &dyn A) -> &i32 { return x.point(); } fn f() -> &i32 { let r = R { n: 42 }; return p(&r); }]=] "outlives")
reject([=[trait A { fn write(&mut self, x: &mut dyn A) -> void; } fn f(x: &mut dyn A) -> void { x.write(x); }]=] "borrow")
reject("trait Mark {} fn old<T: Mark>(x: T) -> T { return x; }" "where clause")
reject("trait Mark {} struct Old<T: Mark> { x: T }" "where clause")
reject("trait Mark {} struct Box<T> { x: T } impl<T: Mark> Box<T> {}" "where clause")
reject("trait M { fn f<T>(x: T) -> T where T: Missing; }" "unknown trait bound")
reject("struct Box<T> { x: T } impl<T> Box<T> where T: Missing {}" "unknown trait bound")
reject("struct R { x: i32 } fn bad(r: &R) -> void { r.x = 5; }" "exclusive")
reject("struct R { x: String } fn bad(r: &R) -> String { return r.x; }" "borrowed field")
reject("struct R { x: i32 } fn bad() -> &i32 { let r = R { x: 1 }; return &r.x; }" "outlives")
reject("struct R { x: i32 } fn bad(r: R) -> i32 { return r.missing; }" "unknown struct field")
reject("struct R { x: i32 } fn bad() -> R { return R {}; }" "missing struct initializer")
reject("struct R { x: R }" "recursive struct layout")
reject("trait M {} fn require<T>(x: T) -> T where T: M { return x; } fn bad() -> i32 { return require(42); }" "does not implement")
reject("fn unused<T>(x: T) -> T where T: Missing { return x; }" "unknown trait bound")
reject("struct R { x: i32 } fn bad(p: &mut R) -> i32 { let q = &p.x; p.x = 4; return *q; }" "borrow")
reject("trait T { type Item; } struct R {} impl T for R {}" "missing required trait member")
reject("trait T { fn m(&self) -> i32; } struct R {} impl T for R { fn m(&self) -> bool { return false; } }" "trait method signature mismatch")
reject("trait M {} struct R {} impl M for R {} impl M for R {}" "duplicate trait implementation")
reject("trait Broken { fn value( -> i32; }" "expected")
reject("trait M { const K: i32 = ; }" "expected a constant expression")
reject("trait M { type A; type A; }" "duplicate trait member")
reject("trait M { type A; } struct R {} impl M for R { type A = Self::A; }" "cyclic associated item")
reject("trait Required {} trait M { fn f<T>(x: T) -> T; } struct R {} impl M for R { fn f<T>(x: T) -> T where T: Required { return x; } }" "trait method signature mismatch")
reject("trait Mark {} trait Read {} struct Box<T> { x: T } impl<T> Read for Box<T> where T: Mark {} fn need<T>(x: T) -> i32 where T: Read { return 1; } fn f() -> i32 { return need(Box<i32> { x: 2 }); }" "does not implement")
reject("trait M {} struct Box<T> { x: T } impl<T> M for Box<T> {} impl<U> M for Box<U> {}" "overlapping trait implementations")

reject("trait K {} struct Marker {} impl K for Marker {} struct Batch<Ts...> where Ts: K { items: (Ts...) } fn bad(x: Batch<Marker, i32>) -> i32 { return 0; }" "does not implement")
reject("struct P<Ts...> { items: (Ts...) } fn bad<'a, 'b>(p: P<&'a str, &'b str>) -> &'a str { return p.items.1; }" "violates declared lifetime")
reject("fn wrap<'a,T>(r: &'a mut T) -> (&'a mut T,) { return (r,); } fn bad(x: &mut i32) -> i32 { let tuple = wrap::<i32>(x); *x = 8; let r = tuple.0; return *r; }" "moved reference")
reject("fn bundle<Ts...>(xs: Ts...) -> (Ts...) { return (xs...); } fn bad<'a>(x: &'a i32) -> &'a i32 { let local = 9; let pair = bundle(x, &local); return pair.1; }" "outlives")
reject("fn bundle<Ts...>(xs: Ts...) -> (Ts...) { return (xs...); } fn bad<'a,'b>(x: &'a i32, y: &'b i32) -> &'a i32 { let p = bundle(x, y); return p.1; }" "violates declared lifetime")
reject("fn first<T,U>(a: T, b: U) -> T { return b; } fn bad<'a,'b>(a: &'a i32, b: &'b i32) -> &'a i32 { return first(a,b); }" "violates declared lifetime")

run_example(destructors)
set(watcher "struct Watched<'a> { s: &'a str } impl Watched { fn drop(&mut self) -> void { str_len(self.s); } }")
reject("${watcher} fn bad() -> void { var w = Watched { s: \"\" }; let text = String::new(); w.s = &text; }" "outlives its owner during cleanup")
reject("${watcher} fn bad(stop: bool) -> void { var w = Watched { s: \"\" }; let text = String::new(); w = Watched { s: &text }; if (stop) { return; } w.s = \"\"; }" "outlives its owner during cleanup")
run_example(temporary_drops)
run_example(branch_views)
reject([[fn bad<'a,'b>(a: &'a str, b: &'b str, c: bool) -> &'a str {
    var p = (a, b); if (c) { p.0 = b; } else { p.0 = a; } return p.0;
}]] "violates declared lifetime")
reject([[fn bad<'a,'b>(a: &'a str, b: &'b str, i: i32) -> &'a str {
    var items = [a, a]; items[i] = b; return items[0];
}]] "violates declared lifetime")
reject("struct Cell { n: i32 } impl Cell { fn view(&self) -> &i32 { return &self.n; } } fn f() -> i32 { let leak = Cell { n: 1 }.view(); return *leak; }" "outlives temporary")
run_example(clone)
run_example(defer)
reject("struct Watch<'a> { value: &'a i32 } impl<'a> Watch<'a> { fn drop(&mut self) -> void { let r = self.value; let n = *r; } } fn f() -> void { var n = 1; let w = Watch { value: &n }; n = 2; }" "borrowed")
reject("fn f() -> void { var n = 0; defer [&mut n]() -> void { *n = 1; }; n = 2; }" "borrowed")
reject("struct R {} impl R { fn drop(&mut self) -> void {} } fn f(x: R) -> void { let y = x; let z = x; }" "moved")
reject("struct R { s: String } impl R { fn drop(&mut self) -> void {} } fn f(x: R) -> String { return x.s; }" "record with drop")
reject("struct R {} impl R { fn drop(&mut self) -> void {} } fn f() -> void { var r = R {}; r.drop(); }" "automatically")
reject("struct R {} impl R { fn drop(self) -> void {} }" "requires &mut self")
reject("struct R<T> { t: T } impl R<i32> { fn drop(&mut self) -> void {} }" "every record instance")
reject("trait M {} struct R<T> { t: T } impl<T> R<T> where T: M { fn drop(&mut self) -> void {} }" "bound absent")

reject("trait Validate { fn check(&self) -> i32; } struct Inner<T> { x: T } impl<T> Validate for Inner<T> { fn check(&self) -> i32 { return missing(); } } struct Outer<T> where T: Validate { x: T } fn get(x: Outer<Inner<i32>>) -> i32 { return 0; }" "unknown function")
run_example(arguments)
reject([[fn bad(s: &mut str = "shared") -> void {}]] "exclusive borrow")
reject([[fn bad(s: String = "shared") -> void {}]] "String owner")
reject("fn f(a: i32) -> i32 { return a; } fn g() -> i32 { return f(a: 1, a: 2); }" "duplicate call argument")
run_example(const_parameters)
reject("fn f<const N: i32>(a: [i32; N + 1]) -> i32 { return N; } fn g() -> i32 { return f::<2>([1,2,3,4]); }" "length")
reject("struct Negative<const N: i32> { a: [u8; N - 2] } fn f(a: Negative<1>) -> i32 { return 0; }" "negative array length")
reject("struct Size<const N: u8> { a: [i32; N + 1] } fn f(a: Size<255>) -> i32 { return 0; }" "constant overflow")
reject("fn f<const N: i32>(a: [i32; N * 2]) -> i32 { return N; } fn g() -> i32 { return f([1,2,3]); }" "array length")
reject("fn f<const N: bool>(x: [i32; N + true]) -> i32 { return 0; }" "numeric constant")
reject("struct R<T> { x: T } struct S<const N: i32> { r: R<N> }" "constant supplied for type parameter")
reject("trait F { fn get<const N: i32>(&self) -> i32; } struct R {} impl F for R { fn get<T>(&self) -> i32 { return 0; } }" "trait method signature mismatch")
reject("trait K {} fn f<const N: i32>() -> i32 where N: K { return N; }" "trait bounds require a type parameter")
execute_process(COMMAND "${COMPILER}" "${SOURCE}/const_parameters.vyx" OUTPUT_VARIABLE const_module COMMAND_ERROR_IS_FATAL ANY)
if(NOT const_module MATCHES "@_Z3tagILi42EEiv")
    message(FATAL_ERROR "incorrect Itanium constant template argument")
endif()
reject("fn tag<const N: i32>() -> i32 { return N; } fn bad() -> i32 { return tag::<bool>(); }" "expected constant argument")
reject("fn tag<T>() -> i32 { return 0; } fn bad() -> i32 { return tag::<1>(); }" "constant supplied for type parameter")
reject("struct B<const N: i32> { x: [i32; N] } fn bad(x: B<-1>) -> i32 { return 0; }" "negative array length")

run_example(bughunt)
run_example(supertraits)
run_example(pipeline)
run_example(ast_expressions)
run_example(ast_types)
reject("type Bad = [i32; 2 3];" "unexpected syntax in constant type expression")
reject("type Bad = cfn(*i32);" [[error\[E0101\]: expected ->]])
reject("type Bad = fn(&str, *NotHere) -> bool;" [[1:22: error\[E0203\]: unknown type 'NotHere']])
reject("struct Bad { a: i32 b: i64 }" [[1:21: error\[E0002\]: expected separator between struct fields]])
reject("struct Bad { x: i32, x: u8 }" [[1:22: error\[E0002\]: duplicate struct field]])
reject("struct Bad { pub private x: u8 }" [[1:18: error\[E0002\]: duplicate member visibility]])
reject("enum Bad { A B }" [[1:14: error\[E0002\]: expected comma between enum variants]])
reject("enum Bad { A(i32 u8) }" [[1:18: error\[E0002\]: expected comma between enum payload fields]])
reject("enum Bad { A { x:i32, x:u8 } }" [[1:23: error\[E0002\]: duplicate enum payload field]])
reject("enum Bad { A { x [i32;3] } }" [[1:18: error\[E0101\]: expected :, found]])
reject("class Bad { fn missing(&self) -> i32; }" [[1:37: error\[E0002\]: class method requires a body]])
reject("class Bad { class Inner { x: [i32; ] } }" [[1:36: error\[E0101\]: expected a constant expression]])
reject("struct Bad {} impl Bad { pub private fn get(&self) -> i32 { return 1; } }" "duplicate member visibility")
reject("struct Bad {} impl Bad { static let n:i32; }" "static binding requires an initializer")
reject("struct Bad {} impl Bad { static var n:i32 = ; }" "static binding requires an initializer")
reject("struct Bad {} impl Bad { static var n:i32 = 1 }" "missing static initializer terminator")
reject("struct Bad {} impl Bad { fn get(&self, n: ) -> i32 {} }" [[error\[E0101\]: expected a type]])
reject("struct Bad {} impl Bad { fn get(&self) -> i32; }" "method requires a body")
reject("class Bad { static var n:i32; }" [[1:29: error\[E0002\]: static binding requires an initializer]])
reject("struct Bad { @[serde(default=)] x:i32 }" [[1:30: error\[E0002\]: expected serde default expression]])
reject("enum Bad { A(@[serde(rename=\"name\")] i32) }" [[1:14: error\[E0500\]: serde rename requires a named field]])
reject("class Bad { fn read(&self) -> [i32; ] {} }" [[1:37: error\[E0101\]: expected a constant expression]])
reject("class Bad { fn read(&self, n: ) -> i32 {} }" [[1:31: error\[E0101\]: expected a type]])
reject("class Bad { fn read(&self) -> i32 where {} }" [[1:41: error\[E0101\]: expected identifier]])
reject("class Bad { type Missing = [i32; ]; }" [[error\[E0101\]: expected a constant expression]])
reject("class Bad : Base<[i32; ]> {}" [[error\[E0101\]: expected a constant expression]])
reject("struct S<T> { value: T } impl S<[i32; ]> {}" [[error\[E0101\]: expected a constant expression]])
reject("type Bad = [i32; ];" [[error\[E0101\]: expected a constant expression]])
reject("type Bad i32;" [[error\[E0101\]: expected =]])
reject("type Bad = i32 extra;" [[error\[E0101\]: expected ;]])
reject("const K: = 3;" [[error\[E0101\]: expected a type]])
reject("const K: i32 = ;" [[error\[E0101\]: expected a constant expression]])
reject("const K = 1" [[error\[E0101\]: expected ;]])
reject("static var count i32 = 0;" [[error\[E0101\]: expected :]])
reject("static let count: i32 = ;" "static binding requires an initializer")
reject("static var count: i32 = 0" "missing static initializer terminator")
reject("fn f() -> i32 { let a: * = null; return 0; }" [[error\[E0101\]: expected a type]])
run_example(ufcs_borrows)
reject([[fn touch(n: &mut i32) -> void { *n = 1; }
fn bad() -> void { let n = 0; n.touch(); }]] "mutable receiver requires var")
reject([[fn touch(n: &mut i32) -> void { *n = 1; }
fn bad(r: &i32) -> void { r.touch(); }]] "mutable receiver requires exclusive borrow")
reject([[struct Holder<'a> { value: &'a mut i32 }
fn touch(n: &mut i32) -> void { *n = 1; }
fn bad(r: &Holder) -> void { r.value.touch(); }]] "mutable receiver requires exclusive borrow")
reject([[fn touch(n: &mut i32) -> void { *n = 1; }
fn bad() -> void { var n = 0; let r = &n; n.touch(); let x = *r; }]] "borrowed")
reject([[fn touch(n: &mut i32, other: &i32) -> void { *n = *other; }
fn bad() -> void { var n = 0; n.touch(&n); }]] "borrow")
reject([[fn hold(n: &i32) -> &i32 { return n; }
fn bad() -> &i32 { let n = 0; return n.hold(); }]] "outlives")
reject([[fn hold(n: &i32) -> &i32 { return n; }
fn make() -> i32 { return 0; } fn bad() -> &i32 { return make().hold(); }]] "outlives")
reject([[fn reborrow(n: &mut i32) -> &mut i32 { return n; }
fn bad() -> i32 { var n = 0; let r = &mut n; let s = r.reborrow(); *r = 1; return *s; }]] "borrowed")
reject([[fn pin(n: &'static i32) -> i32 { return *n; }
fn bad() -> i32 { let n = 0; return n.pin(); }]] "static")
reject([[@[packed] struct Packed { x: u8, n: i32 }
fn read(n: &i32) -> i32 { return *n; }
fn bad(p: &Packed) -> i32 { return p.n.read(); }]] "unaligned packed field")
reject([[fn read(n: &i32) -> i32 { return *n; }
fn bad() -> i32 { let n = 0; return n |> read(); }]] "expected &i32, found i32")
reject([[fn touch(n: &mut i32) -> i32 { *n = 1; return *n; }
const BAD = comptime { let n = 0; n.touch() };]] "mutable receiver requires var")
reject([[fn hold(n: &i32) -> &i32 { return n; }
fn make() -> i32 { return 0; } const BAD = comptime { make().hold() };]] "outlives temporary receiver")
reject([[fn touch(n: &mut i32, other: &i32) -> i32 { *n = *other; return *n; }
fn touch(n: &i32, flag: bool) -> i32 { return *n; }
const BAD = comptime { var n = 0; n.touch(&n) };]] "conflicting temporary comptime borrow")
reject([[fn bad() -> i32 { return 1 |> 2; }]] "expected a function call after")
reject([[fn bad() -> i32 { return 1 |> uncalled; }]] "expected a function call after")
reject([[fn bad() -> i32 { return 1.missing(); }]] "unknown method or free function")
reject([[fn add(x: i32, y: i32) -> i32 { return x + y; }
fn bad() -> i32 { return 1 |> add(x: 2); }]] "duplicate call argument")
reject([[struct S { n: i32 } impl S { fn f(&self, n: i32) -> i32 { return n; } }
fn f(s: S, flag: bool) -> i32 { return s.n; }
fn bad() -> i32 { return S {n: 10}.f(true); }]] "expected i32, found bool")
reject([[fn take(x: String) -> void {}
fn bad() -> i32 { let x = String::new(); x.take(); return str_len(&x); }]] "moved")
reject([[fn take(x: String) -> void {}
fn bad() -> i32 { let x = String::new(); x |> take(); return str_len(&x); }]] "moved")
reject([[fn keep(x: &str) -> &str { return x; }
fn bad() -> &str { let x = String::new(); return &x |> keep(); }]] "outlives")
reject([[fn f() -> i32 { return null; }]] "null requires a pointer")
reject([[fn make() -> String { return String::new(); } fn f() -> &str { return make().as_str(); }]] "outlives")
reject([[fn make() -> String { return String::new(); } fn f() -> i32 { let r = &make(); return str_len(r); }]] "outlives")
reject([[type F = fn() -> i32; fn choose(f: F, g: F) -> F { return g; } fn bad() -> F { let n = 1; return choose([]() { return 0; }, [&n]() { return *n; }); }]] "outlives")
reject([[fn f(i: usize, j: usize) -> void { var a = [String::new(), String::new()]; a[i] = a[j]; }]] "borrowed")
reject([[struct R { s: String, n: i32 } fn bad(r: &mut R) -> i32 { let v = r.s.as_str(); r.s.push('x'); return str_len(v); }]] "borrow")
reject([[struct N { n: i32 } struct R { node: N } impl R { fn pick(&self) -> &N { return &self.node; } } fn bad(r: &mut R) -> i32 { let v = r.pick(); r.node.n = 1; return v.n; }]] "borrow")
reject([[struct R { s: String } fn bad(r: &R) -> void { r.s.push('x'); }]] "exclusive")
reject([[struct R { a: String, b: String } fn bad() -> void { var r = R{a:String::new(), b:String::new()}; r.a = r.b; r.b.as_str(); }]] "moved")
reject("trait A: {}" "expected identifier")
reject("trait A { type Target = [i32; ]; }" "expected a constant expression")
reject("trait A { const Missing = 1; }" "expected :")
reject("trait A { fn bad(&self) -> i32 = 1; }" "invalid trait method declaration")
reject("trait A { fn bad(&self) -> i32 }" "expected trait member terminator")
reject("trait A { type Name; type Name; }" "duplicate trait member")
reject("trait A {} impl A for i32 { let bad = 1; }" "expected a trait member")
reject([[trait A: B {} trait B: A {}]] "cyclic supertrait")
reject([[trait A: Missing {}]] "unknown supertrait")
reject([[trait A {} trait B: A + A {}]] "duplicate supertrait")
reject([[trait A {} trait B: A {} struct R {} impl B for R {}]] "required supertrait")
reject([[trait A {} trait B: A {} struct R<T> { x: T } impl<T> B for R<T> {} fn use_it<T>(x:T) -> void where T:B {} fn main() -> i32 { use_it(R{x:1}); return 42; }]] "required supertrait")
reject([[trait A { fn n(&self)->i32; } trait B { fn n(&self)->i32; } trait C: A+B {} fn use_it(x:&dyn C)->i32 { return x.n(); }]] "ambiguous inherited")
reject([[trait A {} trait B: A {} fn to_child(x: &dyn A) -> &dyn B { return x; }]] "dynamic trait mismatch")
