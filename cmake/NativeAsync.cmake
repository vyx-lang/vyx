# Build the Vyx scheduler with the target's context backend. ABI constants
# come from the target headers and require no target executable or C object.
function(vyx_build_async result compiler clang runtime output platform)
    cmake_parse_arguments(PARSE_ARGV 6 arg "" "" "FLAGS;ENVIRONMENT;DEPENDS")
    get_filename_component(directory "${output}" DIRECTORY)
    get_filename_component(extension "${output}" EXT)
    get_filename_component(stem "${output}" NAME_WE)
    set(ir "${directory}/${stem}.ll")
    set(sources "${runtime}/tls.vyx" "${runtime}/async/scheduler.vyx")
    set(objects "${output}")
    if(platform STREQUAL "windows")
        list(APPEND sources "${runtime}/async/windows.vyx")
        set(assembly "${runtime}/async/windows.S")
    else()
        set(layout "${directory}/${stem}-layout.vyx")
        set(probe_ir "${directory}/${stem}-layout.ll")
        set(probe "${runtime}/async/layout.c")
        set(generator "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/GenerateNativeLayout.cmake")
        add_custom_command(OUTPUT "${layout}" BYPRODUCTS "${probe_ir}"
            COMMAND "${clang}" ${arg_FLAGS} -std=c11 -S -emit-llvm "${probe}" -o "${probe_ir}"
            COMMAND "${CMAKE_COMMAND}" "-DINPUT=${probe_ir}" "-DOUTPUT=${layout}" "-DMODULE=vyx.runtime.native"
                    -P "${generator}"
            DEPENDS "${probe}" "${generator}" "${clang}" VERBATIM)
        list(APPEND sources "${layout}" "${runtime}/async/posix.vyx")
        if(platform STREQUAL "android")
            list(APPEND sources "${runtime}/async/android.vyx")
            set(assembly "${runtime}/android/context.S")
        else()
            list(APPEND sources "${runtime}/async/ucontext.vyx")
        endif()
    endif()
    if(assembly)
        set(assembly_object "${directory}/${stem}-platform${extension}")
        add_custom_command(OUTPUT "${assembly_object}"
            COMMAND "${clang}" ${arg_FLAGS} -c "${assembly}" -o "${assembly_object}"
            DEPENDS "${assembly}" "${clang}" VERBATIM)
        list(APPEND objects "${assembly_object}")
    endif()
    add_custom_command(OUTPUT "${output}" BYPRODUCTS "${ir}"
        COMMAND "${CMAKE_COMMAND}" -E env ${arg_ENVIRONMENT} "${compiler}" ${sources} --emit=llvm -o "${ir}"
        COMMAND "${clang}" ${arg_FLAGS} -Wno-override-module -O2 -c "${ir}" -o "${output}"
        DEPENDS ${sources} "${compiler}" "${clang}" ${arg_DEPENDS} VERBATIM)
    set(${result} ${objects} PARENT_SCOPE)
endfunction()
