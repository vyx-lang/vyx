set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/sessions")
file(MAKE_DIRECTORY "${work}")
file(WRITE "${work}/left.vyx" [[fn left() -> i32 { var n = 40; { n += 2; } return step(n, true); }
fn step(n:i32, ok:bool) -> i32 { if (ok) { return n; } return 0; }
fn indirect(f:cfn(i32)->i32, n:i32) -> i32 { return f(n); }
fn widen(n:i32) -> i64 { return n as i64; }
fn nth(p:*i32, i:usize) -> i32 { return p[i]; }
fn skip() -> i32 { var x = 0; for (;; x = 50 + 1) { break; } return x; }
fn bare() -> i32 { var x = 0; for (;;) { break; } return x; }
]])
file(MAKE_DIRECTORY "${work}/left.vyx.link")
file(WRITE "${work}/left.vyx.link/keep" "existing")
file(WRITE "${work}/right.vyx" "fn right(x: i32) -> i32 { let r = &x; return *r; }\n")
set(program "${CMAKE_CURRENT_BINARY_DIR}/test-sessions${EXE}")
execute_process(COMMAND "${COMPILER}" ${INPUTS} "${ROOT}/tests/compiler_sessions.vyx" --emit=exe -o "${program}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" "${work}/left.vyx" "${work}/right.vyx"
                COMMAND_ERROR_IS_FATAL ANY)
file(READ "${work}/left.vyx.link/keep" marker)
if(NOT marker STREQUAL "existing")
    message(FATAL_ERROR "Link staging changed an existing directory")
endif()
