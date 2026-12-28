file(MAKE_DIRECTORY "${WORK}")
set(flags -std=c11 -O2)
if(NOT CMAKE_HOST_WIN32)
    list(APPEND flags -pthread)
endif()
set(inputs "${ROOT}/tests/compiler_threads_native.c" "${ROOT}/runtime/host/compiler_threads.c" "${ROOT}/stdlib/time/monotonic.c")
set(output "${WORK}/compiler-threads-native${EXE}")
execute_process(COMMAND "${CLANG}" ${flags} ${inputs} -o "${output}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${output}" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
# GNU/LLVM ELF linkers can inject a real, deterministic pthread_create
# failure without changing the production source or public runtime API.
if(CMAKE_HOST_SYSTEM_NAME STREQUAL "Linux")
    set(output "${WORK}/compiler-threads-failure${EXE}")
    execute_process(COMMAND "${CLANG}" ${flags} -DVYX_TEST_PTHREAD_FAILURE
        ${inputs} -Wl,--wrap=pthread_create -o "${output}" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${output}" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
endif()
