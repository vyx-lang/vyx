cmake_minimum_required(VERSION 3.20)
project(std_logger LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreaded)
set(SPDLOG_BUILD_SHARED OFF CACHE BOOL "" FORCE)
set(SPDLOG_BUILD_EXAMPLE OFF CACHE BOOL "" FORCE)
set(SPDLOG_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(SPDLOG_INSTALL OFF CACHE BOOL "" FORCE)
set(SPDLOG_NO_EXCEPTIONS ON CACHE BOOL "" FORCE)
add_subdirectory("${SPDLOG_SOURCE}" upstream EXCLUDE_FROM_ALL)
set_target_properties(spdlog PROPERTIES ARCHIVE_OUTPUT_DIRECTORY "${OUTPUT_DIR}")

# Stage the checked-in module next to the target's contract.
configure_file("${CMAKE_CURRENT_LIST_DIR}/../native/bindings.vyx" "${OUTPUT_DIR}/spdlog.vyx" COPYONLY)

# Only the upstream headers and the argument types of the requested calls
# are inputs. The C++ adapter resolves overloads and materializes templates.
set(contract "${OUTPUT_DIR}/spdlog.dcib")
set(instances "${CMAKE_CURRENT_BINARY_DIR}/instances.cpp")
set(include "${SPDLOG_SOURCE}/include")
set(headers "${include}/spdlog/spdlog.h" "${include}/spdlog/common.h")
get_filename_component(dci_dir "${DCI_TOOL}" DIRECTORY)
file(GLOB dci_sources CONFIGURE_DEPENDS "${dci_dir}/*.py" "${dci_dir}/schema/*.json")
set(level spdlog::level::level_enum)
add_custom_command(OUTPUT "${instances}" "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" adapter --language cpp ${headers}
        --toolchain clang --compiler "${CMAKE_CXX_COMPILER}" --extractor "${CMAKE_CXX_COMPILER}"
        --target "${TRIPLE}" --std c++17 -I "${include}"
        --artifact "$<TARGET_FILE:spdlog>" --implementation "${SPDLOG_SOURCE}/src/spdlog.cpp"
        --compile-flags=-fno-exceptions
        --compile-flags=-DSPDLOG_COMPILED_LIB --compile-flags=-DSPDLOG_NO_EXCEPTIONS
        --compile-flags=-DFMT_USE_EXCEPTIONS=0
        --export-function "spdlog::log(${level},spdlog::string_view_t)"
        --export-function "spdlog::*"
        --instantiate-out "${instances}" -o "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" validate --strict "${contract}"
    DEPENDS spdlog ${headers} "${DCI_TOOL}" ${dci_sources}
    COMMENT "Extracting native calls from the spdlog public headers" VERBATIM)
add_library(spdlog_instances STATIC "${instances}")
target_link_libraries(spdlog_instances PRIVATE spdlog)
target_compile_options(spdlog_instances PRIVATE -fno-exceptions)
set_target_properties(spdlog_instances PROPERTIES ARCHIVE_OUTPUT_DIRECTORY "${OUTPUT_DIR}")
add_custom_target(bindings DEPENDS spdlog_instances "${contract}")
