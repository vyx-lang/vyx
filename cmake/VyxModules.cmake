include_guard(GLOBAL)

# Use the selected compiler as the dependency scanner. Group source parts in
# caller order; that order also determines static initialization within a module.
function(vyx_add_executable target)
    cmake_parse_arguments(PARSE_ARGV 1 arg "" "COMPILER;CLANG;RUNTIME" "SOURCES")
    if(arg_UNPARSED_ARGUMENTS OR arg_KEYWORDS_MISSING_VALUES OR NOT arg_SOURCES)
        message(FATAL_ERROR "vyx_add_executable expects COMPILER, CLANG, RUNTIME and SOURCES")
    endif()
    foreach(tool IN ITEMS COMPILER CLANG RUNTIME)
        if(NOT EXISTS "${arg_${tool}}")
            message(FATAL_ERROR "Missing Vyx ${tool}: ${arg_${tool}}")
        endif()
    endforeach()
    set(root "${CMAKE_CURRENT_BINARY_DIR}/vyx/${target}")
    set(api "${root}/interfaces")
    set(modules)
    set(sources)
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${arg_COMPILER}")
    foreach(input IN LISTS arg_SOURCES)
        get_filename_component(src "${input}" REALPATH BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
        if(src IN_LIST sources)
            message(FATAL_ERROR "Duplicate Vyx source: ${src}")
        endif()
        list(APPEND sources "${src}")
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${src}")
        execute_process(COMMAND "${arg_COMPILER}" "${src}" --emit=deps
            OUTPUT_VARIABLE header OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
        string(REPLACE "\r" "" header "${header}")
        string(REPLACE "\n" ";" lines "${header}")
        list(POP_FRONT lines declaration)
        if(NOT declaration MATCHES "^module ([a-zA-Z_][a-zA-Z_0-9.]*)$")
            message(FATAL_ERROR "Invalid module header from ${src}: ${declaration}")
        endif()
        set(mod "${CMAKE_MATCH_1}")
        if(NOT mod IN_LIST modules)
            list(APPEND modules "${mod}")
            set(parts_${mod})
            set(imports_${mod})
            string(REPLACE "." "/" relative "${mod}")
            set(iface_${mod} "${api}/${relative}.vyi")
        endif()
        list(APPEND parts_${mod} "${src}")
        foreach(line IN LISTS lines)
            if(NOT line MATCHES "^use ([a-zA-Z_][a-zA-Z_0-9.]*)$")
                message(FATAL_ERROR "Invalid dependency from ${src}: ${line}")
            endif()
            list(APPEND imports_${mod} "${CMAKE_MATCH_1}")
        endforeach()
    endforeach()

    # Compute reachability before emitting commands. Mutually reachable
    # modules exchange declarations from source during interface publication.
    # Consumers of a component wait for every final interface they may read.
    foreach(mod IN LISTS modules)
        set(work ${imports_${mod}})
        set(reachable_${mod})
        while(NOT "${work}" STREQUAL "")
            list(POP_BACK work dep)
            if(NOT dep IN_LIST modules)
                message(FATAL_ERROR "Vyx module ${mod} imports missing module ${dep}")
            endif()
            if(NOT dep IN_LIST reachable_${mod})
                list(APPEND reachable_${mod} "${dep}")
                list(APPEND work ${imports_${dep}})
            endif()
        endwhile()
    endforeach()

    set(objects)
    foreach(mod IN LISTS modules)
        set(interface_inputs)
        set(peer_flags)
        set(final_interfaces)
        foreach(dep IN LISTS reachable_${mod})
            if(dep STREQUAL mod)
                continue()
            endif()
            list(APPEND final_interfaces "${iface_${dep}}")
            if(mod IN_LIST reachable_${dep})
                foreach(peer_file IN LISTS parts_${dep})
                    list(APPEND peer_flags --module-source "${dep}=${peer_file}")
                    list(APPEND interface_inputs "${peer_file}")
                endforeach()
            else()
                list(APPEND interface_inputs "${iface_${dep}}")
            endif()
        endforeach()
        set(iface "${iface_${mod}}")
        get_filename_component(dir "${iface}" DIRECTORY)
        set(obj "${root}/objects/${mod}.o")
        add_custom_command(OUTPUT "${iface}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${dir}"
            COMMAND "${arg_COMPILER}" ${parts_${mod}} ${peer_flags} --interface-root "${api}" --emit=vyi -o "${iface}.tmp"
            COMMAND "${CMAKE_COMMAND}" "-DINPUT=${iface}.tmp" "-DOUTPUT=${iface}"
                -P "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/publish-interface.cmake"
            DEPENDS "${arg_COMPILER}" ${parts_${mod}} ${interface_inputs} "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/publish-interface.cmake"
            COMMENT "Publishing Vyx interface ${mod}" VERBATIM)
        add_custom_command(OUTPUT "${obj}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${root}/objects"
            COMMAND "${arg_COMPILER}" ${parts_${mod}} --interface-root "${api}" --emit=obj -o "${obj}.tmp"
            COMMAND "${CMAKE_COMMAND}" -E rename "${obj}.tmp" "${obj}"
            DEPENDS "${arg_COMPILER}" "${iface}" ${parts_${mod}} ${final_interfaces}
            COMMENT "Compiling Vyx module ${mod}" VERBATIM)
        list(APPEND objects "${obj}")
    endforeach()
    set(executable "${root}/${target}${CMAKE_EXECUTABLE_SUFFIX}")
    set(libraries "${arg_RUNTIME}")
    if(UNIX)
        list(APPEND libraries -lm)
    endif()
    add_custom_command(OUTPUT "${executable}"
        COMMAND "${arg_CLANG}" ${objects} ${libraries} -o "${executable}"
        DEPENDS "${arg_CLANG}" "${arg_RUNTIME}" ${objects}
        COMMENT "Linking Vyx executable ${target}" VERBATIM)
    add_custom_target("${target}" ALL DEPENDS "${executable}")
    set_property(TARGET "${target}" PROPERTY VYX_EXECUTABLE "${executable}")
endfunction()
