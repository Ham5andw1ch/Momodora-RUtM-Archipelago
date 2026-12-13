# The bridge is a managed executable with a .NET 4.6 API baseline on Mono.
# Use a custom edge so Ninja tracks its sources and embedded version like the DLL.
set(bridge_output "${MOMODORA_NATIVE_OUTPUT}/MomodoraBridge/Momodora.MemoryHost.exe")
find_program(MOMODORA_MCS mcs)
if(MOMODORA_MCS)
    set(bridge_compiler "${MOMODORA_MCS}")
    set(bridge_flags -sdk:4.6 -target:exe -warnaserror
        "-resource:${version_file},Momodora.Version" "-out:${bridge_output}")
else()
    find_program(MOMODORA_CSC csc REQUIRED)
    set(bridge_compiler "${MOMODORA_CSC}")
    set(bridge_flags /nologo /target:exe /warnaserror
        "/resource:${version_file},Momodora.Version" "/out:${bridge_output}")
endif()

set(bridge_sources
    MemoryHost.cs
    GameMemory.cs
    GameMemory.Shops.cs
    GameMemory.PickupLabels.cs
    GameMemory.LabelBuffers.cs
    Sources107.cs
)
list(TRANSFORM bridge_sources PREPEND "${CMAKE_CURRENT_SOURCE_DIR}/")
add_custom_command(OUTPUT "${bridge_output}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${MOMODORA_NATIVE_OUTPUT}/MomodoraBridge"
    COMMAND "${bridge_compiler}" ${bridge_flags} ${bridge_sources}
    DEPENDS ${bridge_sources} "${version_file}"
    COMMENT "Compiling Momodora.MemoryHost.exe"
    VERBATIM)
add_custom_target(memory-bridge ALL DEPENDS "${bridge_output}")

if(NOT MOMODORA_BUILD_DLL)
    return()
endif()

if(NOT MINGW OR NOT CMAKE_SIZEOF_VOID_P EQUAL 4)
    message(FATAL_ERROR "The startup DLL requires 32-bit MinGW-w64. Configure with cmake --preset release.")
endif()

include(FetchContent)
set(imgui_url "https://codeload.github.com/ocornut/imgui/tar.gz/refs/tags/v1.91.9b")
if(MOMODORA_IMGUI_ARCHIVE)
    set(imgui_url "${MOMODORA_IMGUI_ARCHIVE}")
endif()
FetchContent_Declare(imgui
    URL "${imgui_url}"
    URL_HASH SHA256=8e1bbc76c71d74fef2fb85db7e7ca8eba13d6a86623c54992b60162db554ffdb)
FetchContent_MakeAvailable(imgui)

# Keep the dependency's objects separate so editing the overlay only rebuilds our code.
add_library(imgui-dx9 STATIC
    "${imgui_SOURCE_DIR}/imgui.cpp"
    "${imgui_SOURCE_DIR}/imgui_draw.cpp"
    "${imgui_SOURCE_DIR}/imgui_tables.cpp"
    "${imgui_SOURCE_DIR}/imgui_widgets.cpp"
    "${imgui_SOURCE_DIR}/backends/imgui_impl_dx9.cpp")
target_include_directories(imgui-dx9 PUBLIC "${imgui_SOURCE_DIR}" "${imgui_SOURCE_DIR}/backends")
target_compile_options(imgui-dx9 PRIVATE -Os)
# Match the original MinGW build's language mode. A newer compiler default
# can emit calls absent from the toolchain's static C++ runtime.
set_target_properties(imgui-dx9 PROPERTIES
    CXX_STANDARD 17 CXX_STANDARD_REQUIRED YES CXX_EXTENSIONS NO)

add_library(startup-dll SHARED MomodoraLoader.c MomodoraOverlay.cpp MomodoraRecovery.c)
set_target_properties(startup-dll PROPERTIES
    PREFIX ""
    OUTPUT_NAME d3dx9_43
    CXX_STANDARD 17 CXX_STANDARD_REQUIRED YES CXX_EXTENSIONS NO
    RUNTIME_OUTPUT_DIRECTORY "${MOMODORA_NATIVE_OUTPUT}")
target_compile_definitions(startup-dll PRIVATE
    "$<$<COMPILE_LANGUAGE:CXX>:_WIN32_WINNT=0x0600>"
    "MOMODORA_MOD_VERSION=\"${mod_version}\"")
target_compile_options(startup-dll PRIVATE -Os -Wall -Wextra -Werror
    "$<$<COMPILE_LANGUAGE:CXX>:-Wno-cast-function-type>")

# The definition file pins the game's D3DX export names and their forwarders.
set(exports "${CMAKE_CURRENT_SOURCE_DIR}/MomodoraLoader.def")
set_property(TARGET startup-dll APPEND PROPERTY LINK_DEPENDS "${exports}")
target_link_options(startup-dll PRIVATE -static -static-libgcc -static-libstdc++ "${exports}")
target_link_libraries(startup-dll PRIVATE imgui-dx9 d3d9 ws2_32 imm32)
