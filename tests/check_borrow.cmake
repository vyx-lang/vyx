set(program "${CMAKE_CURRENT_BINARY_DIR}/test-borrow${EXE}")
execute_process(COMMAND "${COMPILER}" "${ROOT}/tests/borrow_checker.vyx"
    --module-source "${ROOT}/compiler/ownership/flow.vyx"
    --module-source "${ROOT}/compiler/ownership/checker.vyx"
    --interface "${BUFFERS}" --interface "${COLLECTIONS}" --link-obj "${RUNTIME}"
    --emit=exe -o "${program}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" COMMAND_ERROR_IS_FATAL ANY)

# The borrow graph accepts only the binding type it was created for.
file(WRITE "${program}.wrong.vyx" [[use vyxc.borrow;
use vyxc.buffers;
struct Local { slot: i32 }
struct Parameter { slot: i32 }
fn wrong(program: BorrowProgram<Local>, parameter: SymbolId<Parameter>) -> void {
    program.binding(parameter, false);
}
]])
execute_process(COMMAND "${COMPILER}" "${program}.wrong.vyx"
    --module-source "${ROOT}/compiler/ownership/flow.vyx"
    --module-source "${ROOT}/compiler/ownership/checker.vyx"
    --interface "${BUFFERS}" --interface "${COLLECTIONS}" --stop-after-sema
    OUTPUT_QUIET ERROR_VARIABLE diagnostic RESULT_VARIABLE result)
if(NOT result STREQUAL "1" OR NOT diagnostic MATCHES "wrong[.]vyx:6:.*E0301" OR
        NOT diagnostic MATCHES "Local" OR NOT diagnostic MATCHES "Parameter")
    message(FATAL_ERROR "Unexpected diagnostic for a mismatched borrow binding ID: ${result} ${diagnostic}")
endif()
