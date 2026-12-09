set(archive "${dest}/../${sha}.tar")
execute_process(COMMAND "${git}" archive --format=tar "--output=${archive}" "${sha}"
    WORKING_DIRECTORY "${repo}" COMMAND_ERROR_IS_FATAL ANY)
file(ARCHIVE_EXTRACT INPUT "${archive}" DESTINATION "${dest}")
file(REMOVE "${archive}")
