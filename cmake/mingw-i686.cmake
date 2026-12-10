# The injected DLL has to match the game's 32-bit Windows process on every build host.
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86)

find_program(CMAKE_C_COMPILER NAMES i686-w64-mingw32-gcc gcc REQUIRED)
find_program(CMAKE_CXX_COMPILER NAMES i686-w64-mingw32-g++ g++ REQUIRED)

foreach(compiler IN ITEMS "${CMAKE_C_COMPILER}" "${CMAKE_CXX_COMPILER}")
    execute_process(COMMAND "${compiler}" -dumpmachine
        OUTPUT_VARIABLE target OUTPUT_STRIP_TRAILING_WHITESPACE
        COMMAND_ERROR_IS_FATAL ANY)
    if(NOT target MATCHES "^i686-w64-mingw32")
        message(FATAL_ERROR "${compiler} targets ${target}. Install i686 MinGW-w64.")
    endif()
endforeach()

# Python and the C# compiler run on the host even though their outputs ship to Windows.
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
