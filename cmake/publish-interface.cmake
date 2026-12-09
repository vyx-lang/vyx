# Keep an unchanged interface timestamp for Ninja restat. A changed interface
# becomes visible in one rename after the compiler has finished writing it.
file(SHA256 "${INPUT}" current)
if(EXISTS "${OUTPUT}")
    file(SHA256 "${OUTPUT}" previous)
    if(current STREQUAL previous)
        file(REMOVE "${INPUT}")
        return()
    endif()
endif()
file(RENAME "${INPUT}" "${OUTPUT}")
