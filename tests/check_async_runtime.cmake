execute_process(COMMAND "${CLANG}" -std=c11 -O2 "${CMAKE_CURRENT_LIST_DIR}/async_runtime.c"
    "${RUNTIME}" -o "${OUTPUT}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${OUTPUT}" TIMEOUT 10 COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${OUTPUT}" cycle TIMEOUT 10 RESULT_VARIABLE status ERROR_VARIABLE diagnostic)
if(status STREQUAL "0" OR NOT diagnostic MATCHES "cyclic task wait")
    message(FATAL_ERROR "expected a task cycle diagnostic, got ${status}: ${diagnostic}")
endif()
