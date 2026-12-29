cmake_minimum_required(VERSION 3.20)
if("$ENV{ANDROID_NDK_HOME}" STREQUAL "" OR "$ENV{VYX_ANDROID_PARALLEL_RUNTIME}" STREQUAL "")
    message(STATUS "Skipping Cacao Android. Set ANDROID_NDK_HOME and VYX_ANDROID_PARALLEL_RUNTIME.")
    return()
endif()
file(TO_CMAKE_PATH "$ENV{ANDROID_NDK_HOME}" ndk)
file(TO_CMAKE_PATH "$ENV{VYX_ANDROID_PARALLEL_RUNTIME}" parallel)
string(TOLOWER "${CMAKE_HOST_SYSTEM_NAME}" host)
set(tools "${ndk}/toolchains/llvm/prebuilt/${host}-x86_64/bin")
find_program(cc clang PATHS "${tools}" NO_DEFAULT_PATH REQUIRED)
find_program(readelf llvm-readelf PATHS "${tools}" NO_DEFAULT_PATH REQUIRED)
set(ENV{VYX_STDLIB} "${CMAKE_CURRENT_LIST_DIR}/../../stdlib")
set(ENV{VYX_HOST_CLANG} "${CLANG}")
set(ENV{VYX_CLANG} "${cc}")
file(MAKE_DIRECTORY "${OUT}")
file(WRITE "${OUT}/Vyx.toml" "[project]
name = \"cacao_android\"
default = \"app\"
[dependencies]
graphics = \"std:cacao\"
[systems.android]
parallel_runtime = \"${parallel}\"
[targets.app]
kind = \"shared\"
sources = [\"${CMAKE_CURRENT_LIST_DIR}/android.vyx\"]
deps = [\"graphics\"]
link_args = [\"-Wl,--no-undefined\"]
")
set(job_args)
if(NOT "$ENV{VYX_CACAO_TEST_JOBS}" STREQUAL "")
    if(NOT "$ENV{VYX_CACAO_TEST_JOBS}" MATCHES "^[1-9][0-9]*$")
        message(FATAL_ERROR "VYX_CACAO_TEST_JOBS must be a positive worker count")
    endif()
    list(APPEND job_args -j "$ENV{VYX_CACAO_TEST_JOBS}")
endif()
execute_process(COMMAND "${COMPILER}" build --triplet aarch64-linux-android29 --target app
    --artifact-file "${OUT}/artifact.txt" -O2 ${job_args} WORKING_DIRECTORY "${OUT}" COMMAND_ERROR_IS_FATAL ANY)
file(READ "${OUT}/artifact.txt" app)
string(STRIP "${app}" app)
get_filename_component(bin "${app}" DIRECTORY)
get_filename_component(work "${bin}" DIRECTORY)
set(package "${work}/std.cacao")
set(platform android)
include("${CMAKE_CURRENT_LIST_DIR}/check_release.cmake")
execute_process(COMMAND "${CMAKE_COMMAND}" "-Dpackage=${package}"
    "-Dinterface=${work}/vyx/modules/interfaces/std/cacao.vyi"
    -P "${CMAKE_CURRENT_LIST_DIR}/check_api.cmake" COMMAND_ERROR_IS_FATAL ANY)
file(READ "${work}/vyx/modules/interfaces/std/cacao/native.vyi" published)
if(NOT published MATCHES "fn set_android" OR NOT published MATCHES "fn MakeCurrent"
   OR published MATCHES "fn set_(win32|xcb|xlib|wayland)|public GlWindow|dci_feature")
    message(FATAL_ERROR "Incorrect Android native window or GLES declarations")
endif()
execute_process(COMMAND "${readelf}" -hd --dyn-syms --wide "${app}"
    OUTPUT_VARIABLE elf COMMAND_ERROR_IS_FATAL ANY)
if(NOT elf MATCHES "Machine: +AArch64" OR NOT elf MATCHES " cacao_probe"
   OR NOT elf MATCHES "UND +_ZN5Cacao8Instance6Create" OR elf MATCHES "__dci_expr_|UND +cacao_")
    message(FATAL_ERROR "Expected arm64 Android shared library with direct Cacao C++ calls")
endif()
foreach(lib IN ITEMS libCacao.so libslang-compiler.so libc++_shared.so libvyx_parallel.so)
    string(FIND "${elf}" "Shared library: [${lib}]" index)
    if(index EQUAL -1 OR NOT EXISTS "${bin}/${lib}")
        message(FATAL_ERROR "Missing Android dependency ${lib}")
    endif()
endforeach()
message(STATUS "Verified Cacao Android arm64 linkage, runtime files and target-specific bindings")
