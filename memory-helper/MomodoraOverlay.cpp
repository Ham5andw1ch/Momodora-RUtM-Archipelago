#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <windows.h>
#include <d3d9.h>

#include <algorithm>
#include <cstring>
#include <deque>
#include <string>

#include "imgui.h"
#include "imgui_impl_dx9.h"

namespace {

constexpr unsigned short ToastPort = 43808;
constexpr ULONGLONG LifetimeMs = 3500;
constexpr ULONGLONG FadeMs = 750;
constexpr unsigned MaxToasts = 4;

struct Toast
{
    std::string text;
    ULONGLONG started;
};

using PresentFunction = HRESULT (STDMETHODCALLTYPE *)(IDirect3DDevice9 *, const RECT *,
    const RECT *, HWND, const RGNDATA *);
using ResetFunction = HRESULT (STDMETHODCALLTYPE *)(IDirect3DDevice9 *, D3DPRESENT_PARAMETERS *);

IDirect3DDevice9 *gameDevice = nullptr;
PresentFunction originalPresent = nullptr;
ResetFunction originalReset = nullptr;
ImGuiContext *imgui = nullptr;
SOCKET toastSocket = INVALID_SOCKET;
bool socketAttempted = false;
std::deque<Toast> toasts;
INIT_ONCE hookOnce = INIT_ONCE_STATIC_INIT;

void OpenToastSocket()
{
    if (socketAttempted)
        return;
    socketAttempted = true;

    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data) != 0)
        return;
    auto sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (sock != INVALID_SOCKET)
    {
        sockaddr_in address = {};
        address.sin_family = AF_INET;
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        address.sin_port = htons(ToastPort);
        u_long nonblocking = 1;
        if (bind(sock, reinterpret_cast<sockaddr *>(&address), sizeof(address)) == 0 &&
            ioctlsocket(sock, FIONBIO, &nonblocking) == 0)
        {
            toastSocket = sock;
            return;
        }
        closesocket(sock);
    }
    WSACleanup();
}

void ReceiveToasts(ULONGLONG now)
{
    OpenToastSocket();
    if (toastSocket == INVALID_SOCKET)
        return;

    constexpr char prefix[] = "MOMO1 ";
    char buffer[256];
    for (unsigned i = 0; i < 16; ++i)
    {
        int size = recv(toastSocket, buffer, sizeof(buffer), 0);
        if (size <= 0)
            break;
        const int start = sizeof(prefix) - 1;
        if (size <= start || std::memcmp(buffer, prefix, start) != 0)
            continue;
        std::string message(buffer + start, size - start);
        if (message.find_first_of("\r\n\t") != std::string::npos ||
            message.find('\0') != std::string::npos)
            continue;
        if (toasts.size() == MaxToasts)
            toasts.pop_front();
        toasts.push_back({message, now});
    }
}

void DrawToasts(IDirect3DDevice9 *device)
{
    const auto now = GetTickCount64();
    ReceiveToasts(now);
    while (!toasts.empty() && now - toasts.front().started >= LifetimeMs)
        toasts.pop_front();
    if (toasts.empty() || device->TestCooperativeLevel() != D3D_OK)
        return;

    IDirect3DSurface9 *backBuffer = nullptr;
    if (FAILED(device->GetBackBuffer(0, 0, D3DBACKBUFFER_TYPE_MONO, &backBuffer)))
        return;
    D3DSURFACE_DESC desc = {};
    const auto surfaceResult = backBuffer->GetDesc(&desc);
    backBuffer->Release();
    if (FAILED(surfaceResult) || desc.Width < 64 || desc.Height < 64)
        return;

    if (!imgui)
    {
        imgui = ImGui::CreateContext();
        ImGui::GetIO().IniFilename = nullptr;
        ImGui::GetIO().LogFilename = nullptr;
        if (!ImGui_ImplDX9_Init(device))
        {
            ImGui::DestroyContext(imgui);
            imgui = nullptr;
            return;
        }
    }
    ImGui::SetCurrentContext(imgui);
    ImGuiIO &io = ImGui::GetIO();
    io.DisplaySize = ImVec2(static_cast<float>(desc.Width), static_cast<float>(desc.Height));
    io.DeltaTime = 1.0f / 60.0f;
    ImGui_ImplDX9_NewFrame();
    ImGui::NewFrame();

    const float fontSize = ImGui::GetFontSize();
    const float padding = 9.0f;
    const float wrap = std::min(530.0f, io.DisplaySize.x - 48.0f);
    float y = 12.0f;
    auto *draw = ImGui::GetForegroundDrawList();
    for (auto it = toasts.rbegin(); it != toasts.rend(); ++it)
    {
        const auto remaining = LifetimeMs - (now - it->started);
        const float opacity = std::min(1.0f, static_cast<float>(remaining) / FadeMs);
        const ImVec2 size = ImGui::CalcTextSize(it->text.c_str(), nullptr, false, wrap);
        const float width = size.x + padding * 2;
        const float height = size.y + padding * 2;
        const float x = (io.DisplaySize.x - width) * 0.5f;
        draw->AddRectFilled(ImVec2(x, y), ImVec2(x + width, y + height),
            IM_COL32(18, 18, 25, static_cast<int>(225 * opacity)), 4.0f);
        draw->AddText(ImGui::GetFont(), fontSize, ImVec2(x + padding, y + padding),
            IM_COL32(255, 244, 221, static_cast<int>(255 * opacity)), it->text.c_str(), nullptr, wrap);
        y += height + 5.0f;
    }

    ImGui::Render();
    if (SUCCEEDED(device->BeginScene()))
    {
        ImGui_ImplDX9_RenderDrawData(ImGui::GetDrawData());
        device->EndScene();
    }
}

HRESULT STDMETHODCALLTYPE Present(IDirect3DDevice9 *device, const RECT *source,
    const RECT *destination, HWND window, const RGNDATA *dirty)
{
    if (device == gameDevice)
        DrawToasts(device);
    return originalPresent(device, source, destination, window, dirty);
}

HRESULT STDMETHODCALLTYPE Reset(IDirect3DDevice9 *device, D3DPRESENT_PARAMETERS *parameters)
{
    if (device == gameDevice && imgui)
    {
        ImGui::SetCurrentContext(imgui);
        ImGui_ImplDX9_InvalidateDeviceObjects();
    }
    return originalReset(device, parameters);
}

BOOL CALLBACK HookDevice(PINIT_ONCE, PVOID parameter, PVOID *)
{
    auto *device = static_cast<IDirect3DDevice9 *>(parameter);
    auto **vtable = *reinterpret_cast<void ***>(device);
    constexpr unsigned ResetIndex = 16;
    constexpr unsigned PresentIndex = 17;
    DWORD oldProtection;
    if (!VirtualProtect(vtable + ResetIndex, sizeof(void *) * 2, PAGE_READWRITE, &oldProtection))
        return FALSE;

    originalReset = reinterpret_cast<ResetFunction>(vtable[ResetIndex]);
    originalPresent = reinterpret_cast<PresentFunction>(vtable[PresentIndex]);
    gameDevice = device;
    InterlockedExchangePointer(vtable + ResetIndex, reinterpret_cast<void *>(Reset));
    InterlockedExchangePointer(vtable + PresentIndex, reinterpret_cast<void *>(Present));
    DWORD ignored;
    VirtualProtect(vtable + ResetIndex, sizeof(void *) * 2, oldProtection, &ignored);
    return TRUE;
}

void EnableOverlay(IDirect3DDevice9 *device)
{
    if (device)
        InitOnceExecuteOnce(&hookOnce, HookDevice, device, nullptr);
}

FARPROC OriginalExport(const char *name)
{
    HMODULE original = GetModuleHandleW(L"MomodoraD3DXOriginal.dll");
    return original ? GetProcAddress(original, name) : nullptr;
}

} // namespace

// The game passes its actual D3D9 device to these D3DX exports. Forward the
// game call unchanged, then register the renderer once we have the device.
extern "C" HRESULT WINAPI OverlayTextureFromFileW(IDirect3DDevice9 *device,
    const wchar_t *file, IDirect3DTexture9 **texture)
{
    using Function = decltype(&OverlayTextureFromFileW);
    auto function = reinterpret_cast<Function>(OriginalExport("D3DXCreateTextureFromFileW"));
    if (!function)
        return E_FAIL;
    const HRESULT result = function(device, file, texture);
    if (SUCCEEDED(result))
        EnableOverlay(device);
    return result;
}

extern "C" HRESULT WINAPI OverlayTextureFromMemory(IDirect3DDevice9 *device,
    const void *data, UINT size, UINT width, UINT height, UINT levels, DWORD usage,
    D3DFORMAT format, D3DPOOL pool, DWORD filter, DWORD mipFilter, D3DCOLOR colorKey,
    void *info, PALETTEENTRY *palette, IDirect3DTexture9 **texture)
{
    using Function = decltype(&OverlayTextureFromMemory);
    auto function = reinterpret_cast<Function>(OriginalExport("D3DXCreateTextureFromFileInMemoryEx"));
    if (!function)
        return E_FAIL;
    const HRESULT result = function(device, data, size, width, height, levels, usage,
        format, pool, filter, mipFilter, colorKey, info, palette, texture);
    if (SUCCEEDED(result))
        EnableOverlay(device);
    return result;
}
