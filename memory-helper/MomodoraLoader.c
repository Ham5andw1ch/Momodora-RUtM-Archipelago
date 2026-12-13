// Entry point for the Windows DLL loaded beside Momodora. It starts the Memory Bridge
// for the supported game and initializes the native notification listener.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <stdio.h>

void StartOverlayListener(void);
void InstallRecoveryItem(BYTE *module);

// Resolve the bundled host relative to the DLL and bind its lifetime to the game process.
static DWORD WINAPI start_bridge(LPVOID module)
{
    wchar_t game[MAX_PATH];
    DWORD game_length = GetModuleFileNameW(NULL, game, ARRAYSIZE(game));
    if (game_length == 0 || game_length >= ARRAYSIZE(game))
        return 1;
    const wchar_t *game_name = wcsrchr(game, L'\\');
    if (game_name == NULL || _wcsicmp(game_name + 1, L"MomodoraRUtM.exe") != 0)
        return 1;

    const BYTE *game_module = (const BYTE *)GetModuleHandleW(NULL);
    if (game_module == NULL)
        return 1;
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)game_module;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE)
        return 1;
    // Compare the mapped PE image size used by GameMonitor and GameMemory.
    // The executable file length is a different value.
    const IMAGE_NT_HEADERS32 *pe = (const IMAGE_NT_HEADERS32 *)(game_module + dos->e_lfanew);
    if (pe->Signature != IMAGE_NT_SIGNATURE ||
        pe->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR32_MAGIC ||
        pe->OptionalHeader.SizeOfImage != 40222720)
        return 1;

    wchar_t directory[MAX_PATH];
    DWORD length = GetModuleFileNameW((HMODULE)module, directory, ARRAYSIZE(directory));
    if (length == 0 || length >= ARRAYSIZE(directory))
        return 1;

    wchar_t *filename = wcsrchr(directory, L'\\');
    if (filename == NULL)
        return 1;
    *filename = L'\0';

    wchar_t bridge[MAX_PATH];
    int bridge_length = _snwprintf(bridge, ARRAYSIZE(bridge),
        L"%ls\\MomodoraBridge\\Momodora.MemoryHost.exe", directory);
    if (bridge_length < 0 || bridge_length >= (int)ARRAYSIZE(bridge))
        return 1;

    wchar_t command[MAX_PATH + 64];
    int command_length = _snwprintf(command, ARRAYSIZE(command),
        L"\"%ls\" --write --parent %lu", bridge, (unsigned long)GetCurrentProcessId());
    if (command_length < 0 || command_length >= (int)ARRAYSIZE(command))
        return 1;

    InstallRecoveryItem((BYTE *)game_module);
    StartOverlayListener();

    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(bridge, command, NULL, NULL, FALSE, CREATE_NO_WINDOW,
            NULL, directory, &startup, &process))
    {
        OutputDebugStringW(L"Momodora loader: could not start Momodora.MemoryHost.exe.\n");
        return GetLastError();
    }

    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}

// Defer startup to a worker so process creation happens outside the loader lock.
BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH)
    {
        DisableThreadLibraryCalls(instance);
        // Let the loader finish before calling CreateProcess.
        HANDLE worker = CreateThread(NULL, 0, start_bridge, instance, 0, NULL);
        if (worker != NULL)
            CloseHandle(worker);
    }
    return TRUE;
}
