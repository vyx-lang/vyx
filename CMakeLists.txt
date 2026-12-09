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
set(sources runtime lexer parser emitter driver)
set(program "")
foreach(part IN LISTS sources)
    set(path "${CMAKE_CURRENT_SOURCE_DIR}/compiler/${part}.vyx")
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
endif()
set(VYX_RUNTIME "${bin}/vyx_runtime${obj}")
configure_file(runtime/config.h.in config.h @ONLY)
add_custom_command(OUTPUT "${VYX_RUNTIME}"
    COMMAND "${VYX_CLANG}" -O2 -std=c11 -D_CRT_SECURE_NO_WARNINGS ${repro} "-I${bin}"
            -c "${CMAKE_CURRENT_SOURCE_DIR}/runtime/host.c" -o "${VYX_RUNTIME}"
    DEPENDS runtime/host.c "${bin}/config.h" VERBATIM)

# Both initial seeds use the same lowering passes and platform runtime.
function(vyx_link_mlir program input)
    add_custom_command(OUTPUT "${program}"
        COMMAND "${VYX_MLIR_OPT}" "${input}" --convert-arith-to-llvm --convert-cf-to-llvm
                --finalize-memref-to-llvm --convert-func-to-llvm --reconcile-unrealized-casts
                -o "${program}.lowered.mlir"
        COMMAND "${VYX_MLIR_TRANSLATE}" --mlir-to-llvmir "${program}.lowered.mlir" -o "${program}.ll"
        COMMAND "${VYX_CLANG}" -Wno-override-module "${program}.ll" ${ARGN} "${VYX_RUNTIME}" -o "${program}"
        DEPENDS "${input}" "${VYX_RUNTIME}" ${ARGN} VERBATIM)
endfunction()

set(VYX_SEED_COMPILER "" CACHE FILEPATH "Existing Vyx compiler for the first generation")
option(VYX_BOOTSTRAP_FROM_CPP "Build the initial seed from frozen C++ and Vyx sources" OFF)
if(VYX_BOOTSTRAP_FROM_CPP AND VYX_SEED_COMPILER)
    message(FATAL_ERROR "Choose either VYX_BOOTSTRAP_FROM_CPP or VYX_SEED_COMPILER")
endif()

if(VYX_BOOTSTRAP_FROM_CPP)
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
    set(handoff "${bin}/vyxc_handoff${exe}")
    vyx_link_mlir("${handoff}" "${bin}/handoff.mlir" "${bin}/handoff_entry${obj}")
    add_custom_command(OUTPUT "${bin}/cold-seed.mlir"
        COMMAND "${handoff}" "${source}" "${bin}/cold-seed.mlir"
        DEPENDS "${handoff}" "${source}" VERBATIM)
    set(seed "${bin}/vyxc_seed${exe}")
    vyx_link_mlir("${seed}" "${bin}/cold-seed.mlir")
elseif(VYX_SEED_COMPILER)
    get_filename_component(seed "${VYX_SEED_COMPILER}" ABSOLUTE)
    if(NOT EXISTS "${seed}")
        message(FATAL_ERROR "VYX_SEED_COMPILER does not exist: ${seed}")
    endif()
else()
    set(seed "${bin}/vyxc_seed${exe}")
    vyx_link_mlir("${seed}" "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/seed.mlir")
endif()

set(compiler "${bin}/vyxc${exe}")
set(stage2 "${bin}/vyxc_stage2${exe}")
add_custom_command(OUTPUT "${compiler}"
    COMMAND "${CMAKE_COMMAND}" -E env "VYX_RUNTIME=${VYX_RUNTIME}"
            "VYX_CLANG=${VYX_CLANG}" "VYX_MLIR_OPT=${VYX_MLIR_OPT}" "VYX_MLIR_TRANSLATE=${VYX_MLIR_TRANSLATE}"
            "${seed}" "${source}" --emit=exe -o "${compiler}"
    DEPENDS "${seed}" "${source}" "${VYX_RUNTIME}" VERBATIM)
add_custom_target(Vyxc ALL DEPENDS "${compiler}")

add_custom_command(OUTPUT "${stage2}"
    COMMAND "${compiler}" "${source}" --emit=exe -o "${stage2}"
    DEPENDS "${compiler}" "${source}" VERBATIM)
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
    add_test(NAME bootstrap.fixed_point COMMAND "${CMAKE_COMMAND}" --build "${bin}" --target bootstrap)
    add_test(NAME language.native COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${compiler}"
        "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    add_test(NAME language.stage2 COMMAND "${CMAKE_COMMAND}" "-DCOMPILER=${stage2}"
        "-DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests" -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    set_tests_properties(bootstrap.fixed_point PROPERTIES FIXTURES_SETUP bootstrapped)
    set_tests_properties(language.stage2 PROPERTIES FIXTURES_REQUIRED bootstrapped)
endif()
