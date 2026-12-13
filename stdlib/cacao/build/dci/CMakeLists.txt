cmake_minimum_required(VERSION 3.20)
if(CMAKE_SCRIPT_MODE_FILE)
    # A valid contract can still omit a rejected entry. Compare the full
    # projection, including generated destructors, at both handoffs.
    file(STRINGS "${API}" signatures REGEX "[(].*[)] noexcept;$")
    foreach(signature IN LISTS signatures)
        string(REGEX REPLACE "^.* ([A-Za-z_][A-Za-z0-9_]*)[(].*$" "\\1" name "${signature}")
        list(APPEND expected "${name}")
    endforeach()
    file(READ "${DOCUMENT}" document)
    string(JSON rejected LENGTH "${document}" exports rejected_symbols)
    string(JSON count LENGTH "${document}" exports symbols)
    if(rejected OR NOT count OR NOT expected)
        string(JSON reasons GET "${document}" exports rejected_symbols)
        message(FATAL_ERROR "Empty or rejected Cacao DCI projection: ${reasons}")
    endif()
    math(EXPR last "${count} - 1")
    foreach(index RANGE ${last})
        string(JSON name GET "${document}" exports symbols ${index} name)
        list(APPEND measured "${name}")
    endforeach()
    file(STRINGS "${BINDINGS}" declarations REGEX "pub fn ")
    foreach(declaration IN LISTS declarations)
        string(REGEX REPLACE "^.*pub fn ([A-Za-z_][A-Za-z0-9_]*)[(].*$" "\\1" name "${declaration}")
        list(APPEND converted "${name}")
    endforeach()
    foreach(names IN ITEMS expected measured converted)
        list(SORT ${names})
    endforeach()
    if(NOT expected STREQUAL measured OR NOT expected STREQUAL converted)
        message(FATAL_ERROR "Cacao DCI symbols differ.\nProjection: ${expected}\nContract: ${measured}\nVyx: ${converted}")
    endif()
    message(STATUS "Checked ${count} Cacao C++ DCI symbols")
    return()
endif()
project(CacaoBindings LANGUAGES CXX)

set(CMAKE_MSVC_RUNTIME_LIBRARY MultiThreadedDLL)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(generated "${CMAKE_CURRENT_BINARY_DIR}/projected")
set(api "${generated}/api.hpp")
set(instances "${generated}/instances.cpp")
set(contract "${OUTPUT_DIR}/cacao.dcib")
set(bindings "${OUTPUT_DIR}/bindings.vyx")
set(specs)
foreach(part IN ITEMS device buffer render)
    list(APPEND specs "${CMAKE_CURRENT_LIST_DIR}/../${part}.toml")
endforeach()
set(headers --header Cacao.hpp)
if(vulkan IN_LIST BACKENDS)
    list(APPEND headers --header Impls/Vulkan/VKBuffer.h --header Impls/Vulkan/VKTexture.h)
endif()
if(opengl IN_LIST BACKENDS)
    list(APPEND headers --header Impls/OpenGL/GLSurface.h --header Impls/OpenGL/GLTexture.h --header Impls/OpenGL/GLBuffer.h)
endif()
foreach(backend IN LISTS BACKENDS)
    list(APPEND specs "${CMAKE_CURRENT_LIST_DIR}/../${backend}.toml")
endforeach()
if(d3d11 IN_LIST BACKENDS)
    list(APPEND headers --header Impls/D3D11/D3D11Device.h --header Impls/D3D11/D3D11Texture.h)
endif()
if(d3d12 IN_LIST BACKENDS)
    list(APPEND headers --header Impls/D3D12/D3D12Texture.h)
endif()
if(webgpu IN_LIST BACKENDS)
    list(APPEND headers --header Impls/WebGPU/WGPUDevice.h --header Impls/WebGPU/WGPUTexture.h --header Impls/WebGPU/WGPUBuffer.h)
endif()
get_filename_component(dci_dir "${DCI_TOOL}" DIRECTORY)
file(GLOB dci_sources CONFIGURE_DEPENDS "${dci_dir}/*.py" "${dci_dir}/schema/*.json")

# Instantiate against the same native C++ headers as the producer. The
# Clang adapter measures this archive, including its target name mangling.
add_custom_command(OUTPUT "${api}" "${instances}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" project-cpp ${headers} --namespace Cacao
        --prefix vyx_cacao --output-dir "${generated}" ${specs}
    DEPENDS ${dci_sources} ${specs}
    COMMENT "Projecting Cacao C++ operations" VERBATIM)
add_library(cacao_instances STATIC "${instances}")
set_target_properties(cacao_instances PROPERTIES ARCHIVE_OUTPUT_DIRECTORY "${OUTPUT_DIR}")
target_compile_features(cacao_instances PRIVATE cxx_std_20)
target_include_directories(cacao_instances PRIVATE "${CACAO_HEADERS}" "${SLANG_HEADERS}")
if(vulkan IN_LIST BACKENDS)
    # Linux links the loader in Vyx.toml. The static projection only needs headers.
    find_path(vulkan_headers vulkan/vulkan.hpp HINTS "$ENV{VULKAN_SDK}/Include" REQUIRED)
    target_include_directories(cacao_instances PRIVATE "${vulkan_headers}")
    if(WIN32)
        find_library(vulkan_lib vulkan-1 HINTS "$ENV{VULKAN_SDK}/Lib" REQUIRED)
        target_compile_options(cacao_instances PRIVATE "SHELL:-Xclang \"--dependent-lib=${vulkan_lib}\"")
    endif()
endif()
if(WIN32)
    target_include_directories(cacao_instances PRIVATE "${CACAO_HEADERS}/../third_party/D3D12MA" "$ENV{VYX_D3D12MA_INCLUDE}")
endif()
if(opengl IN_LIST BACKENDS)
    target_include_directories(cacao_instances PRIVATE "${CACAO_HEADERS}/../third_party/glad/include" "$ENV{VYX_GLAD_INCLUDE}")
    target_compile_options(cacao_instances PRIVATE "SHELL:-Xclang --dependent-lib=opengl32.lib")
endif()
if(webgpu IN_LIST BACKENDS)
    # Cacao includes <webgpu/webgpu.h>, Dawn ships <dawn/webgpu.h>.
    file(MAKE_DIRECTORY "${generated}/webgpu")
    configure_file("${DAWN_SDK}/include/dawn/webgpu.h" "${generated}/webgpu/webgpu.h" COPYONLY)
    target_include_directories(cacao_instances PRIVATE "${generated}" "${DAWN_SDK}/include")
    target_compile_options(cacao_instances PRIVATE "SHELL:-Xclang \"--dependent-lib=${DAWN_SDK}/lib/dawn.lib\"")
endif()
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    # Instance.h refers to XCB types before including the platform headers.
    target_compile_definitions(cacao_instances PRIVATE USE_XCB)
    target_compile_options(cacao_instances PRIVATE -include xcb/xcb.h)
endif()

add_custom_command(OUTPUT "${contract}" "${bindings}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" adapter --language cpp "${api}"
        --toolchain clang --compiler "${CMAKE_CXX_COMPILER}" --extractor "${CMAKE_CXX_COMPILER}"
        --target "${TRIPLE}" --std c++20
        --artifact "$<TARGET_FILE:cacao_instances>" -o "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" validate --strict "${contract}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" convert "${contract}" --module std.cacao.native
        --deny-rejected --force -o "${bindings}"
    COMMAND "${PYTHON}" "${DCI_TOOL}" decode "${contract}" "${generated}/measured.json"
    COMMAND "${CMAKE_COMMAND}" "-DAPI=${api}" "-DDOCUMENT=${generated}/measured.json"
        "-DBINDINGS=${bindings}" -P "${CMAKE_CURRENT_LIST_FILE}"
    BYPRODUCTS "${generated}/measured.json"
    DEPENDS cacao_instances "${api}" ${dci_sources} "${CMAKE_CURRENT_LIST_FILE}"
    COMMENT "Measuring Cacao C++ ABI and generating Vyx DCI declarations" VERBATIM)
add_custom_target(bindings DEPENDS "${contract}" "${bindings}")
