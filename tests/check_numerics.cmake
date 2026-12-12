# The SDK does not need native libraries to type-check or lower a client.
# Select installed backends with VYX_NUMERIC_TESTS=numerics,fft,ode.
cmake_minimum_required(VERSION 3.22)
get_filename_component(root "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/numeric-sdk")
string(REPLACE "," ";" installed "$ENV{VYX_NUMERIC_TESTS}")
set(suites numerics fft ode)
foreach(name IN LISTS installed)
    if(NOT name IN_LIST suites)
        message(FATAL_ERROR "Unknown VYX_NUMERIC_TESTS entry ${name}")
    endif()
endforeach()
foreach(name IN LISTS suites)
    set(dir "${work}/${name}")
    file(MAKE_DIRECTORY "${dir}")
    set(client "stdlib_${name}.vyx")
    configure_file("${root}/tests/${client}" "${dir}/${client}" COPYONLY)
    file(GLOB sources "${root}/stdlib/math/*.vyx" "${root}/stdlib/${name}/*.vyx")
    set(modules)
    foreach(src IN LISTS sources)
        list(APPEND modules --module-source "${src}")
    endforeach()
    execute_process(COMMAND "${COMPILER}" "${client}" ${modules} -O2 --emit=llvm -o client.ll
        WORKING_DIRECTORY "${dir}" COMMAND_ERROR_IS_FATAL ANY)
    if(name STREQUAL "numerics")
        file(WRITE "${dir}/mismatch.vyx" "module bad; use std.math; use std.numerics;\n"
            "fn mismatch(a: &Matrix<f64,2,3>, b: &Matrix<f64,4,1>) -> void { gemm(a, b); }\n")
        execute_process(COMMAND "${COMPILER}" mismatch.vyx ${modules} --emit=mir -o bad.mir
            WORKING_DIRECTORY "${dir}" RESULT_VARIABLE code ERROR_VARIABLE diagnostic)
        if(NOT code STREQUAL "1" OR NOT diagnostic MATCHES "no matching overload")
            message(FATAL_ERROR "Expected a GEMM shape diagnostic, got ${code}: ${diagnostic}")
        endif()
        file(READ "${dir}/client.ll" ir)
        foreach(call IN ITEMS "call <2 x double> @Sleef_sind2_u10" "call <4 x float> @Sleef_sinf4_u10"
                "call double @Sleef_sin_u10" "call float @Sleef_sinf_u10" "call void @cblas_dgemm"
                "call void @cblas_sgemm" "call double @gsl_stats_mean")
            string(FIND "${ir}" "${call}" index)
            if(index LESS 0)
                message(FATAL_ERROR "Missing numeric call in LLVM IR: ${call}")
            endif()
        endforeach()
    endif()
    if(name IN_LIST installed)
        file(WRITE "${dir}/Vyx.toml" "[project]\nname = \"verify_${name}\"\ndefault = \"app\"\n"
            "[dependencies]\nmath = \"std:math\"\n${name} = \"std:${name}\"\n"
            "[targets.app]\nsources = [\"${client}\"]\ndeps = [\"math\", \"${name}\"]\n")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_STDLIB=${root}/stdlib" "OPENBLAS_NUM_THREADS=1"
            "${COMPILER}" run WORKING_DIRECTORY "${dir}" RESULT_VARIABLE result TIMEOUT 120)
        if(NOT result STREQUAL "42")
            message(FATAL_ERROR "std.${name} project returned ${result}, expected 42")
        endif()
        message(STATUS "std.${name} native project passed")
    endif()
endforeach()
