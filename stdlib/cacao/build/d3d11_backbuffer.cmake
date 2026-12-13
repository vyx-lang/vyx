# Cacao dabd04b59dfc and 18bbb1b initialize imported swapchain textures
# with Sampled even when DXGI created them for render-target access only.
# Start with no flags and let Cacao derive the usage from D3D11 BindFlags.
# Never change the SDK checkout or an unknown source revision.
set(texture "${CACAO_SOURCE}/src/Impls/D3D11/D3D11Texture.cpp")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${texture}")
file(READ "${texture}" content)
string(SHA256 hash "${content}")
if(hash STREQUAL "0e5fbaecd74e075e61e9fdc2aafed23f9e4a3492f1b3c12c9329db93579d73c4")
    string(REPLACE "m_texture(std::move(existingTexture)), m_format(format)"
                   "m_texture(std::move(existingTexture)), m_format(format), m_usage{}" content "${content}")
    set(fixed "${CMAKE_CURRENT_BINARY_DIR}/backbuffer/D3D11Texture.cpp")
    file(CONFIGURE OUTPUT "${fixed}" CONTENT "${content}" @ONLY)
    list(REMOVE_ITEM d3d11 "${texture}")
    list(APPEND d3d11 "${fixed}")
endif()
