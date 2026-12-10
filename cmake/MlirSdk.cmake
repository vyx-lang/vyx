# The current compiler loads an MLIR C binding built for its host. The frozen
# ancestors and the initial source-to-MLIR link continue to use their own tools.
enable_language(C)
get_filename_component(vyx_llvm_prefix "${VYX_MLIR_OPT}" DIRECTORY)
get_filename_component(vyx_llvm_prefix "${vyx_llvm_prefix}" DIRECTORY)
find_package(zstd CONFIG QUIET HINTS "${vyx_llvm_prefix}")
find_package(MLIR REQUIRED CONFIG HINTS "${vyx_llvm_prefix}" /usr/lib/llvm-18)
if(NOT LLVM_VERSION_MAJOR EQUAL 18)
    message(FATAL_ERROR "Vyxc requires the MLIR 18 SDK. Set MLIR_DIR to its CMake package directory.")
endif()

add_library(vyx_mlir SHARED runtime/mlir/builder.c runtime/mlir/sdk.c)
target_include_directories(vyx_mlir SYSTEM PRIVATE ${MLIR_INCLUDE_DIRS} ${LLVM_INCLUDE_DIRS})
target_link_libraries(vyx_mlir PRIVATE MLIRCAPIIR MLIRCAPILLVM MLIRCAPIRegisterEverything MLIRCAPITarget)
if(TARGET LLVM)
    target_link_libraries(vyx_mlir PRIVATE LLVM)
else()
    target_link_libraries(vyx_mlir PRIVATE LLVMCore)
endif()
set_target_properties(vyx_mlir PROPERTIES
    C_VISIBILITY_PRESET hidden
    LINKER_LANGUAGE CXX
    MSVC_RUNTIME_LIBRARY MultiThreadedDLL
    LIBRARY_OUTPUT_DIRECTORY "${bin}"
    RUNTIME_OUTPUT_DIRECTORY "${bin}")
set(VYX_MLIR_LIBRARY "${bin}/${CMAKE_SHARED_LIBRARY_PREFIX}vyx_mlir${CMAKE_SHARED_LIBRARY_SUFFIX}")
install(TARGETS vyx_mlir)
if(WIN32)
    find_file(vyx_mlir_zlib NAMES zlib.dll zlib1.dll HINTS "${LLVM_TOOLS_BINARY_DIR}" "${vyx_llvm_prefix}/bin")
    find_file(vyx_mlir_zstd NAMES zstd.dll libzstd.dll HINTS "${LLVM_TOOLS_BINARY_DIR}" "${vyx_llvm_prefix}/bin")
    foreach(dependency IN ITEMS vyx_mlir_zlib vyx_mlir_zstd)
        if(${dependency})
            add_custom_command(TARGET vyx_mlir POST_BUILD
                COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${${dependency}}" "${bin}"
                VERBATIM)
            install(FILES "${${dependency}}" DESTINATION bin)
        endif()
    endforeach()
endif()
