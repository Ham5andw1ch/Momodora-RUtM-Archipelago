cmake_minimum_required(VERSION 3.24)
project(MomodoraRUtMArchipelago LANGUAGES NONE)

option(MOMODORA_BUILD_DLL "Build the Win32 startup DLL and release archives" ON)
set(MOMODORA_NATIVE_OUTPUT "${PROJECT_SOURCE_DIR}/memory-helper/out" CACHE PATH "Native artifact directory")
set(MOMODORA_APWORLD_OUTPUT "${PROJECT_SOURCE_DIR}/python-client/out/momo4.apworld" CACHE FILEPATH "APWorld output")
set(MOMODORA_RELEASE_OUTPUT "${PROJECT_SOURCE_DIR}/out/MomodoraAP.zip" CACHE FILEPATH "Release ZIP output")
set(MOMODORA_IMGUI_ARCHIVE "" CACHE FILEPATH "Optional local copy of the pinned Dear ImGui archive")

set(version_file "${PROJECT_SOURCE_DIR}/VERSION")
# A version change must regenerate the DLL definition, managed resource, and APWorld manifest.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${version_file}")
file(READ "${version_file}" mod_version)
string(STRIP "${mod_version}" mod_version)

if(MOMODORA_BUILD_DLL)
    enable_language(C CXX)
endif()
add_subdirectory(memory-helper)
if(NOT MOMODORA_BUILD_DLL)
    return()
endif()

find_package(Python3 3 REQUIRED COMPONENTS Interpreter)
add_subdirectory(python-client)

enable_testing()
add_test(NAME python-tests
    COMMAND "${Python3_EXECUTABLE}" -m unittest discover -s python-client -p "test_*.py"
    WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
