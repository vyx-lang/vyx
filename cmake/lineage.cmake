# Build every pinned compiler with its own runtime and the preceding compiler.
# The oldest transition predates this file and explicitly uses its C++ path.
function(vyx_build_lineage)
    include(ExternalProject)
    find_package(Git REQUIRED)
    string(REPLACE ";" "|" prefix_path "${CMAKE_PREFIX_PATH}")
    set(previous "")
    foreach(revision IN LISTS transitions)
        string(LENGTH "${revision}" length)
        if(NOT length EQUAL 40 OR NOT revision MATCHES "^[0-9a-f]+$")
            message(FATAL_ERROR "Expected a full transition commit SHA in bootstrap/lineage.txt: ${revision}")
        endif()
        execute_process(COMMAND "${GIT_EXECUTABLE}" rev-parse --verify "${revision}^{commit}"
            WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}" OUTPUT_VARIABLE resolved OUTPUT_STRIP_TRAILING_WHITESPACE
            COMMAND_ERROR_IS_FATAL ANY)
        if(NOT resolved STREQUAL revision OR revision STREQUAL previous)
            message(FATAL_ERROR "Expected a distinct commit object: ${revision}")
        endif()
        if(previous)
            execute_process(COMMAND "${GIT_EXECUTABLE}" merge-base --is-ancestor "${previous}" "${revision}"
                WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}" COMMAND_ERROR_IS_FATAL ANY)
            set(seed_options "-DVYX_SEED_COMPILER=${mother}")
            set(dependencies DEPENDS "transition-${previous}")
        elseif(VYX_BOOTSTRAP_FROM_SNAPSHOT)
            # The frozen v1 project selects its MLIR snapshot when C++ is disabled.
            set(seed_options "-DVYX_BOOTSTRAP_FROM_CPP=OFF")
        else()
            set(seed_options "-DVYX_BOOTSTRAP_FROM_CPP=ON")
            set(dependencies "")
        endif()
        set(root "${CMAKE_BINARY_DIR}/transitions/${revision}")
        set(mother "${root}/build/vyxc_stage2${exe}")
        ExternalProject_Add("transition-${revision}"
            PREFIX "${root}"
            SOURCE_DIR "${root}/source"
            BINARY_DIR "${root}/build"
            LIST_SEPARATOR "|"
            DOWNLOAD_COMMAND "${CMAKE_COMMAND}" "-Dgit=${GIT_EXECUTABLE}" "-Drepo=${CMAKE_SOURCE_DIR}"
                "-Dsha=${revision}" "-Ddest=<SOURCE_DIR>" -P "${CMAKE_SOURCE_DIR}/cmake/export-commit.cmake"
            UPDATE_COMMAND ""
            CMAKE_ARGS ${seed_options} "-DVYX_MLIR_OPT=${VYX_MLIR_OPT}"
                "-DVYX_MLIR_TRANSLATE=${VYX_MLIR_TRANSLATE}" "-DVYX_CLANG=${VYX_CLANG}"
                "-DCMAKE_PREFIX_PATH:STRING=${prefix_path}" "-DMLIR_DIR=${MLIR_DIR}"
                "-DLLVM_DIR=${LLVM_DIR}" "-Dzstd_DIR=${zstd_DIR}" "-DTBB_DIR=${TBB_DIR}"
                "-DVYX_AR=${VYX_AR}" "-DCMAKE_MAKE_PROGRAM=${CMAKE_MAKE_PROGRAM}"
            BUILD_COMMAND "${CMAKE_COMMAND}" --build <BINARY_DIR> --config $<IF:$<BOOL:$<CONFIG>>,$<CONFIG>,Release> --target bootstrap
            BUILD_BYPRODUCTS "${mother}"
            INSTALL_COMMAND "" ${dependencies})
        set(previous "${revision}")
    endforeach()
    execute_process(COMMAND "${GIT_EXECUTABLE}" merge-base --is-ancestor "${previous}" HEAD
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}" COMMAND_ERROR_IS_FATAL ANY)
    message(STATUS "Vyx bootstrap mother: ${previous}")
    set(seed "${mother}" PARENT_SCOPE)
    set(seed_target "transition-${previous}" PARENT_SCOPE)
endfunction()
