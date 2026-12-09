file(MAKE_DIRECTORY "${WORK}")
file(WRITE "${WORK}/device.ll" "define void @answer(ptr %dest) {\n  store i32 42, ptr %dest\n  ret void\n}\n")
execute_process(COMMAND "${CLANG}" --target=nvptx64-nvidia-cuda -march=sm_75 -Wno-override-module
    -emit-llvm -x ir -c "${WORK}/device.ll" -o "${WORK}/device.bc" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" ptx-link --clang "${CLANG}" --flag --target=nvptx64-nvidia-cuda
    --flag -march=sm_75 --kernel answer --save-llvm "${WORK}/linked.ll"
    -o "${WORK}/device.ptx" "${WORK}/device.bc" COMMAND_ERROR_IS_FATAL ANY)
file(READ "${WORK}/linked.ll" ir)
file(READ "${WORK}/device.ptx" ptx)
if(NOT ir MATCHES "ptx_kernel void @answer" OR NOT ptx MATCHES "\\.entry answer")
    message(FATAL_ERROR "missing kernel in linked LLVM IR or PTX")
endif()
execute_process(COMMAND "${COMPILER}" cuda-bundle "${ROOT}/tests/cuda/layout.ptx"
    -o "${WORK}/layout.h" --name sample COMMAND_ERROR_IS_FATAL ANY)
set(libs)
if(CMAKE_HOST_SYSTEM_NAME STREQUAL "Linux")
    list(APPEND libs -ldl)
endif()
execute_process(COMMAND "${CLANG}" -std=c11 "-I${ROOT}/runtime/cuda" "-I${WORK}"
    "${ROOT}/tests/cuda/launch.c" ${libs} -o "${WORK}/probe${EXE}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${WORK}/probe${EXE}" RESULT_VARIABLE status)
if(status STREQUAL "77")
    message(STATUS "Validated compiled kernel layout; no CUDA driver/device for execution")
elseif(NOT status STREQUAL "0")
    message(FATAL_ERROR "CUDA bundle or launch failed: ${status}")
endif()
file(WRITE "${WORK}/invalid.ptx" ".version 7.0\n.entry bad(.param .align 3 .b8 x[2]){ret;}")
file(SHA256 "${WORK}/layout.h" before)
execute_process(COMMAND "${COMPILER}" cuda-bundle "${WORK}/invalid.ptx"
    -o "${WORK}/layout.h" --name sample RESULT_VARIABLE status ERROR_VARIABLE diagnostic)
file(SHA256 "${WORK}/layout.h" after)
if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "power of two" OR NOT before STREQUAL after)
    message(FATAL_ERROR "malformed input replaced bundle or produced wrong diagnostic: ${diagnostic}")
endif()
