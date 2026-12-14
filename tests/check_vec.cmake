set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/vec")
file(MAKE_DIRECTORY "${work}")

set(program "${work}/test${EXE}")
execute_process(COMMAND "${CLANG}" -std=c11 -c "${ROOT}/tests/storage_threads.c" -o "${work}/threads.o"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" "${ROOT}/tests/vec.vyx" --interface "${BUFFERS}" --interface "${COLLECTIONS}"
    --link-obj "${work}/threads.o" --link-obj "${RUNTIME}" --emit=exe -o "${program}"
                COMMAND_ERROR_IS_FATAL ANY)
function(check expected message)
    execute_process(COMMAND "${program}" ${ARGN} RESULT_VARIABLE status
                    OUTPUT_VARIABLE out ERROR_VARIABLE err)
    string(STRIP "${err}" err)
    if(NOT status STREQUAL expected OR NOT err STREQUAL message OR NOT out STREQUAL "")
        message(FATAL_ERROR "expected ${expected} '${message}', got ${status} '${err}' (stdout '${out}')")
    endif()
endfunction()
check(42 "")
check(1 "buffer index out of range" x)
check(1 "invalid buffer handle" x x)
check(1 "invalid buffer length" x x x)
check(1 "cannot modify literal bytes" x x x x)
check(1 "invalid buffer range" x x x x x)
