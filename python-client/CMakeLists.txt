# Keep the world archive independent of the startup DLL. It contains the managed
# bridge, while the release ZIP is the first output that also needs the DLL.
if(MOMODORA_APWORLD_OUTPUT STREQUAL MOMODORA_RELEASE_OUTPUT)
    message(FATAL_ERROR "The APWorld and release ZIP must have different paths.")
endif()

set(packager "${CMAKE_CURRENT_SOURCE_DIR}/build_apworld.py")
set(bridge "${MOMODORA_NATIVE_OUTPUT}/MomodoraBridge/Momodora.MemoryHost.exe")
set(install_guide "${PROJECT_SOURCE_DIR}/docs/INSTALL.md")
set(license "${PROJECT_SOURCE_DIR}/LICENSE")

# Packaging enumerates world contents itself. Recheck these inputs on build so
# adding a world file or changing a client asset invalidates the archive.
file(GLOB_RECURSE world_files CONFIGURE_DEPENDS LIST_DIRECTORIES false
    "${PROJECT_SOURCE_DIR}/apworld/momo4/*")
list(FILTER world_files EXCLUDE REGEX "(^|/)__pycache__/")
file(GLOB client_files CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/*.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/tracker_web/*.js"
    "${CMAKE_CURRENT_SOURCE_DIR}/tracker_web/*.json"
    "${CMAKE_CURRENT_SOURCE_DIR}/tracker_web/*.css"
    "${CMAKE_CURRENT_SOURCE_DIR}/tracker_web/*.html")
list(FILTER client_files EXCLUDE REGEX "/(test_[^/]*|client)\\.py$")

# An added or removed path can change archive contents even when every
# remaining input predates the existing archive.
set(apworld_inputs "${CMAKE_CURRENT_BINARY_DIR}/apworld-inputs.txt")
file(GENERATE OUTPUT "${apworld_inputs}" CONTENT "${world_files}\n${client_files}\n")

add_custom_command(OUTPUT "${MOMODORA_APWORLD_OUTPUT}"
    COMMAND "${Python3_EXECUTABLE}" "${packager}" apworld
        --output "${MOMODORA_APWORLD_OUTPUT}" --host "${bridge}"
    DEPENDS memory-bridge "${bridge}" ${world_files} ${client_files}
        "${apworld_inputs}" "${version_file}" "${install_guide}" "${license}"
    COMMENT "Packaging momo4.apworld"
    VERBATIM)
add_custom_target(apworld DEPENDS "${MOMODORA_APWORLD_OUTPUT}")

add_custom_command(OUTPUT "${MOMODORA_RELEASE_OUTPUT}"
    COMMAND "${Python3_EXECUTABLE}" "${packager}" release
        --output "${MOMODORA_RELEASE_OUTPUT}" --apworld "${MOMODORA_APWORLD_OUTPUT}"
        --host "${bridge}" --loader "$<TARGET_FILE:startup-dll>"
    DEPENDS "${MOMODORA_APWORLD_OUTPUT}" startup-dll "${packager}" "${install_guide}" "${license}"
    COMMENT "Packaging the player release ZIP"
    VERBATIM)
add_custom_target(release ALL DEPENDS "${MOMODORA_RELEASE_OUTPUT}")
