// Render Archipelago notifications on the game's Direct3D 9 device and install the
// pickup icon in the supported texture atlas. Calls to the original D3DX library
// continue through its exports.

#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <windows.h>
#include <d3d9.h>

#include <algorithm>
#include <charconv>
#include <cfloat>
#include <cstring>
#include <deque>
#include <string>
#include <utility>
#include <vector>

#include "imgui.h"
#include "imgui_impl_dx9.h"

extern "C" void StartOverlayListener();

namespace {

FARPROC OriginalExport(const char *name);

#include "ArchipelagoIcon.h"

// Replace a reserved atlas cell and signal readiness to the Memory Bridge.
void InstallPickupIcon(const void *data, UINT size, IDirect3DTexture9 *texture)
{
    constexpr UINT AtlasPngSize = 59526;
    if (!data || !texture || size < AtlasPngSize)
        return;

    const auto *bytes = static_cast<const unsigned char *>(data);
    if (std::memcmp(bytes + 16, "\x00\x00\x02\x00\x00\x00\x02\x00", 8) != 0)
        return;

    // Fingerprint the original Steam 1.07 PNG before touching a texture.
    DWORD hash = 2166136261u;
    for (UINT i = 0; i < AtlasPngSize; ++i)
        hash = (hash ^ bytes[i]) * 16777619u;
    if (hash != 0xa8aecaa5u)
        return;

    IDirect3DSurface9 *surface = nullptr;
    if (FAILED(texture->GetSurfaceLevel(0, &surface)))
        return;
    using LoadSurface = HRESULT (WINAPI *)(IDirect3DSurface9 *, const PALETTEENTRY *,
        const RECT *, const void *, D3DFORMAT, UINT, const PALETTEENTRY *, const RECT *, DWORD, D3DCOLOR);
    auto load = reinterpret_cast<LoadSurface>(OriginalExport("D3DXLoadSurfaceFromMemory"));
    const RECT source = {0, 0, 22, 13};
    // Frame 33 is reserved for the AP reward icon. Signal readiness only
    // after the atlas upload succeeds so the bridge can leave the vanilla
    // frame in place when the texture or forwarded export differs.
    const RECT target = {102, 66, 124, 79};
    const HRESULT result = load ? load(surface, nullptr, &target, ArchipelagoIconPixels,
        D3DFMT_A8R8G8B8, sizeof(ArchipelagoIconPixels[0]), nullptr, &source, 1, 0) : E_FAIL;
    surface->Release();
    if (FAILED(result))
        return;

    static HANDLE ready = nullptr;
    if (!ready)
    {
        wchar_t name[64];
        wsprintfW(name, L"Local\\MomodoraPickupIcon-%lu", GetCurrentProcessId());
        ready = CreateEventW(nullptr, TRUE, TRUE, name);
    }
}

constexpr unsigned short ToastPort = 43808;
constexpr ULONGLONG LifetimeMs = 3500;
constexpr ULONGLONG FadeMs = 750;
constexpr unsigned MaxToasts = 4;

constexpr ImU32 DefaultTextColor = IM_COL32(255, 244, 221, 0);

struct ColorSpan
{
    size_t start;
    ImU32 color;
};

struct Toast
{
    std::string text;
    std::vector<ColorSpan> colors;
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
bool startupToastPending = true;
INIT_ONCE socketOnce = INIT_ONCE_STATIC_INIT;
std::deque<Toast> toasts;
INIT_ONCE hookOnce = INIT_ONCE_STATIC_INIT;

// Open a nonblocking loopback socket so the rendering thread never waits for a toast.
BOOL CALLBACK BindToastSocket(PINIT_ONCE, PVOID, PVOID *)
{
    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data) != 0)
        return TRUE;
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
            return TRUE;
        }
        closesocket(sock);
    }
    WSACleanup();
    return TRUE;
}

// Translate the text and optional RGB spans from one bounded datagram.
bool ParseToast(const char *packet, const char *end, Toast &toast)
{
    constexpr int prefixSize = 6;
    if (end - packet <= prefixSize)
        return false;
    const bool colored = std::memcmp(packet, "MOMO2 ", prefixSize) == 0;
    if (!colored && std::memcmp(packet, "MOMO1 ", prefixSize) != 0)
        return false;

    toast.colors.push_back({0, DefaultTextColor});
    for (const char *cursor = packet + prefixSize; cursor < end;)
    {
        const unsigned char ch = *cursor++;
        if (colored && ch == 0x1f)
        {
            if (end - cursor < 6)
                return false;
            unsigned rgb = 0;
            const auto result = std::from_chars(cursor, cursor + 6, rgb, 16);
            if (result.ptr != cursor + 6 || result.ec != std::errc())
                return false;
            toast.colors.push_back({toast.text.size(),
                IM_COL32((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255, 0)});
            cursor += 6;
        }
        else if (ch >= 32 && ch <= 126)
            toast.text.push_back(static_cast<char>(ch));
        else
            return false;
    }
    return !toast.text.empty();
}

// Limit socket processing per frame so bursts cannot stall rendering.
void ReceiveToasts(ULONGLONG now)
{
    StartOverlayListener();
    if (toastSocket == INVALID_SOCKET)
        return;

    char buffer[256];
    for (unsigned i = 0; i < 16; ++i)
    {
        int size = recv(toastSocket, buffer, sizeof(buffer), 0);
        if (size <= 0)
            break;
        Toast toast{{}, {}, now};
        if (!ParseToast(buffer, buffer + size, toast))
            continue;
        if (toasts.size() == MaxToasts)
            toasts.pop_front();
        toasts.push_back(std::move(toast));
    }
}

void DrawToastText(ImDrawList *draw, const Toast &toast, ImVec2 position,
    float fontSize, float wrap, float opacity)
{
    ImFont *font = ImGui::GetFont();
    const ImU32 alpha = IM_COL32(0, 0, 0, static_cast<int>(255 * opacity));
    const char *begin = toast.text.data();
    const char *end = begin + toast.text.size();
    size_t span = 0;
    for (const char *line = begin; line < end; position.y += fontSize)
    {
        const char *lineEnd = font->CalcWordWrapPositionA(fontSize / font->FontSize, line, end, wrap);
        lineEnd = std::max(lineEnd, line + 1);
        float x = position.x;
        while (line < lineEnd)
        {
            while (span + 1 < toast.colors.size() && begin + toast.colors[span + 1].start <= line)
                ++span;
            const char *runEnd = span + 1 < toast.colors.size()
                ? std::min(lineEnd, begin + toast.colors[span + 1].start) : lineEnd;
            draw->AddText(font, fontSize, ImVec2(x, position.y), toast.colors[span].color | alpha, line, runEnd);
            x += font->CalcTextSizeA(fontSize, FLT_MAX, 0.0f, line, runEnd).x;
            line = runEnd;
        }
        while (line < end && *line == ' ')
            ++line;
    }
}

void DrawToasts(IDirect3DDevice9 *device)
{
    const auto now = GetTickCount64();
    ReceiveToasts(now);
    while (!toasts.empty() && now - toasts.front().started >= LifetimeMs)
        toasts.pop_front();
    if ((!startupToastPending && toasts.empty()) || device->TestCooperativeLevel() != D3D_OK)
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
    if (FAILED(device->BeginScene()))
        return;

    if (startupToastPending)
    {
        if (toasts.size() == MaxToasts)
            toasts.pop_front();
        toasts.push_back({"Momodora RUtM Archipelago v" MOMODORA_MOD_VERSION " is running",
            {{0, DefaultTextColor}}, now});
        startupToastPending = false;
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
        DrawToastText(draw, *it, ImVec2(x + padding, y + padding), fontSize, wrap, opacity);
        y += height + 5.0f;
    }

    ImGui::Render();
    ImGui_ImplDX9_RenderDrawData(ImGui::GetDrawData());
    device->EndScene();
}

// Draw the notification layer immediately before the original frame presentation.
HRESULT STDMETHODCALLTYPE Present(IDirect3DDevice9 *device, const RECT *source,
    const RECT *destination, HWND window, const RGNDATA *dirty)
{
    if (device == gameDevice)
        DrawToasts(device);
    return originalPresent(device, source, destination, window, dirty);
}

// Rebuild ImGui texture resources around a Direct3D device reset.
HRESULT STDMETHODCALLTYPE Reset(IDirect3DDevice9 *device, D3DPRESENT_PARAMETERS *parameters)
{
    if (device == gameDevice && imgui)
    {
        ImGui::SetCurrentContext(imgui);
        ImGui_ImplDX9_InvalidateDeviceObjects();
    }
    return originalReset(device, parameters);
}

// Install the Present and Reset callbacks once for the game's device.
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

// Initialize the notification socket once for this process.
extern "C" void StartOverlayListener()
{
    InitOnceExecuteOnce(&socketOnce, BindToastSocket, nullptr, nullptr);
}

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
    {
        if (texture)
            InstallPickupIcon(data, size, *texture);
        EnableOverlay(device);
    }
    return result;
}
