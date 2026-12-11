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

foreach(fixture IN ITEMS c_values c_callbacks c_userdata c_direct local_statics_threads)
    set(thread_flags)
    if(fixture STREQUAL "local_statics_threads" AND NOT CMAKE_HOST_WIN32)
        set(thread_flags -pthread)
    endif()
    execute_process(COMMAND "${CLANG}" ${thread_flags} -O2 -c "${SOURCE}/${fixture}.c" -o "${work}/${fixture}_native.o"
        COMMAND_ERROR_IS_FATAL ANY)
    set(vyx_sources "${fixture}")
    if(fixture STREQUAL "c_callbacks")
        # A second Vyx object also defines its own first C lambda.
        list(APPEND vyx_sources c_lambda_scalar)
    endif()
    foreach(level IN ITEMS 0 2)
        set(objects)
        foreach(unit IN LISTS vyx_sources)
            set(object "${work}/${unit}_vyx.o")
            if(level EQUAL 0)
                execute_process(COMMAND "${COMPILER}" "${SOURCE}/${unit}.vyx" --emit=obj -o "${object}"
                    COMMAND_ERROR_IS_FATAL ANY)
            else()
                set(llvm "${work}/${unit}_vyx.ll")
                # The SDK must produce fully lowered IR without compiling an auxiliary C unit.
                execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_CLANG=${work}/missing-clang"
                    "${COMPILER}" "${SOURCE}/${unit}.vyx" "-O${level}" --emit=llvm -o "${llvm}"
                    COMMAND_ERROR_IS_FATAL ANY)
                execute_process(COMMAND "${CLANG}" -O2 -c -x ir "${llvm}" -o "${object}"
                    COMMAND_ERROR_IS_FATAL ANY)
            endif()
            list(APPEND objects "${object}")
        endforeach()
        execute_process(COMMAND "${CLANG}" ${thread_flags} "${work}/${fixture}_native.o" ${objects} "${RUNTIME}" -o "${work}/${fixture}${EXE}"
            COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${work}/${fixture}${EXE}" RESULT_VARIABLE status TIMEOUT 15)
        if(NOT status STREQUAL "42")
            message(FATAL_ERROR "${fixture} interoperability at -O${level} returned ${status}, expected 42")
        endif()
    endforeach()
endforeach()

set(lowered "${work}/c_values.lowered.mlir")
set(roundtrip "${work}/c_values.roundtrip.ll")
set(sdk "${CMAKE_COMMAND}" -E env "VYX_CLANG=${work}/missing-clang")
execute_process(COMMAND ${sdk} "${COMPILER}" "${SOURCE}/c_values.vyx" --emit=lowered-mlir -o "${lowered}"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${lowered}" mlir)
if(mlir MATCHES "vyx[.]cabi[.](imports|exports)" OR NOT mlir MATCHES "llvm[.]sret")
    message(FATAL_ERROR "Lowered MLIR should carry the native C ABI signature")
endif()
execute_process(COMMAND ${sdk} "${COMPILER}" opt "${lowered}" --passes "builtin.module()" --emit=llvm -o "${roundtrip}"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${roundtrip}" llvm)
if(NOT llvm MATCHES "call void @c_batch[(]ptr sret" OR llvm MATCHES "__vyx_cfn_type_")
    message(FATAL_ERROR "LLVM translation did not transfer C ABI call attributes")
endif()
execute_process(COMMAND "${CLANG}" -c -x ir "${roundtrip}" -o "${work}/c_values_roundtrip.o"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CLANG}" "${work}/c_values_native.o" "${work}/c_values_roundtrip.o" "${RUNTIME}"
    -o "${work}/c_values_roundtrip${EXE}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${work}/c_values_roundtrip${EXE}" RESULT_VARIABLE status TIMEOUT 15)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "Round-tripped C ABI program returned ${status}, expected 42")
endif()

# MLIR 18 restricts its stack alignment attribute to pointer parameters.
# AAPCS64 also requires it on homogeneous floating-point aggregate values.
set(arm_llvm "${work}/c_values-aarch64.ll")
execute_process(COMMAND ${sdk} "VYX_TARGET_TRIPLE=aarch64-unknown-linux-gnu"
    "VYX_TARGET_LAYOUT=64,8,1,2,4,8,4,8,0" "${COMPILER}" "${SOURCE}/c_values.vyx"
    --emit=llvm -o "${arm_llvm}" COMMAND_ERROR_IS_FATAL ANY)
file(READ "${arm_llvm}" arm_ir)
string(REGEX MATCHALL [=[@c_point\(\[2 x double\] alignstack\(8\)]=] aligned_points "${arm_ir}")
list(LENGTH aligned_points aligned_point_count)
if(NOT aligned_point_count EQUAL 2)
    message(FATAL_ERROR "AAPCS64 floating-point aggregate requires stack alignment at declaration and call")
endif()
