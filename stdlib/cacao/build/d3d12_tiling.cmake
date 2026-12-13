# The extended SDK requests one subresource tiling but supplies no storage
# for that output. Only correct the known source in the build directory.
set(advanced "${CACAO_SOURCE}/src/Impls/D3D12/D3D12AdvancedResources.cpp")
if(EXISTS "${advanced}")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${advanced}")
    file(READ "${advanced}" content)
    string(SHA256 hash "${content}")
    if(hash STREQUAL "70c00ffaad0a71fb43bf0f05bf11149d40035899e17077ed782dffced30c61c1")
        string(REPLACE "UINT subresourceCount = 1;"
                       "UINT subresourceCount = 1; D3D12_SUBRESOURCE_TILING tiling{};" content "${content}")
        string(REPLACE "&subresourceCount, 0, nullptr" "&subresourceCount, 0, &tiling" content "${content}")
        # A VRS texture is copied on upload, then read by the rasterizer.
        # The first upload starts in COMMON. Subsequent uploads start in
        # SHADING_RATE_SOURCE, even if a different command list performs them.
        string(REPLACE "if (options.VariableShadingRateTier == D3D12_VARIABLE_SHADING_RATE_TIER_NOT_SUPPORTED)"
                       "if (options.VariableShadingRateTier < D3D12_VARIABLE_SHADING_RATE_TIER_2)" content "${content}")
        string(REPLACE "bool m_uploadPending = false;" "bool m_uploadPending = false; bool m_bound = false;" content "${content}")
        string(REPLACE "                commandList->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);"
            [=[                D3D12_RESOURCE_BARRIER barrier{};
                barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                barrier.Transition.pResource = destination.pResource;
                barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                barrier.Transition.StateBefore = m_bound ? D3D12_RESOURCE_STATE_SHADING_RATE_SOURCE : D3D12_RESOURCE_STATE_COMMON;
                barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_DEST;
                commandList->ResourceBarrier(1, &barrier);
                commandList->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
                barrier.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
                barrier.Transition.StateAfter = D3D12_RESOURCE_STATE_SHADING_RATE_SOURCE;
                commandList->ResourceBarrier(1, &barrier);
                m_bound = true;]=] content "${content}")
        set(fixed "${CMAKE_CURRENT_BINARY_DIR}/tiled/D3D12AdvancedResources.cpp")
        file(CONFIGURE OUTPUT "${fixed}" CONTENT "${content}" @ONLY)
        list(REMOVE_ITEM d3d12_sources "${advanced}")
        list(APPEND d3d12_sources "${fixed}")
    endif()
endif()

# This revision creates shading-rate images with R8_UINT but omits that
# format in ToDXGIFormat. Force the corrected guarded header into the same
# precompiled header as Core.h, without modifying any installed header.
set(common "${CACAO_SOURCE}/include/Impls/D3D12/D3D12Common.h")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${common}")
file(READ "${common}" content)
string(SHA256 hash "${content}")
if(hash STREQUAL "75deed037a13e7fbfc288a5017e9661dab5596e8bbc05b729ce03bb0e3b20f9d")
    string(REPLACE "case Format::R8_UNORM:"
                   "case Format::R8_UINT: return DXGI_FORMAT_R8_UINT;\n        case Format::R8_UNORM:" content "${content}")
    string(REPLACE "case DXGI_FORMAT_R8_UNORM:"
                   "case DXGI_FORMAT_R8_UINT:\n        case DXGI_FORMAT_R8_UNORM:" content "${content}")
    set(fixed "${CMAKE_CURRENT_BINARY_DIR}/tiled/D3D12Common.h")
    file(CONFIGURE OUTPUT "${fixed}" CONTENT "${content}" @ONLY)
    target_precompile_headers(Cacao PRIVATE "${fixed}")
endif()
