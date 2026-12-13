cmake_minimum_required(VERSION 3.20)
if("$ENV{VYX_CACAO_TESTS}" STREQUAL "")
    message(STATUS "Skipping Cacao GPU tests. Set VYX_CACAO_TESTS=vk,11,12,gl,wgpu to choose available backends.")
    return()
endif()
string(REPLACE "," ";" backends "$ENV{VYX_CACAO_TESTS}")
foreach(api IN LISTS backends)
    if(NOT api MATCHES "^(vk|11|12|gl|wgpu)$")
        message(FATAL_ERROR "Unknown Cacao backend ${api}")
    endif()
endforeach()
set(tests "${CMAKE_CURRENT_LIST_DIR}")
set(ENV{VYX_STDLIB} "${tests}/../stdlib")
file(MAKE_DIRECTORY "${OUT}")
set(manifest "[project]\nname = \"cacao_client\"\ndefault = \"device\"\n[dependencies]\ngraphics = \"std:cacao\"\ncollections = \"std:collections\"\n")
set(clients device buffer render)
foreach(client IN LISTS clients)
    set(src "stdlib_cacao_${client}")
    if(client STREQUAL "device")
        set(src stdlib_cacao)
    endif()
    string(APPEND manifest "[targets.${client}]\nkind = \"exe\"\nsources = [\"${tests}/${src}.vyx\"]\ndeps = [\"graphics\", \"collections\"]\n")
endforeach()
file(WRITE "${OUT}/Vyx.toml" "${manifest}")
execute_process(COMMAND "${COMPILER}" metadata WORKING_DIRECTORY "${OUT}"
                OUTPUT_QUIET COMMAND_ERROR_IS_FATAL ANY)
file(SHA256 "${OUT}/Vyx.lock" before)
foreach(client IN LISTS clients)
    set(receipt "${OUT}/${client}.txt")
    execute_process(COMMAND "${COMPILER}" build --locked --target "${client}" --artifact-file "${receipt}" -O2
        WORKING_DIRECTORY "${OUT}" COMMAND_ERROR_IS_FATAL ANY)
    file(READ "${receipt}" program)
    string(STRIP "${program}" program)
    get_filename_component(bin "${program}" DIRECTORY)
    get_filename_component(work "${bin}" DIRECTORY)
    foreach(api IN LISTS backends)
        file(MAKE_DIRECTORY "${OUT}/run-${api}")
        execute_process(COMMAND "${program}" "${api}" "${tests}/cacao/triangle.slang"
            "${tests}/../stdlib/cacao/shaders/readback.slang" WORKING_DIRECTORY "${OUT}/run-${api}"
            TIMEOUT 90 RESULT_VARIABLE result OUTPUT_VARIABLE output ERROR_VARIABLE error)
        if(NOT result EQUAL 42)
            message(FATAL_ERROR "${api} ${client} exited ${result}\n${output}\n${error}")
        endif()
        # A validation layer can report API violations without changing the exit code.
        if(api STREQUAL "vk" AND "${output}\n${error}" MATCHES "Validation Error|VUID-|SYNC-HAZARD-")
            message(FATAL_ERROR "Vulkan validation failed for ${client}\n${output}\n${error}")
        endif()
        if(api STREQUAL "vk" AND client STREQUAL "render" AND
           NOT output MATCHES "Vulkan native and shader copies matched 24576 bytes")
            message(FATAL_ERROR "Vulkan readback comparison did not run\n${output}")
        endif()
        message(STATUS "Cacao ${api} ${client} passed. ${output}")
    endforeach()
endforeach()
file(SHA256 "${OUT}/Vyx.lock" after)
if(NOT before STREQUAL after)
    message(FATAL_ERROR "Locked client build modified Vyx.lock")
endif()

function(reject body expected)
    file(WRITE "${OUT}/invalid.vyx" "module invalid; use std.cacao; use std.collections;\n${body}\n")
    execute_process(COMMAND "${COMPILER}" invalid.vyx --interface-root "${work}/vyx/modules/interfaces" --emit=mir
                    WORKING_DIRECTORY "${OUT}" RESULT_VARIABLE code ERROR_VARIABLE diagnostic OUTPUT_QUIET)
    if(NOT code EQUAL 1 OR NOT diagnostic MATCHES "${expected}")
        message(FATAL_ERROR "Expected '${expected}' from ${body}\n${diagnostic}")
    endif()
endfunction()
reject("fn bad() -> Result<Buffer<'static>,CacaoError> { let d = Device::open()?; return d.buffer(32); }"
       "borrow outlives its owner")
reject("fn bad(d: Device) -> Result<usize,CacaoError> { let b = d.buffer(16)?; let moved = d; return Ok(b.size()); }"
       "owner is borrowed")
reject("fn bad(d: Device) -> Result<(),CacaoError> { var b = d.buffer(16)?; return b.copy_from(&b,0,8,8); }"
       "conflicting temporary borrow")
reject("fn bad() -> Result<RenderTarget<'static>,CacaoError> { let d = Device::open()?; return d.render_target(16,16); }"
       "borrow outlives its owner")
reject("fn bad() -> Result<GraphicsPipeline<'static>,CacaoError> { let d = Device::open()?; return d.graphics_pipeline(\"bad.slang\"); }"
       "borrow outlives its owner")

reject("fn bad() -> Result<PipelineCache<'static>,CacaoError> { let d = Device::open()?; return d.pipeline_cache(); }"
       "borrow outlives its owner")

set(package "${work}/std.cacao")
file(READ "${package}/bindings.vyx" bindings)
foreach(fragment IN ITEMS "@[dcib_import(\"cacao.dcib\")]" "extern \"dci\"" "pub fn query_limits("
                          "pub fn queue_families(" "pub fn make_pipeline_cache(" "pub fn release_PipelineCache(")
    string(FIND "${bindings}" "${fragment}" pos)
    if(pos EQUAL -1)
        message(FATAL_ERROR "Missing C++ DCI declaration ${fragment}")
    endif()
endforeach()
# A declaration with the right name but a widened status must not compile.
file(WRITE "${OUT}/wrong.vyx" "module bad;
@[dcib_import(\"${package}/cacao.dcib\")]
extern \"dci\" { pub fn query_limits(adapter:rawptr, out:*rawptr) -> i64; }
fn main() -> i32 { var value:rawptr=null; return query_limits(null,ptr_from_ref(&mut value)) as i32; }
")
execute_process(COMMAND "${CMAKE_COMMAND}" -E env VYX_PYTHON=missing-python "${COMPILER}" wrong.vyx --emit=mir
                WORKING_DIRECTORY "${OUT}" RESULT_VARIABLE code ERROR_VARIABLE diagnostic OUTPUT_QUIET)
if(NOT code EQUAL 1 OR NOT diagnostic MATCHES "DCI signature missing or unsupported in contract")
    message(FATAL_ERROR "Expected rejection of incorrect DCI signature\n${diagnostic}")
endif()

get_filename_component(clang_dir "${CLANG}" DIRECTORY)
find_program(nm NAMES llvm-nm llvm-nm-18 HINTS "${clang_dir}")
if(nm)
    if(WIN32)
        set(archive cacao_instances.lib)
    else()
        set(archive libcacao_instances.a)
    endif()
    execute_process(COMMAND "${nm}" --undefined-only "${package}/${archive}"
                    OUTPUT_VARIABLE references COMMAND_ERROR_IS_FATAL ANY)
    if(references MATCHES "[ \t](__imp_)?_?cacao_")
        message(FATAL_ERROR "Cacao instances depend on the C API")
    endif()
    if(NOT references MATCHES "Cacao.*(Instance|Create)|(Create|Instance).*Cacao")
        message(FATAL_ERROR "Cacao instances lack native C++ references")
    endif()
endif()
message(STATUS "Verified Cacao DCI signatures and device lifetimes")
