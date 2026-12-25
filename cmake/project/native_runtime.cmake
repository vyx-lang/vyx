# Executable and shared-library clients need an application runtime built
# for the exact target ABI and system headers, never the host archive.
function(vyx_native_runtime target)
    set(src "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../../runtime")
    set(out "${CMAKE_CURRENT_BINARY_DIR}/target-runtime")
    file(MAKE_DIRECTORY "${out}")
    include("${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../NativeAsync.cmake")
    vyx_build_async(objects "${compiler}" "${clang}" "${src}" "${out}/async.o" "${system}"
        FLAGS ${object_flags} ENVIRONMENT ${frontend_env})
    list(APPEND objects "${out}/memory.o")
    add_custom_command(OUTPUT "${out}/memory.o"
        COMMAND "${compiler}" opt "${src}/memory.mlir" --emit=llvm
                --passes "builtin.module(convert-arith-to-llvm,convert-func-to-llvm,reconcile-unrealized-casts)"
                -o "${out}/memory.ll"
        COMMAND "${clang}" ${object_flags} -O2 -Wno-override-module -c "${out}/memory.ll" -o "${out}/memory.o"
        DEPENDS "${src}/memory.mlir" "${compiler}" "${clang}" VERBATIM)
    foreach(unit panic streams text heap console statics)
        set(object "${out}/${unit}.o")
        set(source "${src}/${unit}.vyx")
        if(system STREQUAL "android" AND unit STREQUAL "streams" AND t MATCHES "android(eabi)?[0-9]+$")
            string(REGEX MATCH "[0-9]+$" api "${t}")
            if(api LESS 23)
                set(source "${src}/android/streams.vyx")
            endif()
        endif()
        add_custom_command(OUTPUT "${object}"
            COMMAND "${CMAKE_COMMAND}" -E env ${frontend_env} "${compiler}"
                    "${source}" --emit=llvm -o "${out}/${unit}.ll"
            COMMAND "${clang}" ${object_flags} -O2 -Wno-override-module -c "${out}/${unit}.ll" -o "${object}"
            DEPENDS "${source}" "${compiler}" "${clang}" VERBATIM)
        list(APPEND objects "${object}")
    endforeach()
    add_library("${target}" STATIC ${objects})
    set_target_properties("${target}" PROPERTIES LINKER_LANGUAGE C)
    set_property(TARGET "${target}" PROPERTY RULE_LAUNCH_LINK "\"${compiler}\" link --driver-command")
endfunction()
