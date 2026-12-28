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
elseif(MODE STREQUAL "serial_jobs")
    set(project_dir "${WORK}/project")
    file(MAKE_DIRECTORY "${project_dir}")
    configure_file("${SOURCE}/jobs.vyx" "${project_dir}/app.vyx" COPYONLY)
    configure_file("${SOURCE}/jobs_allocator.c" "${project_dir}/allocator.c" COPYONLY)
    file(WRITE "${project_dir}/Vyx.toml" [=[
[project]
name = "wasm-serial-jobs"
default = "app"
[dependencies]
sync = { sdk = "std:sync", target = "serial_jobs" }
[targets.app]
kind = "wasm"
sources = ["app.vyx", "allocator.c"]
deps = ["sync"]
exports = ["exercise", "allocator_probe", "heap_overflow"]
]=])
    execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_CMAKE=${CMAKE_COMMAND}" "VYX_NINJA=${NINJA}"
        "VYX_CLANG=${CLANG}" "VYX_WASM_LD=${WASM_LD}" "VYX_STDLIB=${SOURCE}/../../stdlib"
        "${COMPILER}" build --artifact-file artifact.txt
        WORKING_DIRECTORY "${project_dir}" COMMAND_ERROR_IS_FATAL ANY)
    file(READ "${project_dir}/artifact.txt" artifact)
    string(STRIP "${artifact}" artifact)
    execute_process(COMMAND "${NODE}" "${SOURCE}/jobs.mjs" "${artifact}" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
elseif(MODE STREQUAL "serial_async")
    set(project_dir "${WORK}/project")
    file(MAKE_DIRECTORY "${project_dir}")
    configure_file("${SOURCE}/async.vyx" "${project_dir}/app.vyx" COPYONLY)
    file(WRITE "${project_dir}/Vyx.toml" [=[
[project]
name = "wasm-serial-async"
default = "app"
[dependencies]
tasks = { sdk = "std:tasks", target = "serial" }
sync = { sdk = "std:sync", target = "serial_jobs" }
[targets.app]
kind = "wasm"
sources = ["app.vyx"]
deps = ["tasks","sync"]
exports = ["exercise", "host_begin", "host_time", "host_next", "host_poll", "host_count"]
]=])
    execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_CMAKE=${CMAKE_COMMAND}" "VYX_NINJA=${NINJA}"
        "VYX_CLANG=${CLANG}" "VYX_WASM_LD=${WASM_LD}" "VYX_STDLIB=${SOURCE}/../../stdlib"
        "${COMPILER}" build --artifact-file artifact.txt
        WORKING_DIRECTORY "${project_dir}" COMMAND_ERROR_IS_FATAL ANY)
    file(READ "${project_dir}/artifact.txt" artifact)
    string(STRIP "${artifact}" artifact)
    execute_process(COMMAND "${NODE}" "${SOURCE}/async.mjs" "${artifact}" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
    foreach(modifier IN ITEMS parallel "movable parallel")
        file(WRITE "${project_dir}/unsupported.vyx" "module unsupported; use std.tasks; ${modifier} async fn bad()->i32 { yieldNow(); return 42; }")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env
            "VYX_TARGET_TRIPLE=wasm32-unknown-unknown" "VYX_TARGET_LAYOUT=32,4,1,2,4,8,4,8,0"
            "${COMPILER}" "${project_dir}/unsupported.vyx" --emit=mlir "-o" "${project_dir}/unsupported.mlir"
            RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE error)
        if(status EQUAL 0 OR NOT "${output}${error}" MATCHES "bare WebAssembly async requires")
            message(FATAL_ERROR "Expected explicit bare WebAssembly rejection for '${modifier}': ${output}${error}")
        endif()
    endforeach()
elseif(MODE MATCHES "^(local_statics|shared_statics|text_views)$")
    set(target wasm32-unknown-unknown)
    set(compile_flags)
    set(target_flags "[]")
    set(link_flags --no-entry)
    set(probe "${SOURCE}/probe.mjs" "${MODE}")
    if(MODE STREQUAL "text_views")
        list(APPEND link_flags --export=scalar --export=checked_count)
    elseif(MODE STREQUAL "shared_statics")
        set(compile_flags -matomics -mbulk-memory)
        set(target_flags "[\"-matomics\",\"-mbulk-memory\"]")
        list(APPEND link_flags --shared-memory --import-memory --initial-memory=2097152 --max-memory=2097152
            --allow-undefined --export=__stack_pointer --export=__heap_base --export=read_once --export=try_read --export=recurse)
        set(probe "${SOURCE}/shared_statics.mjs")
    else()
        list(APPEND link_flags --export=__wasm_call_ctors --export=bump --export=init_count
            --export=try_init --export=retry_count --export=recurse)
    endif()
    foreach(level IN ITEMS 0 2)
        set(out "${WORK}/${MODE}-O${level}")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env
            "VYX_TARGET_TRIPLE=${target}" "VYX_TARGET_LAYOUT=32,4,1,2,4,8,4,8,0"
            "VYX_TARGET_FLAGS=${target_flags}"
            "${COMPILER}" "${SOURCE}/${MODE}.vyx" "--mir-opt=${level}" --emit=llvm -o "${out}.ll"
            COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${CLANG}" "--target=${target}" ${compile_flags} "-O${level}" -Wno-override-module
            -c "${out}.ll" -o "${out}.o" COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${WASM_LD}" ${link_flags} "${out}.o" -o "${out}.wasm" COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${NODE}" ${probe} "${out}.wasm" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
    endforeach()
    if(MODE STREQUAL "shared_statics" AND NINJA)
        set(project_dir "${WORK}/project")
        file(MAKE_DIRECTORY "${project_dir}")
        configure_file("${SOURCE}/shared_statics.vyx" "${project_dir}/shared_statics.vyx" COPYONLY)
        file(WRITE "${project_dir}/Vyx.toml" [=[
[project]
name = "shared-statics"

[targets.shared]
kind = "wasm"
sources = ["shared_statics.vyx"]
exports = ["__stack_pointer", "__heap_base", "read_once", "try_read", "recurse"]
link_args = ["--shared-memory", "--import-memory", "--initial-memory=2097152", "--max-memory=2097152", "--allow-undefined"]
]=])
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_CMAKE=${CMAKE_COMMAND}" "VYX_NINJA=${NINJA}"
            "VYX_CLANG=${CLANG}" "VYX_WASM_LD=${WASM_LD}"
            "${COMPILER}" build --target shared --artifact-file artifact.txt
            WORKING_DIRECTORY "${project_dir}" COMMAND_ERROR_IS_FATAL ANY)
        file(READ "${project_dir}/artifact.txt" artifact)
        string(STRIP "${artifact}" artifact)
        execute_process(COMMAND "${NODE}" ${probe} "${artifact}" TIMEOUT 30 COMMAND_ERROR_IS_FATAL ANY)
    endif()
else()
    set(out "${WORK}/command.wasm")
    foreach(body IN ITEMS "fn main() -> i32 { return 42; }"
        "fn main(argc: i32, argv: rawptr) -> i32 { return argc + 40; }"
        "fn main() -> i32 { let (argc, argv) = getArgs(); return argc + 40; }")
        file(WRITE "${WORK}/command.vyx" "${body}\n")
        execute_process(COMMAND "${COMPILER}" web "${MODE}" "${WORK}/command.vyx" --sysroot "${SYSROOT}" -o "${out}"
            COMMAND_ERROR_IS_FATAL ANY)
        execute_process(COMMAND "${NODE}" "${SOURCE}/probe.mjs" "${MODE}" "${out}" COMMAND_ERROR_IS_FATAL ANY)
    endforeach()
endif()
