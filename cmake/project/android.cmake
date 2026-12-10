# Executable and shared-library clients need an application runtime built for
# the same Android ABI and API level as their Vyx modules.
function(vyx_android_runtime target)
    set(src "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../../runtime")
    set(out "${CMAKE_CURRENT_BINARY_DIR}/android-runtime")
    file(MAKE_DIRECTORY "${out}")
    set(objects "${out}/context.o" "${out}/memory.o")
    add_custom_command(OUTPUT "${out}/context.o"
        COMMAND "${clang}" ${object_flags} -c "${src}/android/context.S" -o "${out}/context.o"
        DEPENDS "${src}/android/context.S" "${clang}" VERBATIM)
    add_custom_command(OUTPUT "${out}/memory.o"
        COMMAND "${opt}" "${src}/memory.mlir" --convert-arith-to-llvm --convert-func-to-llvm
                --reconcile-unrealized-casts -o "${out}/memory.mlir"
        COMMAND "${translate}" --mlir-to-llvmir "${out}/memory.mlir" -o "${out}/memory.ll"
        COMMAND "${clang}" ${object_flags} -O2 -Wno-override-module -c "${out}/memory.ll" -o "${out}/memory.o"
        DEPENDS "${src}/memory.mlir" "${clang}" "${opt}" "${translate}" VERBATIM)
    foreach(unit panic streams text heap console)
        set(object "${out}/${unit}.o")
        set(source "${src}/${unit}.vyx")
        if(unit STREQUAL "streams" AND t MATCHES "android(eabi)?[0-9]+$")
            string(REGEX MATCH "[0-9]+$" api "${t}")
            if(api LESS 23)
                set(source "${src}/android/streams.vyx")
            endif()
        endif()
        add_custom_command(OUTPUT "${object}"
            COMMAND "${CMAKE_COMMAND}" -E env ${frontend_env} "${compiler}"
                    "${source}" --emit=llvm -o "${out}/${unit}.ll"
            COMMAND "${clang}" ${object_flags} -O2 -Wno-override-module -c "${out}/${unit}.ll" -o "${object}"
            DEPENDS "${source}" "${compiler}" "${clang}" "${opt}" "${translate}" VERBATIM)
        list(APPEND objects "${object}")
    endforeach()
    add_library("${target}" STATIC "${src}/async.c" "${src}/native_abi.c" "${src}/statics.c" ${objects})
    target_compile_options("${target}" PRIVATE ${object_flags} -O2)
endfunction()
