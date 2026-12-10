cmake_minimum_required(VERSION 3.20)
set(ENV{VYX_PYTHON} "${WORK}/unavailable-python")
file(MAKE_DIRECTORY "${WORK}")
if(MODE STREQUAL "webgpu")
    set(out "${WORK}/site")
    execute_process(COMMAND "${COMPILER}" web webgpu "${SOURCE}/triangle.vyx" --shader "${SOURCE}/triangle.wgsl"
        -O2 -o "${out}" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${NODE}" "${SOURCE}/probe.mjs" webgpu "${out}/app.wasm" COMMAND_ERROR_IS_FATAL ANY)
    if(BROWSER)
        execute_process(COMMAND "${NODE}" "${SOURCE}/browser.mjs" "${BROWSER}" "${out}" COMMAND_ERROR_IS_FATAL ANY)
    endif()
elseif(MODE STREQUAL "local_statics")
    set(target wasm32-unknown-unknown)
    foreach(level IN ITEMS 0 2)
        set(out "${WORK}/local-statics-O${level}")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env
            "VYX_TARGET_TRIPLE=${target}" "VYX_TARGET_LAYOUT=32,4,1,2,4,8,4,8,0"
            "${COMPILER}" "${SOURCE}/local_statics.vyx" "--mir-opt=${level}" --emit=llvm -o "${out}.ll"
            COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${CLANG}" "--target=${target}" "-O${level}" -Wno-override-module
            -c "${out}.ll" -o "${out}.o" COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${WASM_LD}" --no-entry --export=__wasm_call_ctors --export=bump --export=init_count
            --export=try_init --export=retry_count --export=recurse "${out}.o" -o "${out}.wasm" COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${NODE}" "${SOURCE}/probe.mjs" local_statics "${out}.wasm" COMMAND_ERROR_IS_FATAL ANY)
    endforeach()
else()
    set(out "${WORK}/command.wasm")
    foreach(body IN ITEMS "fn main() -> i32 { return 42; }" "fn main(argc: i32, argv: rawptr) -> i32 { return argc + 40; }")
        file(WRITE "${WORK}/command.vyx" "${body}\n")
        execute_process(COMMAND "${COMPILER}" web "${MODE}" "${WORK}/command.vyx" --sysroot "${SYSROOT}" -o "${out}"
            COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${NODE}" "${SOURCE}/probe.mjs" "${MODE}" "${out}" COMMAND_ERROR_IS_FATAL ANY)
    endforeach()
endif()
