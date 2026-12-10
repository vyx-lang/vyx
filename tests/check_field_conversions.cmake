set(dir "${work}/field-conversion")
file(MAKE_DIRECTORY "${dir}")
file(WRITE "${dir}/model.vyx" [[@[version("2.0.0")] module model;
pub struct Score { @[reflect] @[migrate("1.0.0","2.0.0","old", read_score, write_score)] pub doubled: i64 }
fn read_score(n: i64) -> i32 { return (n / 2i64) as i32; }
fn write_score(n: i32) -> i64 { return (n as i64) * 2i64; }
pub struct Stored { pub n: i32 }
pub struct Meter { @[reflect] @[migrate("1.0.0","2.0.0","view", read_view, write_view)] pub cell: Stored }
fn read_view(s: &Stored) -> &i32 { return &s.n; }
fn write_view(v: &i32) -> Stored { return Stored { n: *v }; }
pub struct Generic<T> { @[migrate("1.0.0","2.0.0","score",read_score,write_score)] pub value: T }
pub struct Label { @[migrate("1.0.0","2.0.0","old",read_text,write_text)] pub text: String }
fn read_text(t: String) -> String { return t; }
fn write_text(t: String) -> String { return t; }
struct Buffer { s: String, count: i32 }
pub struct Text { @[migrate("1.0.0","2.0.0","size", read_size, write_size)] pub stored: Buffer }
fn read_size(b: &Buffer) -> i32 { return b.count; }
fn write_size(n: i32) -> Buffer {
    var out = String::new(); var i = 0;
    while (i < n) { out.push('x'); i = i + 1; }
    return Buffer { s: out, count: n };
}
]])
file(WRITE "${dir}/client.vyx" [[use model;
fn update(p: &mut Score, n: i32) -> void { p.old = n - 1; p.old += 1; }
fn read(p: &Score) -> i32 { return p.old; }
fn main() -> i32 {
    var p = Score { old: 1 };
    if (p.doubled != 2i64) { return 1; }
    p.old = 3; let next = p.old + 17; update(&mut p, next);
    var t = Text { size: 2 }; t.size *= 2;
    if (t.size != 4 || t.size != 4) { return 2; }
    getType(p).field("old").write(&mut p, 20);
    let n = 17; let m = Meter { view: &n }; let v = m.view;
    if (*v != 17) { return 3; }
    let generic = Generic { score: 10 };
    if (generic.value != 20i64 || generic.score != 10) { return 4; }
    let label = Label { old: String::from("hello") }; let text = label.old;
    if (str_len(&text) != 5) { return 5; }
    return read(&p) + getType(p).field("old").read(&p) + 2;
}
]])
run("${COMPILER}" "${dir}/model.vyx" --emit=vyi -o "${dir}/model.vyi")
run("${COMPILER}" "${dir}/model.vyx" --emit=obj -o "${dir}/model.o")
run("${COMPILER}" "${dir}/client.vyx" --interface "${dir}/model.vyi" --emit=obj -o "${dir}/client.o")
run("${CLANG}" "${dir}/client.o" "${dir}/model.o" "${RUNTIME}" -o "${dir}/linked${EXE}")
check_program("${dir}/linked${EXE}")
run("${COMPILER}" "${dir}/client.vyx" --module-source "${dir}/model.vyx" --emit=exe -o "${dir}/whole${EXE}")
check_program("${dir}/whole${EXE}")
foreach(expr IN ITEMS "&p.old" "getType(p).field(\"old\").borrow(&p)")
    file(WRITE "${dir}/bad.vyx" "use model; fn bad(p: Score) -> void { let alias = ${expr}; }")
    execute_process(COMMAND "${COMPILER}" "${dir}/bad.vyx" --interface "${dir}/model.vyi"
        RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
    if(NOT status EQUAL 1 OR NOT error MATCHES "no borrowable storage")
        message(FATAL_ERROR "Expected converted field borrow rejection, got ${status}: ${error}")
    endif()
endforeach()


foreach(expr IN ITEMS "m.view" "getType(m).field(\"view\").read(&m)")
    file(WRITE "${dir}/bad.vyx" "use model; fn bad() -> &i32 { let x = 1; let m = Meter { view: &x }; return ${expr}; }")
    execute_process(COMMAND "${COMPILER}" "${dir}/bad.vyx" --interface "${dir}/model.vyi"
        RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
    if(NOT status EQUAL 1 OR NOT error MATCHES "outlives")
        message(FATAL_ERROR "Expected converted-field lifetime error, got ${status}: ${error}")
    endif()
endforeach()

file(WRITE "${dir}/bad.vyx" "use model; fn bad() -> String { let l = Label { old: String::new() }; let first = l.old; return l.old; }")
execute_process(COMMAND "${COMPILER}" "${dir}/bad.vyx" --interface "${dir}/model.vyi"
    RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
if(NOT status EQUAL 1 OR NOT error MATCHES "moved")
    message(FATAL_ERROR "Expected moved converted field error, got ${status}: ${error}")
endif()
file(READ "${dir}/model.vyx" model)
foreach(rule IN ITEMS missing wrong_result)
    if(rule STREQUAL "missing")
        string(REPLACE "read_score, write_score" "absent, write_score" invalid "${model}")
        set(reason "unknown field migration converter")
    else()
        string(REPLACE "write_score(n: i32) -> i64" "write_score(n: i32) -> i32" invalid "${model}")
        string(REPLACE "(n as i64) * 2i64" "n * 2" invalid "${invalid}")
        set(reason "field migration writer result mismatch")
    endif()
    file(WRITE "${dir}/invalid.vyx" "${invalid}")
    execute_process(COMMAND "${COMPILER}" "${dir}/invalid.vyx" --emit=vyi -o "${dir}/invalid.vyi"
        RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
    if(NOT status EQUAL 1 OR NOT error MATCHES "${reason}")
        message(FATAL_ERROR "Expected ${reason}, got ${status}: ${error}")
    endif()
endforeach()
