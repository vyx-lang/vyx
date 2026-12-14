set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/sessions")
file(MAKE_DIRECTORY "${work}")
file(WRITE "${work}/left.vyx" "fn left() -> i32 { var n = 40; { n += 2; } return n; }\n")
file(WRITE "${work}/right.vyx" "fn right(x: i32) -> i32 { let r = &x; return *r; }\n")
set(program "${CMAKE_CURRENT_BINARY_DIR}/test-sessions${EXE}")
execute_process(COMMAND "${COMPILER}" ${INPUTS} "${ROOT}/tests/compiler_sessions.vyx" --emit=exe -o "${program}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" "${work}/left.vyx" "${work}/right.vyx"
                COMMAND_ERROR_IS_FATAL ANY)
