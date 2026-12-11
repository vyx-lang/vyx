# Both current stages use this Vyx caller of the LLVM and MLIR C APIs.
enable_language(C)
get_filename_component(vyx_llvm_prefix "${VYX_MLIR_OPT}" DIRECTORY)
get_filename_component(vyx_llvm_prefix "${vyx_llvm_prefix}" DIRECTORY)
find_package(zstd CONFIG QUIET HINTS "${vyx_llvm_prefix}")
find_package(MLIR REQUIRED CONFIG HINTS "${vyx_llvm_prefix}" /usr/lib/llvm-18)
if(NOT LLVM_VERSION_MAJOR EQUAL 18)
    message(FATAL_ERROR "Vyxc requires the MLIR 18 SDK. Set MLIR_DIR to its CMake package directory.")
endif()

function(vyx_mlir_link target)
    target_link_libraries("${target}" PRIVATE MLIRCAPIIR MLIRCAPILLVM MLIRCAPIRegisterEverything MLIRCAPITarget)
    if(TARGET LLVM)
        target_link_libraries("${target}" PRIVATE LLVM)
    else()
        target_link_libraries("${target}" PRIVATE LLVMCore)
    endif()
    set_target_properties("${target}" PROPERTIES
        C_VISIBILITY_PRESET hidden LINKER_LANGUAGE CXX MSVC_RUNTIME_LIBRARY MultiThreadedDLL
        LIBRARY_OUTPUT_DIRECTORY "${bin}" RUNTIME_OUTPUT_DIRECTORY "${bin}")
endfunction()

set(VYX_MLIR_LIBRARY "${bin}/${CMAKE_SHARED_LIBRARY_PREFIX}vyx_mlir${CMAKE_SHARED_LIBRARY_SUFFIX}")

function(vyx_build_mlir runtime)
    set(sources runtime/mlir/api.vyx runtime/mlir/builder.vyx runtime/mlir/sdk.vyx
        runtime/mlir/llvm_opt.vyx runtime/mlir/opt_file.vyx)
    list(TRANSFORM sources PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")
    set(ir "${bin}/mlir-sdk.ll")
    set(object "${bin}/mlir-sdk${obj}")
    add_custom_command(OUTPUT "${object}" BYPRODUCTS "${ir}"
        COMMAND ${seed_command} ${sources} --emit=llvm -o "${ir}"
        COMMAND "${VYX_CLANG}" ${app_flags} -Wno-override-module -O2 -c "${ir}" -o "${object}"
        DEPENDS ${seed_inputs} ${sources} VERBATIM)
    add_custom_target(vyx_mlir_runtime DEPENDS "${runtime}")
    add_library(vyx_mlir SHARED "${object}")
    vyx_mlir_link(vyx_mlir)
    add_dependencies(vyx_mlir vyx_mlir_runtime)
    target_link_libraries(vyx_mlir PRIVATE "${runtime}")
    if(NOT TARGET LLVM)
        target_link_libraries(vyx_mlir PRIVATE LLVMIRReader LLVMBitWriter LLVMAnalysis LLVMPasses)
    endif()
    if(APPLE)
        target_link_options(vyx_mlir PRIVATE "LINKER:-exported_symbol,_vyx_mlir_transform_v3"
            "LINKER:-exported_symbol,_vyx_llvm_optimize_v1" "LINKER:-exported_symbol,_vyx_mlir_optimize_file_v1")
    elseif(UNIX)
        set(exports "${bin}/mlir-sdk.exports")
        file(GENERATE OUTPUT "${exports}" CONTENT "{ global: vyx_mlir_transform_v3; vyx_llvm_optimize_v1; vyx_mlir_optimize_file_v1; local: *; };\n")
        target_link_options(vyx_mlir PRIVATE "LINKER:--version-script=${exports}")
        set_property(TARGET vyx_mlir APPEND PROPERTY LINK_DEPENDS "${exports}")
    endif()
    if(WIN32)
        find_file(vyx_mlir_zlib NAMES zlib.dll zlib1.dll HINTS "${LLVM_TOOLS_BINARY_DIR}" "${vyx_llvm_prefix}/bin")
        find_file(vyx_mlir_zstd NAMES zstd.dll libzstd.dll HINTS "${LLVM_TOOLS_BINARY_DIR}" "${vyx_llvm_prefix}/bin")
        foreach(dependency IN ITEMS vyx_mlir_zlib vyx_mlir_zstd)
            if(${dependency})
                add_custom_command(TARGET vyx_mlir POST_BUILD
                    COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${${dependency}}" "${bin}" VERBATIM)
                install(FILES "${${dependency}}" DESTINATION bin)
            endif()
        endforeach()
    endif()
    install(TARGETS vyx_mlir)
endfunction()
