# Cacao dabd04b59dfc leaves these two Vulkan objects alive after their last
# shared owner drops. Only patch the known headers in source builds. Keep the
# checkout and prebuilt SDKs untouched, and never add a second destructor.
function(cacao_descriptor_drop type member expected)
    set(header "Impls/Vulkan/VK${type}.h")
    set(path "${CACAO_SOURCE}/include/${header}")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
    file(READ "${path}" content)
    string(REPLACE "\r\n" "\n" content "${content}")
    string(SHA256 hash "${content}")
    if(NOT hash STREQUAL expected)
        return()
    endif()
    set(fixed "${CMAKE_CURRENT_BINARY_DIR}/drop-${type}")
    string(REPLACE "    public:" "    public:
        ~VK${type}() override {
            if (${member}) m_device->GetHandle().destroy${type}(${member});
        }" content "${content}")
    file(CONFIGURE OUTPUT "${fixed}/${header}"
         CONTENT "#include \"Impls/Vulkan/VKDevice.h\"\n${content}" @ONLY)
    target_include_directories(Cacao BEFORE PRIVATE "${fixed}")
endfunction()

cacao_descriptor_drop(DescriptorPool m_descriptorPool
    031e2625b3ec9bdc6c4ff78807359358ee6dcec8ce4dc6bce12b388fa3046bd2)
cacao_descriptor_drop(DescriptorSetLayout m_descriptorSetLayout
    c75c1d668c8547e463efbbfb0b77cd1990d87621e226e23b76de55864de50cd2)
