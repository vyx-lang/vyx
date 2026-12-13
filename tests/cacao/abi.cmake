# Both probes print the same sequence of type sizes, alignments and field
# offsets. Derive only the list of names from the binding, never the values.
set(native "${tests}/../stdlib/cacao/native.vyx")
file(STRINGS "${native}" lines)
set(c "#include <CacaoC.h>\n#include <stdio.h>\nint main(void) {\n")
set(v [=[module std.cacao;
use std.collections;
fn address(p: rawptr) -> usize { return ptr_read(ptr_from_ref(&p) as rawptr as *usize); }
fn main() -> i32 {
]=])
set(count 0)
foreach(line IN LISTS lines)
    if(line MATCHES "^struct (Cacao[A-Za-z0-9_]+) [{]")
        set(type "${CMAKE_MATCH_1}")
        string(APPEND c "printf(\"${type} %zu %zu\\n\", sizeof(${type}), _Alignof(${type}));\n")
        string(APPEND v "{ var block = Vec<${type}>::with_capacity(1); let p = block.as_mut_ptr();\n"
            "let size = sizeof::<${type}>(); let align = alignof::<${type}>(); print(\"${type} \${size} \${align}\\n\");\n")
        math(EXPR count "${count} + 1")
    elseif(type AND line MATCHES "^    ([a-z0-9_]+): ")
        set(field "${CMAKE_MATCH_1}")
        set(member "${field}")
        if(field STREQUAL "kind")
            set(member type)
        endif()
        string(APPEND c "printf(\"${field} %zu\\n\", offsetof(${type}, ${member}));\n")
        string(APPEND v "{ let offset = address(ptr_from_ref(&p[0].${field}) as rawptr) - address(p as rawptr); "
            "print(\"${field} \${offset}\\n\"); }\n")
    elseif(type AND line MATCHES "^[}]")
        string(APPEND v "}\n")
        unset(type)
    endif()
endforeach()
if(count LESS 1 OR type)
    message(FATAL_ERROR "Failed to enumerate Cacao records")
endif()
file(WRITE "${OUT}/layout.c" "${c}return 0; }\n")
file(WRITE "${OUT}/layout.vyx" "${v}return 0; }\n")
file(GLOB collections LIST_DIRECTORIES false "${tests}/../stdlib/collections/*.vyx")
set(modules)
foreach(src IN LISTS collections)
    list(APPEND modules --module-source "${src}")
endforeach()
execute_process(COMMAND "${CLANG}" -std=c11 "-I${headers}" layout.c -o layout-c.exe
    WORKING_DIRECTORY "${OUT}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" "${native}" layout.vyx ${modules} --emit=exe -o layout-vyx.exe
    WORKING_DIRECTORY "${OUT}" COMMAND_ERROR_IS_FATAL ANY)
foreach(lang IN ITEMS c vyx)
    execute_process(COMMAND "${OUT}/layout-${lang}.exe" WORKING_DIRECTORY "${OUT}"
        OUTPUT_VARIABLE layout_${lang} COMMAND_ERROR_IS_FATAL ANY)
endforeach()
if(NOT layout_c STREQUAL layout_vyx)
    file(WRITE "${OUT}/layout-c.txt" "${layout_c}")
    file(WRITE "${OUT}/layout-vyx.txt" "${layout_vyx}")
    message(FATAL_ERROR "Cacao layout mismatch. Compare layout-c.txt and layout-vyx.txt in ${OUT}")
endif()
message(STATUS "Cacao ABI verified for ${count} records")
