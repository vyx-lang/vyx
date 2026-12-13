cmake_minimum_required(VERSION 3.20)
project(CacaoBindings LANGUAGES CXX)

set(contract "${OUTPUT_DIR}/cacao.dcib")
set(member_code "${OUTPUT_DIR}/dci-cacao.bc")
set(bindings "${OUTPUT_DIR}/bindings.vyx")
set(headers "${CACAO_HEADERS}/Cacao.hpp")
set(args -I "${CACAO_HEADERS}" -I "${SLANG_HEADERS}")
set(specs)
foreach(part IN ITEMS device buffer render ${BACKENDS})
    set(spec "${CMAKE_CURRENT_LIST_DIR}/../${part}.toml")
    list(APPEND args --member-api "${spec}")
    list(APPEND specs "${spec}")
endforeach()
if(d3d11 IN_LIST BACKENDS)
    list(APPEND headers "${CACAO_HEADERS}/Impls/D3D11/D3D11Device.h" "${CACAO_HEADERS}/Impls/D3D11/D3D11Texture.h")
endif()
if(d3d12 IN_LIST BACKENDS)
    find_path(d3d12ma D3D12MemAlloc.h HINTS "$ENV{VYX_D3D12MA_INCLUDE}" "${CACAO_HEADERS}/../third_party/D3D12MA" REQUIRED)
    list(APPEND args -I "${d3d12ma}")
    list(APPEND headers "${CACAO_HEADERS}/Impls/D3D12/D3D12Texture.h")
endif()
if(opengl IN_LIST BACKENDS)
    find_path(glad glad/glad.h HINTS "$ENV{VYX_GLAD_INCLUDE}" "${CACAO_HEADERS}/../third_party/glad/include" REQUIRED)
    list(APPEND args -I "${glad}" --compiler-arg=-Xclang --compiler-arg=--dependent-lib=opengl32.lib)
    list(APPEND headers "${CACAO_HEADERS}/Impls/OpenGL/GLSurface.h" "${CACAO_HEADERS}/Impls/OpenGL/GLTexture.h" "${CACAO_HEADERS}/Impls/OpenGL/GLBuffer.h")
endif()
if(webgpu IN_LIST BACKENDS)
    configure_file("${DAWN_SDK}/include/dawn/webgpu.h" "${CMAKE_CURRENT_BINARY_DIR}/include/webgpu/webgpu.h" COPYONLY)
    list(APPEND args -I "${CMAKE_CURRENT_BINARY_DIR}/include" -I "${DAWN_SDK}/include"
         --compiler-arg=-Xclang "--compiler-arg=--dependent-lib=${DAWN_SDK}/lib/dawn.lib")
    list(APPEND headers "${CACAO_HEADERS}/Impls/WebGPU/WGPUDevice.h" "${CACAO_HEADERS}/Impls/WebGPU/WGPUTexture.h" "${CACAO_HEADERS}/Impls/WebGPU/WGPUBuffer.h")
endif()
if(vulkan IN_LIST BACKENDS)
    find_path(vulkan_headers vulkan/vulkan.hpp HINTS "$ENV{VULKAN_SDK}/Include" REQUIRED)
    list(APPEND args -I "${vulkan_headers}")
    list(APPEND headers "${CACAO_HEADERS}/Impls/Vulkan/VKBuffer.h" "${CACAO_HEADERS}/Impls/Vulkan/VKTexture.h")
    if(WIN32)
        find_library(vulkan_lib vulkan-1 HINTS "$ENV{VULKAN_SDK}/Lib" REQUIRED)
        list(APPEND args --compiler-arg=-Xclang "--compiler-arg=--dependent-lib=${vulkan_lib}")
    endif()
endif()
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    list(APPEND args --compiler-arg=-DUSE_XCB --compiler-arg=-include --compiler-arg=xcb/xcb.h)
endif()

get_filename_component(dci_dir "${DCI_TOOL}" DIRECTORY)
file(GLOB dci_sources CONFIGURE_DEPENDS "${dci_dir}/*.py" "${dci_dir}/schema/*.json")
file(GLOB_RECURSE public_headers CONFIGURE_DEPENDS "${CACAO_HEADERS}/*.h" "${CACAO_HEADERS}/*.hpp")
add_custom_command(OUTPUT "${contract}" "${bindings}" "${member_code}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" adapter --language cpp ${headers}
        --toolchain clang --compiler "${CMAKE_CXX_COMPILER}" --target "${TRIPLE}" --std c++20
        ${args} -o "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" validate --strict "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" convert "${contract}" --module std.cacao.native
        --deny-rejected --force -o "${bindings}"
    DEPENDS ${headers} ${public_headers} ${specs} ${dci_sources} "${CMAKE_CURRENT_LIST_FILE}"
    COMMENT "Measuring Cacao native classes and member calls" VERBATIM)
add_custom_target(bindings DEPENDS "${contract}" "${bindings}" "${member_code}")
