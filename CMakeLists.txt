cmake_minimum_required(VERSION 3.20)
project(Vyxc LANGUAGES NONE)

set(VYX_LLVM_BIN "" CACHE PATH "LLVM/MLIR tools directory")
foreach(pair IN ITEMS "VYX_MLIR_OPT|mlir-opt" "VYX_MLIR_TRANSLATE|mlir-translate" "VYX_CLANG|clang")
    string(REPLACE "|" ";" pair "${pair}")
    list(GET pair 0 var)
    list(GET pair 1 tool)
    find_program(${var} NAMES ${tool} ${tool}-18 HINTS "${VYX_LLVM_BIN}" REQUIRED)
endforeach()

set(bin "${CMAKE_CURRENT_BINARY_DIR}")
include(compiler/sources.cmake)
set(program "")
foreach(part IN LISTS vyx_compiler_sources)
    set(path "${CMAKE_CURRENT_SOURCE_DIR}/compiler/${part}")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
    file(READ "${path}" content)
    string(APPEND program "${content}\n")
endforeach()
set(source "${bin}/compiler.vyx")
if(EXISTS "${source}")
    file(READ "${source}" previous_source)
endif()
if(NOT program STREQUAL previous_source)
    file(WRITE "${source}" "${program}")
endif()

if(CMAKE_HOST_WIN32)
    set(exe .exe)
    set(obj .obj)
    set(repro -mno-incremental-linker-compatible)
else()
    set(obj .o)
    set(math_lib -lm)
endif()
set(VYX_RUNTIME "${bin}/vyx_runtime.a")
configure_file(runtime/config.h.in config.h @ONLY)
find_program(VYX_AR NAMES llvm-ar llvm-ar-18 ar HINTS "${VYX_LLVM_BIN}" REQUIRED)
foreach(unit IN ITEMS host panic text_io vec_bridge)
    add_custom_command(OUTPUT "${bin}/${unit}${obj}"
        COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro} "-I${bin}"
                -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/${unit}.c" -o "${bin}/${unit}${obj}"
        DEPENDS runtime/${unit}.c "${bin}/config.h" VERBATIM)
endforeach()
add_custom_command(OUTPUT "${bin}/memory${obj}"
    COMMAND "${VYX_MLIR_OPT}" "${CMAKE_CURRENT_SOURCE_DIR}/runtime/memory.mlir"
            --convert-arith-to-llvm --convert-func-to-llvm --reconcile-unrealized-casts -o memory.lowered.mlir
    COMMAND "${VYX_MLIR_TRANSLATE}" --mlir-to-llvmir memory.lowered.mlir -o memory.ll
    COMMAND "${VYX_CLANG}" -O2 -Wno-override-module ${repro} -c memory.ll -o "memory${obj}"
    DEPENDS runtime/memory.mlir VERBATIM)
set(bootstrap_runtime "${bin}/vyx_boot_runtime.a")
function(vyx_archive output)
    add_custom_command(OUTPUT "${output}"
        COMMAND "${CMAKE_COMMAND}" -E rm -f "${output}"
        COMMAND "${VYX_AR}" rcs "${output}" ${ARGN}
        DEPENDS ${ARGN} VERBATIM)
endfunction()
set(platform_objects "${bin}/memory${obj}" "${bin}/panic${obj}" "${bin}/host${obj}" "${bin}/vec_bridge${obj}")
vyx_archive("${bootstrap_runtime}" ${platform_objects})

# Both initial seeds use the same lowering passes and platform runtime.
function(vyx_link_mlir program input)
    set(linkage_passes)
    if(WIN32)
        list(APPEND linkage_passes --llvm-add-comdats)
    endif()
    add_custom_command(OUTPUT "${program}"
        COMMAND "${VYX_MLIR_OPT}" "${input}" --convert-arith-to-llvm --convert-cf-to-llvm
                --finalize-memref-to-llvm --convert-func-to-llvm ${linkage_passes} --reconcile-unrealized-casts
                -o "${program}.lowered.mlir"
        COMMAND "${VYX_MLIR_TRANSLATE}" --mlir-to-llvmir "${program}.lowered.mlir" -o "${program}.ll"
        COMMAND "${VYX_CLANG}" -Wno-override-module "${program}.ll" ${ARGN} "${bootstrap_runtime}" ${math_lib} -o "${program}"
        DEPENDS "${input}" "${bootstrap_runtime}" ${ARGN} VERBATIM)
endfunction()

set(VYX_SEED_COMPILER "" CACHE FILEPATH "Existing Vyx compiler for the first generation")
option(VYX_BOOTSTRAP_FROM_CPP "Build the initial seed from frozen C++ and Vyx sources" OFF)
option(VYX_BOOTSTRAP_FROM_SNAPSHOT "Use a checked-in MLIR snapshot for a fast local build" OFF)
if((VYX_BOOTSTRAP_FROM_CPP AND VYX_SEED_COMPILER) OR
   (VYX_BOOTSTRAP_FROM_SNAPSHOT AND (VYX_BOOTSTRAP_FROM_CPP OR VYX_SEED_COMPILER)))
    message(FATAL_ERROR "Choose only one explicit bootstrap source")
endif()

if(NOT VYX_SEED_COMPILER AND NOT VYX_BOOTSTRAP_FROM_CPP AND NOT VYX_BOOTSTRAP_FROM_SNAPSHOT)
    set(lineage "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/lineage.txt")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${lineage}")
    file(STRINGS "${lineage}" transitions)
    list(FILTER transitions EXCLUDE REGEX "^([ 	]*#.*|[ 	]*)$")
    if(transitions)
        include(cmake/lineage.cmake)
        vyx_build_lineage()
    else()
        set(VYX_BOOTSTRAP_FROM_CPP ON)
    endif()
endif()

if(VYX_BOOTSTRAP_FROM_CPP)
    message(STATUS "Vyx bootstrap root: frozen C++")
    enable_language(CXX)
    set(frozen "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/cpp")
    set(bridge "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/handoff")
    configure_file("${frozen}/src/tools_config.hpp.in" tools_config.hpp @ONLY)
    add_executable(vyxc_cpp_seed "${frozen}/main.cpp" "${frozen}/src/seed.cpp"
        "${frozen}/src/lexer.cpp" "${frozen}/src/backend.cpp" "${frozen}/src/toolchain.cpp")
    target_compile_features(vyxc_cpp_seed PRIVATE cxx_std_20)
    target_include_directories(vyxc_cpp_seed PRIVATE "${bin}")
    add_custom_command(OUTPUT "${bin}/handoff.mlir"
        COMMAND vyxc_cpp_seed "${bridge}/compiler.vyx" -o "${bin}/handoff.mlir"
        DEPENDS vyxc_cpp_seed "${bridge}/compiler.vyx" VERBATIM)
    add_custom_command(OUTPUT "${bin}/handoff_entry${obj}"
        COMMAND "${VYX_CLANG}" -std=c11 -c "${bridge}/entry.c" -o "${bin}/handoff_entry${obj}"
        DEPENDS "${bridge}/entry.c" "${bridge}/literals.inc" VERBATIM)
    add_custom_command(OUTPUT "${bin}/legacy_host${obj}"
        COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro} "-I${bin}"
                -c "${bridge}/legacy_host.c" -o "${bin}/legacy_host${obj}"
        DEPENDS "${bridge}/legacy_host.c" "${bin}/config.h" VERBATIM)
    set(handoff "${bin}/vyxc_handoff${exe}")
    vyx_link_mlir("${handoff}" "${bin}/handoff.mlir" "${bin}/handoff_entry${obj}" "${bin}/legacy_host${obj}")
    add_custom_command(OUTPUT "${bin}/cold-seed.mlir"
        COMMAND "${handoff}" "${bridge}/seed.vyx" "${bin}/cold-seed.mlir"
        DEPENDS "${handoff}" "${bridge}/seed.vyx" VERBATIM)
    set(seed "${bin}/vyxc_seed${exe}")
    vyx_link_mlir("${seed}" "${bin}/cold-seed.mlir")
elseif(VYX_SEED_COMPILER)
    get_filename_component(seed "${VYX_SEED_COMPILER}" ABSOLUTE)
    if(NOT EXISTS "${seed}")
        message(FATAL_ERROR "VYX_SEED_COMPILER does not exist: ${seed}")
    endif()
elseif(VYX_BOOTSTRAP_FROM_SNAPSHOT)
    set(seed "${bin}/vyxc_seed${exe}")
    execute_process(COMMAND "${VYX_CLANG}" -dM -E -x c "${bin}/config.h"
        OUTPUT_VARIABLE predefined COMMAND_ERROR_IS_FATAL ANY)
    if(predefined MATCHES "#define __SIZEOF_POINTER__ 4[\r\n]")
        set(snapshot seed32.mlir)
    elseif(predefined MATCHES "#define __SIZEOF_POINTER__ 8[\r\n]")
        set(snapshot seed.mlir)
    else()
        message(FATAL_ERROR "No snapshot for the configured Clang pointer width")
    endif()
    vyx_link_mlir("${seed}" "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/${snapshot}")
endif()

set(compiler "${bin}/vyxc${exe}")
set(stage2 "${bin}/vyxc_stage2${exe}")
add_custom_command(OUTPUT "${bin}/compiler.mlir"
    COMMAND "${seed}" "${source}" --emit=mlir -o "${bin}/compiler.mlir"
    DEPENDS ${seed_target} "${seed}" "${source}" VERBATIM)
vyx_link_mlir("${compiler}" "${bin}/compiler.mlir")
foreach(unit IN ITEMS text heap)
    add_custom_command(OUTPUT "${bin}/${unit}${obj}"
        COMMAND "${compiler}" "${CMAKE_CURRENT_SOURCE_DIR}/runtime/${unit}.vyx" --emit=obj -o "${bin}/${unit}${obj}"
        DEPENDS "${compiler}" "runtime/${unit}.vyx" VERBATIM)
endforeach()
vyx_archive("${VYX_RUNTIME}" ${platform_objects} "${bin}/text${obj}" "${bin}/heap${obj}" "${bin}/text_io${obj}")
add_custom_target(Vyxc ALL DEPENDS "${compiler}" "${VYX_RUNTIME}")

add_custom_command(OUTPUT "${stage2}"
    COMMAND "${compiler}" "${source}" --emit=exe -o "${stage2}"
    DEPENDS "${compiler}" "${source}" "${VYX_RUNTIME}" VERBATIM)
add_custom_target(bootstrap
    COMMAND "${compiler}" "${source}" -o stage1.mlir
    COMMAND "${stage2}" "${source}" -o stage2.mlir
    COMMAND "${CMAKE_COMMAND}" -E compare_files stage1.mlir stage2.mlir
    COMMAND "${compiler}" "${source}" --emit=obj -o stage1${obj}
    COMMAND "${stage2}" "${source}" --emit=obj -o stage2${obj}
    COMMAND "${CMAKE_COMMAND}" -E compare_files stage1${obj} stage2${obj}
    DEPENDS "${stage2}" VERBATIM)
include(CTest)
if(BUILD_TESTING)
    find_package(Python3 3.8 QUIET COMPONENTS Interpreter)
    if(Python3_Interpreter_FOUND)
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
            foreach(suite IN ITEMS classes unwind)
                add_test(NAME language.dci_${suite} COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_${suite}.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
                set_tests_properties(language.dci_${suite} PROPERTIES FIXTURES_REQUIRED bootstrapped)
            endforeach()
            add_test(NAME language.dci_records COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/dci_records.py" --compiler "${stage2}" --clang "${VYX_CLANG}")
            set_tests_properties(language.dci_records PROPERTIES FIXTURES_REQUIRED bootstrapped)
        endif()
        add_test(NAME language.effects COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/effect_schemas.py" --compiler "${stage2}")
        set_tests_properties(language.effects PROPERTIES FIXTURES_REQUIRED bootstrapped)
        add_test(NAME language.combinations COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/combinations.py" --compiler "${stage2}" --cases 4
            --out "${bin}/test-output/combinations")
        find_program(VYX_TEST_NINJA NAMES ninja ninja-build HINTS "${VYX_LLVM_BIN}")
        if(VYX_TEST_NINJA)
            add_test(NAME build.module_graph COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/module_build.py" --cmake "${CMAKE_COMMAND}" --ninja "${VYX_TEST_NINJA}"
                --helper "${CMAKE_CURRENT_SOURCE_DIR}/cmake/VyxModules.cmake" --compiler "${stage2}"
                --clang "${VYX_CLANG}" --runtime "${VYX_RUNTIME}")
            set_tests_properties(build.module_graph PROPERTIES FIXTURES_REQUIRED bootstrapped)
        endif()
        set_tests_properties(language.combinations PROPERTIES FIXTURES_REQUIRED bootstrapped)
    endif()
    add_test(NAME bootstrap.fixed_point COMMAND "${CMAKE_COMMAND}" --build "${bin}" --target bootstrap)
    add_test(NAME bootstrap.vec COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${compiler}"
        "-DROOT=${CMAKE_CURRENT_SOURCE_DIR}" "-DEXE=${exe}" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_vec.cmake")
    add_test(NAME language.itanium COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DCLANG=${VYX_CLANG}" "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" "-DEXE=${exe}"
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
