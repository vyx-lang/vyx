set(program "${CMAKE_CURRENT_BINARY_DIR}/test-borrow${EXE}")
execute_process(COMMAND "${COMPILER}" "${ROOT}/tests/borrow_checker.vyx"
    --module-source "${ROOT}/compiler/ownership/flow.vyx"
    --module-source "${ROOT}/compiler/ownership/checker.vyx"
    --interface "${BUFFERS}" --interface "${COLLECTIONS}" --link-obj "${RUNTIME}"
    --emit=exe -o "${program}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" COMMAND_ERROR_IS_FATAL ANY)
