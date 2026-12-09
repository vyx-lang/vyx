cmake_minimum_required(VERSION 3.21)
file(MAKE_DIRECTORY "${WORK}")
function(run)
    execute_process(COMMAND ${ARGV} COMMAND_ERROR_IS_FATAL ANY)
endfunction()
file(WRITE "${WORK}/provider.vyx" [=[module args.provider;
pub fn arguments() -> (i32, **u8) { return getArgs(); }
]=])
run("${COMPILER}" "${WORK}/provider.vyx" --emit=vyi -o "${WORK}/provider.vyi")
run("${COMPILER}" "${WORK}/provider.vyx" --emit=obj -o "${WORK}/provider.o")
foreach(entry IN ITEMS plain explicit)
    if(entry STREQUAL plain)
        set(params "")
        set(check "")
    else()
        set(params "argc: i32, argv: rawptr")
        set(check "if (argc == 0) { return 23; }
    if (argc != a.0 || argv != a.1 as rawptr || main(0, argv) != 23) { return 6; }")
    endif()
    file(WRITE "${WORK}/client.vyx" "use args.provider;
extern \"C\" { fn strchr(s: *u8, c: i32) -> *u8; }
fn main(${params}) -> i32 {
    let a = arguments();
    let b = getArgs();
    if (a.0 != 3 || b.0 != 3 || a.1 != b.1) { return 1; }
    ${check}
    let first = ptr_read(ptr_offset(a.1, 1));
    let empty = ptr_read(ptr_offset(a.1, 2));
    if (ptr_read(first) != 65u8 || ptr_read(ptr_offset(first, 1)) != 32u8 ||
        ptr_read(ptr_offset(first, 2)) != 66u8 || ptr_read(ptr_offset(first, 3)) != 0u8) { return 2; }
    if (ptr_read(empty) != 0u8) { return 3; }
    if (ptr_read(ptr_offset(a.1, 3)) != strchr(first, 90)) { return 4; }
    if (ptr_read(ptr_read(a.1)) == 0u8) { return 5; }
    return 42;
}")
    run("${COMPILER}" "${WORK}/client.vyx" --interface "${WORK}/provider.vyi" --emit=obj -o "${WORK}/client.o")
    run("${CLANG}" "${WORK}/client.o" "${WORK}/provider.o" -o "${WORK}/${entry}${EXE}")
    execute_process(COMMAND "${WORK}/${entry}${EXE}" "A B" "" RESULT_VARIABLE result)
    if(NOT result STREQUAL "42")
        message(FATAL_ERROR "${entry} entry returned ${result}, expected 42")
    endif()
endforeach()
file(WRITE "${WORK}/bad.vyx" "fn main()->i32 { let args = getArgs(1); return args.0; }")
execute_process(COMMAND "${COMPILER}" "${WORK}/bad.vyx" RESULT_VARIABLE result ERROR_VARIABLE error OUTPUT_QUIET)
if(result STREQUAL "0" OR NOT error MATCHES "getArgs expects no arguments")
    message(FATAL_ERROR "Expected arity diagnostic, got ${result}: ${error}")
endif()
