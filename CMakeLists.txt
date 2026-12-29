cmake_minimum_required(VERSION 3.20)
project(Vyxc LANGUAGES NONE)

set(VYX_DAP_ADAPTER "" CACHE FILEPATH "Optional installed native DAP adapter executable for real process tests")
set(VYX_DAP_BACKEND "lldb" CACHE STRING "Native DAP test backend: lldb or gdb")
option(VYX_RUN_CUDA_HARDWARE_TESTS "Execute CUDA tests on a real GPU (otherwise compile/assemble only)" OFF)
set(cuda_hardware_args)
set(VYX_CUDA_HARDWARE_ARCH "" CACHE STRING "Exact installed CUDA architecture for optional architecture-specific hardware tests")
set(cuda_exact_hardware_args)
set(cuda_fp8_hardware_args)
set(cuda_arch_hardware_args)
if(VYX_RUN_CUDA_HARDWARE_TESTS)
    if(VYX_CUDA_HARDWARE_ARCH MATCHES "^sm_(80|120)$")
        list(APPEND cuda_exact_hardware_args --hardware "${VYX_CUDA_HARDWARE_ARCH}")
    endif()
    if(VYX_CUDA_HARDWARE_ARCH MATCHES "^sm_(89|90|100|120)$")
        list(APPEND cuda_fp8_hardware_args --hardware)
    endif()
    if(VYX_CUDA_HARDWARE_ARCH STREQUAL "sm_120")
        list(APPEND cuda_arch_hardware_args --hardware)
    endif()
endif()
if(VYX_RUN_CUDA_HARDWARE_TESTS)
    list(APPEND cuda_hardware_args --hardware)
endif()

set(VYX_LLVM_BIN "" CACHE PATH "LLVM/MLIR tools directory")
foreach(pair IN ITEMS "VYX_MLIR_OPT|mlir-opt" "VYX_MLIR_TRANSLATE|mlir-translate" "VYX_CLANG|clang")
    string(REPLACE "|" ";" pair "${pair}")
    list(GET pair 0 var)
    list(GET pair 1 tool)
    find_program(${var} NAMES ${tool} ${tool}-18 HINTS "${VYX_LLVM_BIN}" REQUIRED)
endforeach()

set(bin "${CMAKE_CURRENT_BINARY_DIR}")
include(compiler/sources.cmake)
set(source)
set(compiler_inputs)
foreach(part IN LISTS vyx_compiler_sources)
    list(APPEND source "${CMAKE_CURRENT_SOURCE_DIR}/compiler/${part}")
endforeach()
set(version_source "${bin}/compiler-version.vyx")
list(APPEND source "${version_source}")
set(compiler_inputs ${source} vyx_compiler_version)
foreach(part IN LISTS vyx_import_sources)
    set(path "${CMAKE_CURRENT_SOURCE_DIR}/compiler/${part}")
    list(APPEND source --module-source "${path}")
    list(APPEND compiler_inputs "${path}")
endforeach()

set(time_source "${CMAKE_CURRENT_SOURCE_DIR}/stdlib/time/clock.vyx")
list(APPEND source --module-source "${time_source}")
list(APPEND compiler_inputs "${time_source}")

if(CMAKE_HOST_WIN32)
    set(exe .exe)
    set(obj .obj)
    set(repro -mno-incremental-linker-compatible)
else()
    set(obj .o)
endif()
set(VYX_RUNTIME "${bin}/vyx_runtime.a")
enable_language(CXX)
include(cmake/MlirSdk.cmake)
include(cmake/NativeAsync.cmake)
# Recheck Git even after a commit that changed no compiler files. configure_file
# keeps the generated input's timestamp stable when the identity is unchanged.
add_custom_target(vyx_compiler_version
    COMMAND "${CMAKE_COMMAND}" "-DOUTPUT=${version_source}" "-DCLANG=${VYX_CLANG}"
        "-DLLVM_VERSION=${LLVM_PACKAGE_VERSION}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/CompilerVersion.cmake"
    BYPRODUCTS "${version_source}" VERBATIM)
execute_process(COMMAND "${VYX_CLANG}" -print-target-triple OUTPUT_VARIABLE VYX_HOST_TRIPLE
    OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
set(host_target_probe "${bin}/host-target.c")
file(CONFIGURE OUTPUT "${host_target_probe}" CONTENT "const int vyx_host_target = 1;\n" NEWLINE_STYLE LF)
execute_process(COMMAND "${VYX_CLANG}" -S -emit-llvm "${host_target_probe}" -o -
    OUTPUT_VARIABLE host_target_ir COMMAND_ERROR_IS_FATAL ANY)
string(REGEX MATCH "target datalayout = \"([^\"]+)\"" host_layout_line "${host_target_ir}")
set(VYX_HOST_LLVM_LAYOUT "${CMAKE_MATCH_1}")
if(NOT VYX_HOST_LLVM_LAYOUT)
    message(FATAL_ERROR "Clang did not report the host LLVM data layout")
endif()
find_program(VYX_LLI NAMES lli lli-18 HINTS "${VYX_LLVM_BIN}")
if(NOT VYX_LLI)
    set(VYX_LLI lli)
endif()
find_program(VYX_AR NAMES llvm-ar llvm-ar-18 ar HINTS "${VYX_LLVM_BIN}" REQUIRED)
get_filename_component(clang_dir "${VYX_CLANG}" DIRECTORY)
get_filename_component(clang_program "${VYX_CLANG}" NAME)
string(REPLACE clang wasm-ld wasm_linker_name "${clang_program}")
find_program(VYX_WASM_LD NAMES "${wasm_linker_name}" wasm-ld wasm-ld-18 HINTS "${clang_dir}" "${VYX_LLVM_BIN}")
if(NOT VYX_WASM_LD)
    set(VYX_WASM_LD wasm-ld)
endif()
add_custom_command(OUTPUT "${bin}/tomlc99${obj}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro}
            -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/vendor/tomlc99/toml.c" -o "${bin}/tomlc99${obj}"
    DEPENDS runtime/vendor/tomlc99/toml.c runtime/vendor/tomlc99/toml.h VERBATIM)
add_custom_command(OUTPUT "${bin}/compiler_threads${obj}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 ${repro}
            -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/host/compiler_threads.c" -o "${bin}/compiler_threads${obj}"
    DEPENDS runtime/host/compiler_threads.c stdlib/time/monotonic.h VERBATIM)
add_custom_command(OUTPUT "${bin}/editor_process${obj}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro}
            -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/host/editor_process.c" -o "${bin}/editor_process${obj}"
    DEPENDS runtime/host/editor_process.c runtime/host/dap_windows.h VERBATIM)
add_custom_command(OUTPUT "${bin}/lsp_catalog${obj}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro}
            -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/host/lsp_catalog.c" -o "${bin}/lsp_catalog${obj}"
    DEPENDS runtime/host/lsp_catalog.c VERBATIM)
add_custom_command(OUTPUT "${bin}/memory${obj}"
    COMMAND "${VYX_MLIR_OPT}" "${CMAKE_CURRENT_SOURCE_DIR}/runtime/memory.mlir"
            --convert-arith-to-llvm --convert-func-to-llvm --reconcile-unrealized-casts -o memory.lowered.mlir
    COMMAND "${VYX_MLIR_TRANSLATE}" --mlir-to-llvmir memory.lowered.mlir -o memory.ll
    COMMAND "${VYX_CLANG}" -O2 -Wno-override-module ${repro} -c memory.ll -o "memory${obj}"
    DEPENDS runtime/memory.mlir VERBATIM)
function(vyx_archive output)
    add_custom_command(OUTPUT "${output}"
        COMMAND "${CMAKE_COMMAND}" -E rm -f "${output}"
        COMMAND "${VYX_AR}" rcs "${output}" ${ARGN}
        DEPENDS ${ARGN} VERBATIM)
endfunction()
add_custom_command(OUTPUT "${bin}/standard_time${obj}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 ${repro}
            -c "${CMAKE_CURRENT_SOURCE_DIR}/stdlib/time/monotonic.c" -o "${bin}/standard_time${obj}"
    DEPENDS stdlib/time/monotonic.c stdlib/time/monotonic.h VERBATIM)
set(compiler_runtime "${bin}/standard_time${obj}" "${bin}/memory${obj}" "${bin}/tomlc99${obj}" "${bin}/compiler_threads${obj}" "${bin}/editor_process${obj}" "${bin}/lsp_catalog${obj}")

set(VYX_SEED_COMPILER "" CACHE FILEPATH "Existing Vyx compiler for the first generation")
option(VYX_BOOTSTRAP_FROM_CPP "Build the initial seed from frozen C++ and Vyx sources" OFF)
option(VYX_BOOTSTRAP_FROM_SNAPSHOT "Use a checked-in MLIR snapshot for a fast local build" OFF)
if((VYX_BOOTSTRAP_FROM_CPP AND VYX_SEED_COMPILER) OR
   (VYX_BOOTSTRAP_FROM_SNAPSHOT AND (VYX_BOOTSTRAP_FROM_CPP OR VYX_SEED_COMPILER)))
    message(FATAL_ERROR "Choose only one explicit bootstrap source")
endif()

if(VYX_SEED_COMPILER)
    get_filename_component(seed "${VYX_SEED_COMPILER}" ABSOLUTE)
    if(NOT EXISTS "${seed}")
        message(FATAL_ERROR "VYX_SEED_COMPILER does not exist: ${seed}")
    endif()
else()
    set(lineage "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/lineage.txt")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${lineage}")
    file(STRINGS "${lineage}" transitions)
    list(FILTER transitions EXCLUDE REGEX "^([ \t]*#.*|[ \t]*)$")
    include(cmake/lineage.cmake)
    vyx_build_lineage()
endif()

set(compiler "${bin}/vyxc${exe}")
set(stage2 "${bin}/vyxc_stage2${exe}")
# The pinned compiler has native C FFI and builds this revision's runtime
# before linking the first compiler. It uses its own SDK for those compilations.
set(seed_environment "VYX_CLANG=${VYX_CLANG}")
set(seed_command "${CMAKE_COMMAND}" -E env ${seed_environment} "${seed}")
set(seed_inputs ${seed_target} "${seed}" "${VYX_CLANG}")
set(app_flags ${repro})
if(CMAKE_HOST_WIN32)
    set(async_platform windows)
    set(host_platform windows)
elseif(VYX_HOST_TRIPLE MATCHES "android")
    set(async_platform android)
    set(host_platform posix)
    list(APPEND app_flags -fPIC)
else()
    set(async_platform posix)
    set(host_platform posix)
    list(APPEND app_flags -fPIC)
endif()
set(prelude_inputs "${CMAKE_CURRENT_SOURCE_DIR}/stdlib/prelude/String.vyx"
    "${CMAKE_CURRENT_SOURCE_DIR}/stdlib/collections/vec.vyx")
configure_file(runtime/host/config.vyx.in host-config.vyx @ONLY)
add_custom_command(OUTPUT "${bin}/host-layout.vyx" BYPRODUCTS "${bin}/host-layout.ll"
    COMMAND "${VYX_CLANG}" -std=c11 -S -emit-llvm "${CMAKE_CURRENT_SOURCE_DIR}/runtime/host/layout.c" -o "${bin}/host-layout.ll"
    COMMAND "${CMAKE_COMMAND}" "-DINPUT=${bin}/host-layout.ll" "-DOUTPUT=${bin}/host-layout.vyx" "-DMODULE=vyxc.host"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/GenerateNativeLayout.cmake"
    DEPENDS runtime/host/layout.c cmake/GenerateNativeLayout.cmake "${VYX_CLANG}" VERBATIM)
set(collection_sources stdlib/collections/vec.vyx stdlib/collections/access.vyx stdlib/collections/dict.vyx)
list(TRANSFORM collection_sources PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")
set(collection_interface "${bin}/host-collections.vyi")
set(buffer_source "${CMAKE_CURRENT_SOURCE_DIR}/compiler/${vyx_buffer_source}")
set(buffer_interface "${bin}/host-buffers.vyi")
set(buffer_interfaces --interface "${collection_interface}" --interface "${buffer_interface}")
add_custom_command(OUTPUT "${collection_interface}"
    COMMAND ${seed_command} ${collection_sources} --emit=vyi -o "${collection_interface}"
    DEPENDS ${seed_inputs} ${collection_sources} VERBATIM)
add_custom_command(OUTPUT "${buffer_interface}"
    COMMAND ${seed_command} "${buffer_source}" --interface "${collection_interface}" --emit=vyi -o "${buffer_interface}"
    DEPENDS ${seed_inputs} "${buffer_source}" "${collection_interface}" VERBATIM)
list(APPEND source ${buffer_interfaces})
list(APPEND compiler_inputs "${buffer_interface}" "${collection_interface}")
set(host_sources runtime/host/process.vyx runtime/host/project_process.vyx runtime/host/debug_repair.vyx runtime/host/files.vyx runtime/host/settings.vyx runtime/host/mlir.vyx
    "runtime/host/process_${host_platform}.vyx" "runtime/host/files_${host_platform}.vyx")
list(TRANSFORM host_sources PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")
list(APPEND host_sources "${bin}/host-config.vyx" "${bin}/host-layout.vyx")
# Each producer owns its text ABI. Refresh the host-facing objects with the
# compiler that will use them, retaining the mother's low-level runtime only
# in the private boot archive. Never mutate an installed or pinned archive.
get_filename_component(seed_dir "${seed}" DIRECTORY)
set(VYX_SEED_RUNTIME "" CACHE FILEPATH "Override the runtime archive shipped with the seed compiler")
set(seed_archive "${seed_dir}/vyx_runtime.a")
set(seed_archive_deps)
if(VYX_SEED_RUNTIME)
    set(seed_archive "${VYX_SEED_RUNTIME}")
endif()
if(VYX_SEED_COMPILER OR VYX_SEED_RUNTIME)
    if(NOT EXISTS "${seed_archive}")
        message(FATAL_ERROR "Missing seed runtime ${seed_archive}. Set VYX_SEED_RUNTIME to the matching archive.")
    endif()
    list(APPEND seed_archive_deps "${seed_archive}")
endif()
set(boot_dir "${bin}/boot")
file(MAKE_DIRECTORY "${boot_dir}")
set(boot_runtime "${boot_dir}/vyx_runtime.a")
function(vyx_host_objects output directory)
    set(result)
    foreach(unit IN ITEMS host-collections buffers host)
        set(args)
        set(extra)
        if(unit STREQUAL "host-collections")
            set(inputs ${collection_sources})
        elseif(unit STREQUAL "buffers")
            set(inputs "${buffer_source}")
            set(args --interface "${collection_interface}")
            set(extra "${collection_interface}")
        else()
            set(inputs ${host_sources})
            set(args ${buffer_interfaces})
            set(extra "${buffer_interface}" "${collection_interface}")
        endif()
        set(ir "${directory}/${unit}.ll")
        set(object "${directory}/${unit}${obj}")
        add_custom_command(OUTPUT "${object}" BYPRODUCTS "${ir}"
            COMMAND ${producer_command} ${inputs} ${args} --emit=llvm -o "${ir}"
            COMMAND "${VYX_CLANG}" ${app_flags} -Wno-override-module -O2 -c "${ir}" -o "${object}"
            DEPENDS ${producer_inputs} ${inputs} ${extra} VERBATIM)
        list(APPEND result "${object}")
    endforeach()
    set(${output} ${result} PARENT_SCOPE)
endfunction()

set(producer_command ${seed_command})
set(producer_inputs ${seed_inputs})
vyx_host_objects(boot_objects "${boot_dir}")
add_custom_command(OUTPUT "${boot_runtime}"
    COMMAND "${CMAKE_COMMAND}" -E copy "${seed_archive}" "${boot_runtime}"
    # Keep the seed's memory object with its matching text implementation.
    COMMAND "${VYX_AR}" rcs "${boot_runtime}" "${bin}/tomlc99${obj}" "${bin}/compiler_threads${obj}" "${bin}/editor_process${obj}" "${bin}/lsp_catalog${obj}" "${bin}/standard_time${obj}" ${boot_objects}
    DEPENDS ${seed_inputs} ${seed_archive_deps} "${bin}/tomlc99${obj}" "${bin}/compiler_threads${obj}" "${bin}/editor_process${obj}" "${bin}/lsp_catalog${obj}" "${bin}/standard_time${obj}" ${boot_objects} VERBATIM)
add_custom_target(vyx_boot_runtime DEPENDS "${boot_runtime}")
add_custom_command(OUTPUT "${compiler}"
    COMMAND "${CMAKE_COMMAND}" -E env ${seed_environment} "VYX_RUNTIME=${boot_runtime}"
        "${seed}" ${source} --emit=exe -o "${compiler}"
    DEPENDS ${seed_inputs} ${compiler_inputs} "${boot_runtime}" VERBATIM)
vyx_build_mlir(vyx_mlir_bootstrap "${seed}" "${boot_runtime}" DEPENDS ${seed_inputs})

set(producer_environment ${seed_environment} "VYX_MLIR_LIBRARY=$<TARGET_FILE:vyx_mlir_bootstrap>")
set(producer_command "${CMAKE_COMMAND}" -E env ${producer_environment} "${compiler}")
set(producer_inputs "${compiler}" "${VYX_CLANG}" vyx_mlir_bootstrap ${prelude_inputs})
vyx_host_objects(host_objects "${bin}")
vyx_build_async(app_runtime "${compiler}" "${VYX_CLANG}" "${CMAKE_CURRENT_SOURCE_DIR}/runtime"
    "${bin}/async${obj}" "${async_platform}" FLAGS ${app_flags}
    ENVIRONMENT ${producer_environment} DEPENDS ${producer_inputs})
foreach(unit IN ITEMS text heap console streams panic statics)
    add_custom_command(OUTPUT "${bin}/${unit}${obj}" BYPRODUCTS "${bin}/${unit}.ll"
        COMMAND ${producer_command} "${CMAKE_CURRENT_SOURCE_DIR}/runtime/${unit}.vyx" --emit=llvm -o "${bin}/${unit}.ll"
        COMMAND "${VYX_CLANG}" ${app_flags} -Wno-override-module -O2 -c "${bin}/${unit}.ll" -o "${bin}/${unit}${obj}"
        DEPENDS ${producer_inputs} "runtime/${unit}.vyx" VERBATIM)
    list(APPEND app_runtime "${bin}/${unit}${obj}")
endforeach()
vyx_archive("${VYX_RUNTIME}" ${compiler_runtime} ${host_objects} ${app_runtime})
add_custom_target(vyx_mlir_runtime DEPENDS "${VYX_RUNTIME}")
vyx_build_mlir(vyx_mlir "${compiler}" "${VYX_RUNTIME}" BOOTSTRAP_SDK vyx_mlir_bootstrap DEPENDS ${prelude_inputs})
add_custom_target(Vyxc ALL DEPENDS "${compiler}" "${VYX_RUNTIME}")
add_dependencies(Vyxc vyx_mlir)

add_custom_command(OUTPUT "${stage2}"
    COMMAND "${compiler}" ${source} --emit=exe -o "${stage2}"
    DEPENDS "${compiler}" ${compiler_inputs} "${VYX_RUNTIME}" vyx_mlir VERBATIM)
# Run each compiler invocation separately. Ninja on Windows otherwise combines
# the four complete module lists into one cmd.exe command line.
foreach(generation IN ITEMS 1 2)
    if(generation EQUAL 1)
        set(stage_compiler "${compiler}")
    else()
        set(stage_compiler "${stage2}")
    endif()
    foreach(format IN ITEMS mlir obj)
        if(format STREQUAL "mlir")
            set(extension .mlir)
        else()
            set(extension "${obj}")
        endif()
        set(output "${bin}/stage${generation}${extension}")
        add_custom_command(OUTPUT "${output}"
            COMMAND "${stage_compiler}" ${source} "--emit=${format}" -o "${output}"
            DEPENDS "${stage_compiler}" ${compiler_inputs} "${VYX_RUNTIME}" vyx_mlir VERBATIM)
    endforeach()
endforeach()
add_custom_target(bootstrap
    COMMAND "${CMAKE_COMMAND}" -E compare_files stage1.mlir stage2.mlir
    COMMAND "${CMAKE_COMMAND}" -E compare_files stage1${obj} stage2${obj}
    DEPENDS "${bin}/stage1.mlir" "${bin}/stage2.mlir" "${bin}/stage1${obj}" "${bin}/stage2${obj}" VERBATIM)
# The SDK ships the host task arena beside both compiler stages. User
# programs link their target runtime independently of this host library.
include(CTest)
add_subdirectory(runtime/parallel)
set_source_files_properties("${bin}/standard_time${obj}" PROPERTIES GENERATED TRUE EXTERNAL_OBJECT TRUE)
add_executable(vyx-jobs cmake/project/jobs.cpp "${bin}/standard_time${obj}")
target_link_libraries(vyx-jobs PRIVATE vyx_parallel)
target_compile_features(vyx-jobs PRIVATE cxx_std_17)
set_target_properties(vyx-jobs PROPERTIES BUILD_RPATH_USE_ORIGIN TRUE BUILD_RPATH "$ORIGIN/../lib" INSTALL_RPATH "$ORIGIN/../lib")
install(TARGETS vyx-jobs)
add_dependencies(bootstrap vyx-jobs)
add_dependencies(Vyxc vyx-jobs)
set_target_properties(vyx_parallel PROPERTIES
    ARCHIVE_OUTPUT_DIRECTORY "${bin}" LIBRARY_OUTPUT_DIRECTORY "${bin}" RUNTIME_OUTPUT_DIRECTORY "${bin}")
add_dependencies(Vyxc vyx_parallel)
add_dependencies(bootstrap vyx_parallel)
if(TARGET vyx_parallel_test)
    set_target_properties(vyx_parallel_test PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${bin}")
    add_dependencies(bootstrap vyx_parallel_test)
endif()
if(BUILD_TESTING)
    add_test(NAME runtime.async COMMAND "${CMAKE_COMMAND}" "-DCLANG=${VYX_CLANG}"
        "-DRUNTIME=${VYX_RUNTIME}" "-DOUTPUT=${bin}/async-runtime-test${exe}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_async_runtime.cmake")
    set_tests_properties(runtime.async PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_executable(vyx_memory_gate_test tests/memory_gate.cpp)
    target_compile_features(vyx_memory_gate_test PRIVATE cxx_std_17)
    add_test(NAME build.memory_gate COMMAND vyx_memory_gate_test)
    set_tests_properties(build.memory_gate PROPERTIES TIMEOUT 10)
    add_dependencies(bootstrap vyx_memory_gate_test)
    add_test(NAME driver.version COMMAND "${CMAKE_COMMAND}"
        "-DSTAGE1=${compiler}" "-DSTAGE2=${stage2}" "-DHOST=${VYX_HOST_TRIPLE}"
        "-DLLVM_VERSION=${LLVM_PACKAGE_VERSION}" "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_version.cmake")
    set_tests_properties(driver.version PROPERTIES FIXTURES_REQUIRED bootstrapped)
    if(IS_ABSOLUTE "${VYX_LLI}")
        add_test(NAME driver.interactive COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
            "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_interactive.cmake")
        set_tests_properties(driver.interactive PROPERTIES FIXTURES_REQUIRED bootstrapped)
    endif()
    find_program(VYX_TEST_NODE NAMES node nodejs)
    find_program(VYX_TEST_NINJA NAMES ninja ninja-build HINTS "${VYX_LLVM_BIN}")
    if(VYX_TEST_NINJA AND (WIN32 OR CMAKE_SYSTEM_NAME STREQUAL "Linux"))
        add_test(NAME build.cacao COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}" "-DCLANG=${VYX_CLANG}"
            "-DOUT=${bin}/cacao-clients" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cacao.cmake")
        set_tests_properties(build.cacao PROPERTIES FIXTURES_REQUIRED bootstrapped
            SKIP_REGULAR_EXPRESSION "Skipping Cacao GPU tests"
            ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
        add_test(NAME build.cacao_android COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}" "-DCLANG=${VYX_CLANG}"
            "-DOUT=${bin}/cacao-android" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cacao/android.cmake")
        set_tests_properties(build.cacao_android PROPERTIES FIXTURES_REQUIRED bootstrapped
            SKIP_REGULAR_EXPRESSION "Skipping Cacao Android"
            ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
    endif()
    find_program(VYX_TEST_WASM_LD NAMES wasm-ld wasm-ld-18 HINTS "${VYX_LLVM_BIN}")
    set(VYX_TEST_BROWSER "" CACHE FILEPATH "Chromium executable for testing WebGPU rendering")
    set(VYX_TEST_WASI_SYSROOT "$ENV{WASI_SDK_PATH}/share/wasi-sysroot" CACHE PATH "WASI sysroot for the Web SDK test")
    set(VYX_TEST_EMSCRIPTEN_SYSROOT "$ENV{EMSDK}/upstream/emscripten/cache/sysroot" CACHE PATH "Emscripten sysroot for the Web SDK test")
    if(VYX_TEST_NODE AND VYX_TEST_WASM_LD)
        foreach(mode IN ITEMS webgpu wasi emscripten local_statics shared_statics text_views serial_jobs serial_async)
            string(TOUPPER "${mode}" sdk)
            if(mode MATCHES "^(webgpu|local_statics|shared_statics|text_views|serial_jobs|serial_async)$" OR IS_DIRECTORY "${VYX_TEST_${sdk}_SYSROOT}/lib")
                add_test(NAME build.web.${mode} COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
                    "-DNODE=${VYX_TEST_NODE}" "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests/web"
                    "-DWORK=${bin}/test-output/web/${mode}" "-DMODE=${mode}"
                    "-DSYSROOT=${VYX_TEST_${sdk}_SYSROOT}" "-DBROWSER=${VYX_TEST_BROWSER}"
                    "-DCLANG=${VYX_CLANG}" "-DWASM_LD=${VYX_TEST_WASM_LD}" "-DNINJA=${VYX_TEST_NINJA}"
                    -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_web.cmake")
                set_tests_properties(build.web.${mode} PROPERTIES FIXTURES_REQUIRED bootstrapped)
            endif()
        endforeach()
    endif()
    add_test(NAME language.iterator_interface COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DCLANG=${VYX_CLANG}" "-DEXE=${exe}" "-DWORK=${bin}/test-output/iterator-interface"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_iterator_interface.cmake")
    set_tests_properties(language.iterator_interface PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME runtime.process_args COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DCLANG=${VYX_CLANG}" "-DEXE=${exe}" "-DWORK=${bin}/test-output/process-args"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_process_args.cmake")
    set_tests_properties(runtime.process_args PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME driver.pipeline COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" "-DTRANSLATE=${VYX_MLIR_TRANSLATE}" "-DCLANG=${VYX_CLANG}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_pipeline.cmake")
    set_tests_properties(driver.pipeline PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME driver.cuda_bundle COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DCLANG=${VYX_CLANG}" "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}" "-DEXE=${exe}"
        "-DWORK=${CMAKE_CURRENT_BINARY_DIR}/test-output/cuda-bundle"
        "-DHARDWARE=${VYX_RUN_CUDA_HARDWARE_TESTS}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_cuda_bundle.cmake")
    set_tests_properties(driver.cuda_bundle PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME build.compiler_threads_native COMMAND "${CMAKE_COMMAND}"
        "-DCLANG=${VYX_CLANG}" "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}"
        "-DWORK=${bin}/test-output/compiler-threads-native" "-DEXE=${exe}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_compiler_threads.cmake")
    set_tests_properties(build.compiler_threads_native PROPERTIES TIMEOUT 90)
    find_package(Python3 3.8 QUIET COMPONENTS Interpreter)
    if(Python3_Interpreter_FOUND)
        if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/.git")
            add_test(NAME docs.links COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/docs_links.py")
        endif()
        add_test(NAME build.compiler_parallel_frontend COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/compiler_parallel_frontend.py" --compiler "${stage2}")
        add_test(NAME build.compiler_parallel_ownership COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/compiler_parallel_ownership.py" --compiler "${stage2}")
        add_test(NAME build.compiler_symbol_index COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/compiler_symbol_index.py" --compiler "${stage2}"
            --collections "${collection_interface}" --buffers "${buffer_interface}")
        add_test(NAME build.mlir_parallel COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/mlir_parallel.py" "${stage2}")
        set_tests_properties(build.compiler_parallel_frontend build.compiler_parallel_ownership build.compiler_symbol_index build.mlir_parallel
            PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME driver.options COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/driver_options.py" --compiler "${stage2}")
        add_test(NAME driver.tools COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/cli_tools.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.doc COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/cli_doc.py" "${stage2}")
        add_test(NAME driver.fmt_corpus COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/fmt_corpus.py" --compiler "${stage2}" --root "${CMAKE_CURRENT_SOURCE_DIR}")
        add_test(NAME driver.lsp COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_polish COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_polish.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_concurrency COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_concurrency.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_catalog COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_catalog_scale.py" --compiler "${stage2}")
        add_test(NAME driver.lsp_positions COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_positions_scale.py" "${stage2}")
        add_test(NAME driver.lsp_semantic_scale COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_semantic_scale.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_semcache COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_semcache.py" --compiler "${stage2}")
        add_test(NAME driver.lsp_highlight COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_highlight.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_completion COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_completion.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_autoimport COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_autoimport.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_math_cuda COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_math_cuda.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        set_tests_properties(driver.lsp_math_cuda PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        add_test(NAME driver.lsp_rtti COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_rtti.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        set_tests_properties(driver.lsp_rtti PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        add_test(NAME driver.lsp_member_completion COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_member_completion.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_ufcs COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_ufcs.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME driver.lsp_ufcs_scale COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_ufcs_scale.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME build.format_macro COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/format_macro.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME build.range_borrow COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/range_borrow.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        add_test(NAME build.array_pointer_decay COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/array_pointer_decay.py" --compiler "${stage2}")
        add_test(NAME build.array_pointer_overload COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/array_pointer_overload.py" --compiler "${stage2}")
        add_test(NAME driver.lsp_array_pointer COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_array_pointer.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        set_tests_properties(build.array_pointer_decay build.array_pointer_overload PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 300)
        set_tests_properties(driver.lsp_array_pointer PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        add_test(NAME driver.lsp_integer_constraint COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/integer_constraint.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        set_tests_properties(driver.lsp_integer_constraint PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        add_test(NAME build.heap_array_initialization COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/heap_array_initialization.py" --compiler "${stage2}")
        add_test(NAME driver.lsp_array_initializer COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_array_initializer.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
        set_tests_properties(build.heap_array_initialization PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 360)
        set_tests_properties(driver.lsp_array_initializer PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        if(VYX_CLANG)
            add_test(NAME build.array_pointer_ffi COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/array_pointer_ffi.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(build.array_pointer_ffi PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 300)
            add_test(NAME build.numeric_mixed COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/numeric_mixed.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(build.numeric_mixed PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 360)
            add_test(NAME build.heap_count_cross COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/heap_count_cross.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(build.heap_count_cross PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 300)
        endif()
        set_tests_properties(driver.lsp_highlight driver.lsp_completion PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        set_tests_properties(driver.lsp_autoimport driver.lsp_member_completion driver.lsp_ufcs driver.lsp_ufcs_scale build.format_macro build.range_borrow PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 240)
        add_test(NAME driver.lsp_workspace_alias COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_workspace_alias.py" --compiler "${stage2}")
        set_tests_properties(driver.lsp_workspace_alias PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        set_tests_properties(driver.lsp_polish driver.lsp_concurrency driver.lsp_catalog driver.lsp_positions driver.lsp_semantic_scale driver.lsp_semcache PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        add_test(NAME driver.debug_info COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/debug_info.py" --compiler "${stage2}")
        set_tests_properties(driver.options driver.tools driver.doc driver.fmt_corpus driver.lsp driver.debug_info
            PROPERTIES FIXTURES_REQUIRED bootstrapped)
        # The cross-debug test performs a real freestanding ARM64 Mach-O link
        # and validates its dSYM on a Linux host, without an Apple SDK or device.
        if(CMAKE_HOST_SYSTEM_NAME STREQUAL "Linux")
            get_filename_component(vyx_debug_tools "${VYX_CLANG}" DIRECTORY)
            find_program(VYX_TEST_DSYMUTIL NAMES dsymutil dsymutil-18 HINTS "${vyx_debug_tools}")
            find_program(VYX_TEST_DWARFDUMP NAMES llvm-dwarfdump llvm-dwarfdump-18 HINTS "${vyx_debug_tools}")
            find_program(VYX_TEST_MACHO_LINKER NAMES ld64.lld ld64.lld-18 HINTS "${vyx_debug_tools}")
            if(VYX_TEST_DSYMUTIL AND VYX_TEST_DWARFDUMP AND VYX_TEST_MACHO_LINKER)
                add_test(NAME driver.debug_cross COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/debug_cross.py" --compiler "${stage2}"
                    --clang "${VYX_CLANG}" --dsymutil "${VYX_TEST_DSYMUTIL}" --dwarfdump "${VYX_TEST_DWARFDUMP}")
                set_tests_properties(driver.debug_cross PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
                add_test(NAME build.project_dsym COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_dsym.py" --compiler "${stage2}"
                    --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${CMAKE_MAKE_PROGRAM}"
                    --ar "${VYX_AR}" --dsymutil "${VYX_TEST_DSYMUTIL}" --dwarfdump "${VYX_TEST_DWARFDUMP}")
                set_tests_properties(build.project_dsym PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 240)
            endif()
        endif()
        if(VYX_DAP_ADAPTER)
            if(NOT VYX_DAP_BACKEND MATCHES "^(lldb|gdb)$")
                message(FATAL_ERROR "VYX_DAP_BACKEND must be lldb or gdb")
            endif()
            add_test(NAME driver.dap COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dap.py" --compiler "${stage2}"
                --backend "${VYX_DAP_BACKEND}" --adapter "${VYX_DAP_ADAPTER}")
            set_tests_properties(driver.dap PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 180)
        endif()
        add_test(NAME language.diagnostics COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/diagnostics.py" "${compiler}" "${stage2}")
        set_tests_properties(language.diagnostics PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.tuple_bindings COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/tuple_bindings.py" "${compiler}" "${stage2}")
        set_tests_properties(language.tuple_bindings PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME runtime.panic COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/panic.py" "${VYX_CLANG}" "${VYX_RUNTIME}")
        set_tests_properties(runtime.panic PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME runtime.console COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/console.py" "${stage2}")
        set_tests_properties(runtime.console PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.platform COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/platform_selection.py" "${stage2}")
        set_tests_properties(language.platform PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME build.registry COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/package_registry.py" --compiler "${stage2}")
        set_tests_properties(build.registry PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.discard COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/discard.py" "${stage2}")
        set_tests_properties(language.discard PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.version_reachability COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/version_reachability.py" --compiler "${stage2}")
        set_tests_properties(language.version_reachability PROPERTIES FIXTURES_REQUIRED bootstrapped)
        if(Python3_VERSION VERSION_GREATER_EQUAL 3.10)
            add_test(NAME language.dci_direct COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_direct.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(language.dci_direct PROPERTIES FIXTURES_REQUIRED bootstrapped)
            foreach(suite IN ITEMS blocks classes operators projection members member_ownership unwind)
                add_test(NAME language.dci_${suite} COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_${suite}.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                set_tests_properties(language.dci_${suite} PROPERTIES FIXTURES_REQUIRED bootstrapped)
            endforeach()
            find_program(VYX_TEST_RUSTC rustc)
            set(open_rust_args)
            if(VYX_TEST_RUSTC)
                # Rust member contracts contain bitcode. Its producer and
                # reader must understand the IR version used by rustc.
                set(VYX_TEST_RUST_CLANG "${VYX_CLANG}" CACHE FILEPATH "Clang matching rustc for DCI bitcode tests")
                get_filename_component(rust_clang_dir "${VYX_TEST_RUST_CLANG}" DIRECTORY)
                set(rust_env "VYX_CLANG=${VYX_TEST_RUST_CLANG}")
                if(NOT VYX_TEST_RUST_CLANG STREQUAL VYX_CLANG)
                    cmake_path(CONVERT "$ENV{PATH}" TO_CMAKE_PATH_LIST rust_path)
                    list(PREPEND rust_path "${rust_clang_dir}")
                    cmake_path(CONVERT "${rust_path}" TO_NATIVE_PATH_LIST rust_path)
                    string(REPLACE ";" "\\;" rust_path "${rust_path}")
                    list(APPEND rust_env "PATH=${rust_path}")
                endif()
                set(open_rust_args --rustc "${VYX_TEST_RUSTC}")
                foreach(suite IN ITEMS rust_impl rust_ownership rust_outputs)
                    add_test(NAME language.dci_${suite} COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_${suite}.py" --compiler "${stage2}"
                        --clang "${VYX_TEST_RUST_CLANG}" --rustc "${VYX_TEST_RUSTC}")
                    set_tests_properties(language.dci_${suite} PROPERTIES FIXTURES_REQUIRED bootstrapped
                        ENVIRONMENT "${rust_env}")
                endforeach()
            endif()
            add_test(NAME language.dci_open_functions COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_open_functions.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" ${open_rust_args})
            set_tests_properties(language.dci_open_functions PROPERTIES FIXTURES_REQUIRED bootstrapped)
            find_program(VYX_TEST_ZIG zig)
            if(VYX_TEST_RUSTC AND VYX_TEST_ZIG)
                add_test(NAME language.dci_multilanguage COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_multilanguage.py" --compiler "${stage2}"
                    --clang "${VYX_CLANG}" --rustc "${VYX_TEST_RUSTC}" --zig "${VYX_TEST_ZIG}")
                set_tests_properties(language.dci_multilanguage PROPERTIES FIXTURES_REQUIRED bootstrapped)
            endif()
            add_test(NAME language.dci_records COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_records.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(language.dci_records PROPERTIES FIXTURES_REQUIRED bootstrapped)
            add_test(NAME language.dci_packed_records COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_packed_records.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(language.dci_packed_records PROPERTIES FIXTURES_REQUIRED bootstrapped)
            add_test(NAME language.dci_native_values COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_native_values.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(language.dci_native_values PROPERTIES FIXTURES_REQUIRED bootstrapped)
        endif()
        add_test(NAME language.effects COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/effect_schemas.py" --compiler "${stage2}")
        set_tests_properties(language.effects PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.numeric_data COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/data_operations.py" --compiler "${stage2}")
        set_tests_properties(language.numeric_data PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.combinations COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/combinations.py" --compiler "${stage2}" --cases 4
            --out "${bin}/test-output/combinations")
        # This seed generates thousands of cleanup blocks for String owners.
        add_test(NAME language.combinations.optimized COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/combinations.py" --compiler "${stage2}"
            --seed 2 --cases 1 --steps 1 --mir-opt=2 --llvm-opt=2
            --out "${bin}/test-output/combinations-optimized")
        if(VYX_TEST_NINJA)
            if(WIN32)
                add_test(NAME build.cornell_box COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/cornell_box.py" --compiler "${stage2}"
                    --build-dir "${bin}/cornell-box")
                set_tests_properties(build.cornell_box PROPERTIES FIXTURES_REQUIRED bootstrapped
                    SKIP_RETURN_CODE 77 RESOURCE_LOCK cacao_gpu
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
                set_tests_properties(build.cacao PROPERTIES RESOURCE_LOCK cacao_gpu)
            endif()
            add_test(NAME docs.examples COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/docs_examples.py" --compiler "${stage2}")
            set_tests_properties(docs.examples PROPERTIES FIXTURES_REQUIRED bootstrapped
                ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            add_test(NAME build.stdlib_cli COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/stdlib_cli.py" --compiler "${stage2}")
            set_tests_properties(build.stdlib_cli PROPERTIES FIXTURES_REQUIRED bootstrapped
                ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            add_test(NAME build.stdlib COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/stdlib.py" --compiler "${stage2}")
            set_tests_properties(build.stdlib PROPERTIES FIXTURES_REQUIRED bootstrapped
                ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            add_test(NAME build.sdk_packages COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_packages.py" --compiler "${stage2}")
            set_tests_properties(build.sdk_packages PROPERTIES FIXTURES_REQUIRED bootstrapped
                ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            find_package(OpenSSL 3 QUIET COMPONENTS Crypto)
            if(OpenSSL_FOUND)
                add_test(NAME build.security COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_packages.py" --compiler "${stage2}"
                    --crypto "${OPENSSL_CRYPTO_LIBRARY}")
                set_tests_properties(build.security PROPERTIES FIXTURES_REQUIRED bootstrapped
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            endif()
            find_program(VYX_TEST_NM NAMES llvm-nm llvm-nm-18 nm HINTS "${VYX_LLVM_BIN}" "${clang_dir}")
            if(VYX_TEST_NM AND (WIN32 OR CMAKE_SYSTEM_NAME STREQUAL "Linux"))
                add_test(NAME build.logger COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/logger.py" --compiler "${stage2}" --nm "${VYX_TEST_NM}")
                set_tests_properties(build.logger PROPERTIES FIXTURES_REQUIRED bootstrapped SKIP_RETURN_CODE 77
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            endif()
            find_library(VYX_TEST_SQLITE NAMES sqlite3 winsqlite3 libsqlite3.so.0)
            find_library(VYX_TEST_SSL NAMES ssl libssl)
            find_library(VYX_TEST_CRYPTO NAMES crypto libcrypto)
            find_library(VYX_TEST_CURL NAMES curl libcurl)
            find_library(VYX_TEST_NGHTTP2 NAMES nghttp2 libnghttp2.so.14)
            if((WIN32 OR CMAKE_SYSTEM_NAME STREQUAL "Linux") AND VYX_TEST_SSL AND VYX_TEST_CRYPTO AND VYX_TEST_CURL)
                add_test(NAME build.network COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/network.py" --compiler "${stage2}")
                set_tests_properties(build.network PROPERTIES FIXTURES_REQUIRED bootstrapped
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA};VYX_NGHTTP2_LIBRARY=${VYX_TEST_NGHTTP2};VYX_SQLITE_LIBRARY=${VYX_TEST_SQLITE}")
            endif()
            if(VYX_TEST_SQLITE OR WIN32)
                add_test(NAME build.database COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/services.py" --compiler "${stage2}")
                set_tests_properties(build.database PROPERTIES FIXTURES_REQUIRED bootstrapped
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA};VYX_SQLITE_LIBRARY=${VYX_TEST_SQLITE}")
            endif()
            add_test(NAME build.gpu_data COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/data_operations.py" --compiler "${stage2}" --gpu
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_hardware_args})
            set_tests_properties(build.gpu_data PROPERTIES FIXTURES_REQUIRED bootstrapped)
            # Headless GPU infrastructure checks: only CPU execution and offline
            # PTX/CUBIN/SASS inspection. An explicit manual --hardware run is separate.
            add_test(NAME build.math_cuda_ops COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/math_cuda_ops.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(build.math_cuda_ops PROPERTIES FIXTURES_REQUIRED bootstrapped TIMEOUT 360)
            add_test(NAME build.gpu_foundation COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/gpu_foundation.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_hardware_args})
            set_tests_properties(build.gpu_foundation PROPERTIES FIXTURES_REQUIRED bootstrapped)
            add_test(NAME build.gpu_fp8 COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/gpu_fp8.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_fp8_hardware_args})
            add_test(NAME build.gpu_arch COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/gpu_arch.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_arch_hardware_args})
            add_test(NAME build.gpu_attention COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/gpu_attention.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_exact_hardware_args})
            add_test(NAME build.gpu_autotune COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/gpu_autotune.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_exact_hardware_args})
            set_tests_properties(build.gpu_fp8 build.gpu_arch build.gpu_attention build.gpu_autotune PROPERTIES FIXTURES_REQUIRED bootstrapped)

            add_test(NAME build.cuda_host_api COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/cuda_host_api.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
            set_tests_properties(build.cuda_host_api PROPERTIES FIXTURES_REQUIRED bootstrapped)
            set(VYX_ANDROID_NDK "$ENV{ANDROID_NDK_HOME}" CACHE PATH "Android NDK for cross-target async tests")
            if(EXISTS "${VYX_ANDROID_NDK}/source.properties")
                add_test(NAME build.android_async COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/android_async.py"
                    --compiler "${stage2}" --ndk "${VYX_ANDROID_NDK}")
                set_tests_properties(build.android_async PROPERTIES FIXTURES_REQUIRED bootstrapped
                    ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            endif()
            add_test(NAME build.cpu_targets COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/cpu_targets.py" "${stage2}")
            set_tests_properties(build.cpu_targets PROPERTIES FIXTURES_REQUIRED bootstrapped
                ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA}")
            add_test(NAME build.system_profiles COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_systems.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --ar "${VYX_AR}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
            set_tests_properties(build.system_profiles PROPERTIES FIXTURES_REQUIRED bootstrapped)
            set(matrix_ndk)
            if(EXISTS "${VYX_ANDROID_NDK}/source.properties")
                set(matrix_ndk --ndk "${VYX_ANDROID_NDK}")
            endif()
            add_test(NAME build.backend_matrix COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_matrix.py" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --ar "${VYX_AR}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${matrix_ndk})
            set_tests_properties(build.backend_matrix PROPERTIES FIXTURES_REQUIRED bootstrapped)
            add_test(NAME build.module_graph COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/module_build.py" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}"
                --helper "${CMAKE_CURRENT_SOURCE_DIR}/cmake/VyxModules.cmake" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --runtime "${VYX_RUNTIME}")
            set_tests_properties(build.module_graph PROPERTIES FIXTURES_REQUIRED bootstrapped)
            if(Python3_VERSION VERSION_GREATER_EQUAL 3.11)
                add_test(NAME build.compiler_project_dag COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/compiler_project_dag.py"
                    --runner $<TARGET_FILE:vyx-jobs> --cmake "${CMAKE_COMMAND}")
                add_test(NAME build.project_fused_frontend COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_fused_frontend.py" --compiler "${stage2}"
                    --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" --runner $<TARGET_FILE:vyx-jobs>)
                set_tests_properties(build.compiler_project_dag build.project_fused_frontend PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.native_job_progress COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/native_job_progress.py" --runner $<TARGET_FILE:vyx-jobs>)
                set_tests_properties(build.native_job_progress PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.project_native_progress COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_progress.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                set_tests_properties(build.project_native_progress PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.rtti_any COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/rtti_any.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                set_tests_properties(build.rtti_any PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.reflection_lookup COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/reflection_lookup.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                set_tests_properties(build.reflection_lookup PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.project_native_modules COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_modules.py" --compiler "${stage2}"
                    --runner $<TARGET_FILE:vyx-jobs> --clang "${VYX_CLANG}")
                add_test(NAME build.project_native_link COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_link.py" --compiler "${stage2}")
                add_test(NAME build.project_native_cross COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_cross.py" --compiler "${stage2}")
                add_test(NAME build.project_native_artifacts COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_artifacts.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                add_test(NAME build.project_native_hooks COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_hooks.py" --compiler "${stage2}" --runner $<TARGET_FILE:vyx-jobs>)
                add_test(NAME build.project_native_flags COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_flags.py" --compiler "${stage2}")
                add_test(NAME build.project_native_generated COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_generated.py" --compiler "${stage2}" --clang "${VYX_CLANG}" --ar "${VYX_AR}")
                set_tests_properties(build.project_native_modules build.project_native_link build.project_native_cross build.project_native_artifacts build.project_native_hooks build.project_native_flags build.project_native_generated PROPERTIES FIXTURES_REQUIRED bootstrapped)
                execute_process(COMMAND "${VYX_CLANG}" --print-targets OUTPUT_VARIABLE native_targets ERROR_QUIET)
                if(native_targets MATCHES "nvptx" AND native_targets MATCHES "wasm")
                    add_test(NAME build.project_native_device COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_device.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                    set_tests_properties(build.project_native_device PROPERTIES FIXTURES_REQUIRED bootstrapped)
                endif()
                if(EXISTS "${VYX_ANDROID_NDK}/source.properties")
                    add_test(NAME build.project_native_runtime COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_runtime.py" --compiler "${stage2}" --ndk "${VYX_ANDROID_NDK}" --runner $<TARGET_FILE:vyx-jobs>)
                    set_tests_properties(build.project_native_runtime PROPERTIES FIXTURES_REQUIRED bootstrapped)
                endif()
                add_test(NAME build.project_sdk_switch COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_sdk_switch.py" --compiler "${stage2}"
                    --clang "${VYX_CLANG}" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
                set_tests_properties(build.project_sdk_switch PROPERTIES FIXTURES_REQUIRED bootstrapped ENVIRONMENT "VYX_PROJECT_ENGINE=legacy")
                add_test(NAME build.project COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_build.py" --compiler "${stage2}"
                    --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
                set_tests_properties(build.project PROPERTIES FIXTURES_REQUIRED bootstrapped)
                find_program(VYX_TEST_CARGO cargo)
                if(VYX_TEST_RUSTC AND VYX_TEST_CARGO)
                    add_test(NAME build.cargo COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_cargo.py" --compiler "${stage2}")
                    add_test(NAME build.project_native_cargo COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_native_cargo.py" --compiler "${stage2}")
                    set_tests_properties(build.project_native_cargo PROPERTIES FIXTURES_REQUIRED bootstrapped ENVIRONMENT "${rust_env}")
                    set_tests_properties(build.cargo PROPERTIES FIXTURES_REQUIRED bootstrapped
                        ENVIRONMENT "VYX_CMAKE=${CMAKE_COMMAND};VYX_NINJA=${VYX_TEST_NINJA};${rust_env}")
                endif()
                add_test(NAME build.packages COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_packages.py" --compiler "${stage2}"
                    --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
                set_tests_properties(build.packages PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME build.device_targets COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_targets.py" --compiler "${stage2}"
                    --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}" ${cuda_hardware_args})
                set_tests_properties(build.device_targets PROPERTIES FIXTURES_REQUIRED bootstrapped)
                add_test(NAME bootstrap.project_fixed_point COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_bootstrap.py" --compiler "${stage2}"
                    --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}")
                set_tests_properties(bootstrap.project_fixed_point PROPERTIES FIXTURES_REQUIRED bootstrapped)
            endif()
        endif()
        set_tests_properties(language.combinations language.combinations.optimized PROPERTIES FIXTURES_REQUIRED bootstrapped)
    endif()
    add_test(NAME bootstrap.fixed_point COMMAND "${CMAKE_COMMAND}" --build "${bin}" --target bootstrap)
    set(session_sources ${source})
    list(REMOVE_ITEM session_sources "${CMAKE_CURRENT_SOURCE_DIR}/compiler/driver/main.vyx")
    add_test(NAME bootstrap.sessions COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DINPUTS=${session_sources}" "-DEXE=${exe}" "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_sessions.cmake")
    set_tests_properties(bootstrap.sessions PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME bootstrap.borrow COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}" "-DEXE=${exe}" "-DBUFFERS=${buffer_interface}"
        "-DCOLLECTIONS=${collection_interface}" "-DRUNTIME=${VYX_RUNTIME}" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_borrow.cmake")
    set_tests_properties(bootstrap.borrow PROPERTIES FIXTURES_REQUIRED bootstrapped)
    if(CMAKE_HOST_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64|aarch64|arm64|ARM64)$")
        add_test(NAME build.numeric_sdk COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_numerics.cmake")
        set_tests_properties(build.numeric_sdk PROPERTIES FIXTURES_REQUIRED bootstrapped)
    endif()
    add_test(NAME bootstrap.vec COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${compiler}"
        "-DCLANG=${VYX_CLANG}"
        "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}" "-DEXE=${exe}" "-DBUFFERS=${buffer_interface}"
        "-DCOLLECTIONS=${collection_interface}" "-DRUNTIME=${VYX_RUNTIME}" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_vec.cmake")
    add_test(NAME language.itanium COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DCLANG=${VYX_CLANG}" "-DRUNTIME=${VYX_RUNTIME}" "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" "-DEXE=${exe}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_abi.cmake")
    foreach(vyx_stage IN ITEMS compiler stage2)
        add_test(NAME language.modules.${vyx_stage} COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${${vyx_stage}}"
            "-DCLANG=${VYX_CLANG}" "-DRUNTIME=${VYX_RUNTIME}" "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests"
            "-DEXE=${exe}" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_modules.cmake")
    endforeach()
    set_tests_properties(language.modules.stage2 PROPERTIES FIXTURES_REQUIRED bootstrapped)
    add_test(NAME language.native COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${compiler}"
        "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    add_test(NAME language.stage2 COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    set_tests_properties(bootstrap.fixed_point PROPERTIES FIXTURES_SETUP bootstrapped)
    set_tests_properties(bootstrap.vec language.modules.compiler language.native language.stage2 language.itanium
        PROPERTIES FIXTURES_REQUIRED bootstrapped)
endif()
