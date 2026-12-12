cmake_minimum_required(VERSION 3.20)
get_filename_component(root "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
if(NOT DEFINED OUTPUT)
    # The Vyx project hook runs the same generator as the bootstrap build.
    if("$ENV{VYX_BUILD_DIR}" STREQUAL "")
        message(FATAL_ERROR "Expected OUTPUT or a project build directory")
    endif()
    set(OUTPUT "$ENV{VYX_BUILD_DIR}/compiler-version.vyx")
    set(CLANG "$ENV{VYX_BUILD_CLANG}")
endif()

# Read the tag, distance and full commit together. Reject suffixes such as
# v3.1 and v3-rc so they cannot hide an earlier major-version tag.
set(version "0.0.0")
set(base "unknown")
set(commit "unknown")
if(EXISTS "${root}/.git")
    find_package(Git QUIET)
    if(Git_FOUND)
        execute_process(COMMAND "${GIT_EXECUTABLE}" describe --tags --long --abbrev=64 --always
            --match "transition/v[0-9]*" --match "V[0-9]*" --match "v[0-9]*"
            --exclude "*[0-9][!0-9]*" HEAD
            WORKING_DIRECTORY "${root}" OUTPUT_VARIABLE description
            OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
        if(description MATCHES "^((transition/v|[vV])([0-9]+))-([0-9]+)-g([0-9a-f]+)$")
            set(base "${CMAKE_MATCH_1}")
            set(version "0.${CMAKE_MATCH_3}.${CMAKE_MATCH_4}")
            set(commit "${CMAKE_MATCH_5}")
        elseif(description MATCHES "^[0-9a-f]+$")
            set(commit "${description}")
        endif()
    endif()
endif()

function(tool_version output tool)
    execute_process(COMMAND "${tool}" --version OUTPUT_VARIABLE banner ERROR_QUIET)
    if(banner MATCHES "version ([0-9]+[.][0-9]+([.][0-9]+)?)")
        set(${output} "${CMAKE_MATCH_1}" PARENT_SCOPE)
    else()
        set(${output} "unknown" PARENT_SCOPE)
    endif()
endfunction()
tool_version(CLANG_VERSION "${CLANG}")
if(NOT LLVM_VERSION)
    tool_version(LLVM_VERSION "$ENV{VYX_BUILD_MLIR_OPT}")
endif()
configure_file("${root}/compiler/driver/version.vyx.in" "${OUTPUT}" @ONLY NEWLINE_STYLE LF)
