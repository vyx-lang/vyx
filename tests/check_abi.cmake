# Produce the caller independently with Clang's Itanium C++ ABI. On Windows
# select its GNU ABI for this header-free object, then use the native linker.
set(target)
if(CMAKE_HOST_WIN32)
    execute_process(COMMAND "${CLANG}" -dumpmachine OUTPUT_VARIABLE triple OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    string(REGEX REPLACE "-.*$" "" arch "${triple}")
    set(target "--target=${arch}-w64-windows-gnu")
endif()
set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/abi")
file(MAKE_DIRECTORY "${work}")
execute_process(COMMAND "${COMPILER}" "${SOURCE}/abi.vyx" --emit=obj -o "${work}/library.o" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CLANG}" ${target} -fno-exceptions -fno-rtti -c "${SOURCE}/abi.cpp" -o "${work}/caller.o" COMMAND_ERROR_IS_FATAL ANY)
file(WRITE "${work}/main.c" "int abi_check(void); int main(void) { return abi_check(); }\n")
execute_process(COMMAND "${CLANG}" "${work}/main.c" "${work}/caller.o" "${work}/library.o" -o "${work}/check${EXE}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${work}/check${EXE}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "Itanium C++ caller returned ${status}, expected 42")
endif()

execute_process(COMMAND "${COMPILER}" "${SOURCE}/c_exports.vyx" -O2 --emit=obj -o "${work}/c_provider.o"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CLANG}" -O2 "${SOURCE}/c_exports.c" "${work}/c_provider.o" -o "${work}/c_check${EXE}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${work}/c_check${EXE}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "C caller returned ${status}, expected 42")
endif()

execute_process(COMMAND "${COMPILER}" "${SOURCE}/c_exports.vyx" --emit=vyi -o "${work}/c_api.vyi"
    COMMAND_ERROR_IS_FATAL ANY)
file(WRITE "${work}/c_client.vyx" "module client; use c_api; fn main() -> i32 { return vyx_add(20, 22); }\n")
execute_process(COMMAND "${COMPILER}" "${work}/c_client.vyx" --interface "${work}/c_api.vyi" --emit=obj -o "${work}/c_client.o"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CLANG}" "${work}/c_client.o" "${work}/c_provider.o" -o "${work}/c_vyx${EXE}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${work}/c_vyx${EXE}" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "Vyx caller of an exported definition returned ${status}, expected 42")
endif()
