cmake_minimum_required(VERSION 3.20)
project(Vyxc LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(VYX_LLVM_BIN "" CACHE PATH "Directory with matching mlir-opt, mlir-translate and clang tools")
function(vyx_tool var name)
    find_program(${var} NAMES ${name} ${name}-18 HINTS "${VYX_LLVM_BIN}")
    if(NOT ${var})
        message(STATUS "${name} missing at configure time; native emission will search PATH at runtime")
        set(${var} "${name}" PARENT_SCOPE)
    endif()
endfunction()
vyx_tool(VYX_MLIR_OPT mlir-opt)
vyx_tool(VYX_MLIR_TRANSLATE mlir-translate)
vyx_tool(VYX_CLANG clang)
configure_file(src/tools_config.hpp.in tools_config.hpp @ONLY)

add_library(vyx_host STATIC main.cpp src/lexer.cpp src/backend.cpp src/toolchain.cpp)
target_include_directories(vyx_host PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
add_executable(Vyxc src/seed.cpp)
target_link_libraries(Vyxc PRIVATE vyx_host)
set_target_properties(Vyxc PROPERTIES OUTPUT_NAME vyxc)

# Every generation receives the same parser source and links its own copy of the host.
set(parser "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap/parser.vyx")
set(previous Vyxc)
set(stage_dir "${CMAKE_CURRENT_BINARY_DIR}/stages/$<CONFIG>")
foreach(stage RANGE 1 2)
    set(obj "${stage_dir}/stage${stage}${CMAKE_CXX_OUTPUT_EXTENSION}")
    add_custom_command(OUTPUT "${obj}"
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${stage_dir}"
        COMMAND $<TARGET_FILE:${previous}> "${parser}" --emit=obj -o "${obj}"
        DEPENDS ${previous} "${parser}" VERBATIM)
    set_source_files_properties("${obj}" PROPERTIES EXTERNAL_OBJECT TRUE GENERATED TRUE)
    add_executable(vyxc_stage${stage} EXCLUDE_FROM_ALL "${obj}")
    set_target_properties(vyxc_stage${stage} PROPERTIES LINKER_LANGUAGE CXX)
    target_link_libraries(vyxc_stage${stage} PRIVATE vyx_host)
    set(previous vyxc_stage${stage})
endforeach()

add_custom_target(bootstrap
    COMMAND vyxc_stage1 "${parser}" -o "${stage_dir}/stage1.mlir"
    COMMAND vyxc_stage2 "${parser}" -o "${stage_dir}/stage2.mlir"
    COMMAND "${CMAKE_COMMAND}" -E compare_files "${stage_dir}/stage1.mlir" "${stage_dir}/stage2.mlir"
    COMMAND vyxc_stage2 "${parser}" --emit=obj -o "${stage_dir}/stage3${CMAKE_CXX_OUTPUT_EXTENSION}"
    COMMAND "${CMAKE_COMMAND}" -E compare_files "${stage_dir}/stage2${CMAKE_CXX_OUTPUT_EXTENSION}" "${stage_dir}/stage3${CMAKE_CXX_OUTPUT_EXTENSION}"
    DEPENDS vyxc_stage1 vyxc_stage2 VERBATIM)
include(CTest)
if(BUILD_TESTING)
    add_test(NAME bootstrap.fixed_point COMMAND "${CMAKE_COMMAND}" --build "${CMAKE_BINARY_DIR}" --config $<CONFIG> --target bootstrap)
    add_test(NAME language.native COMMAND "${CMAKE_COMMAND}"
        -DCOMPILER=$<TARGET_FILE:Vyxc> -DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    add_test(NAME language.stage2 COMMAND "${CMAKE_COMMAND}"
        -DCOMPILER=$<TARGET_FILE:vyxc_stage2> -DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check.cmake")
    set_tests_properties(bootstrap.fixed_point PROPERTIES FIXTURES_SETUP bootstrapped)
    set_tests_properties(language.stage2 PROPERTIES FIXTURES_REQUIRED bootstrapped)
endif()
