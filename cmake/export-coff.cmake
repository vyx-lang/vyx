# The project supplies precompiled Vyx objects. Clang's MSVC driver does not
# include their external symbols in the DLL import library automatically.
execute_process(COMMAND "${NM}" --export-symbols ${OBJECTS}
    OUTPUT_VARIABLE symbols COMMAND_ERROR_IS_FATAL ANY)
file(WRITE "${OUTPUT}.tmp" "EXPORTS\n${symbols}")
file(RENAME "${OUTPUT}.tmp" "${OUTPUT}")
