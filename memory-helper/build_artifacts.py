"""Build the managed bridge and native Windows startup proxy."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
from urllib.request import urlretrieve


VERSION = "1.91.9b"
IMGUI_SHA256 = "8e1bbc76c71d74fef2fb85db7e7ca8eba13d6a86623c54992b60162db554ffdb"
IMGUI_URL = f"https://codeload.github.com/ocornut/imgui/tar.gz/refs/tags/v{VERSION}"


def run(command, cwd):
    """Run a build command from its expected source directory and stop on failure."""
    subprocess.run([str(part) for part in command], cwd=cwd, check=True)


def find_compiler(*names):
    """Select the first installed candidate for the required tool."""
    for name in names:
        compiler = shutil.which(name)
        if compiler:
            return compiler
    raise SystemExit(f"Required compiler not found: {' or '.join(names)}")


def ensure_imgui(build_dir):
    """Reuse the versioned source cache or verify the pinned archive before extracting it."""
    imgui = build_dir / f"imgui-{VERSION}"
    if (imgui / "imgui.cpp").is_file():
        return imgui

    archive = build_dir / f"imgui-{VERSION}.tar.gz"
    build_dir.mkdir(parents=True, exist_ok=True)
    urlretrieve(IMGUI_URL, archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != IMGUI_SHA256:
        archive.unlink(missing_ok=True)
        raise SystemExit(f"Dear ImGui checksum mismatch: {digest}")
    with tarfile.open(archive, "r:gz") as source:
        source.extractall(build_dir)
    if not (imgui / "imgui.cpp").is_file():
        raise SystemExit(f"Dear ImGui archive did not contain {imgui.name}")
    return imgui


def build_host(memory_dir, host_output):
    """Compile the managed host with Mono or csc and embed the release version."""
    output_arg = host_output.relative_to(memory_dir).as_posix()
    # Both compilers build the same host, including the GameMemory partial classes.
    sources = [
        "MemoryHost.cs", "GameMemory.cs", "GameMemory.Shops.cs",
        "GameMemory.PickupLabels.cs", "GameMemory.LabelBuffers.cs", "Sources107.cs",
    ]
    mcs = shutil.which("mcs")
    if mcs:
        command = [mcs, "-sdk:4.6", "-target:exe", "-warnaserror",
                   "-resource:../VERSION,Momodora.Version", f"-out:{output_arg}",
                   *sources]
    else:
        csc = shutil.which("csc")
        if not csc:
            raise SystemExit("Required C# compiler not found: install Mono mcs or .NET csc")
        command = [csc, "/nologo", "/target:exe", "/warnaserror",
                   "/resource:../VERSION,Momodora.Version", f"/out:{output_arg}",
                   *sources]
    run(command, memory_dir)


def build_loader(memory_dir, output_dir):
    """Compile the Win32 DLL for the game's 32-bit Direct3D process."""
    gcc = find_compiler("i686-w64-mingw32-gcc", "i686-w64-mingw32-gcc.exe", "gcc", "gcc.exe")
    gxx = find_compiler("i686-w64-mingw32-g++", "i686-w64-mingw32-g++.exe", "g++", "g++.exe")
    for compiler in (gcc, gxx):
        target = subprocess.run([compiler, "-dumpmachine"], cwd=memory_dir,
                                check=True, capture_output=True, text=True).stdout.strip()
        if not target.startswith("i686-w64-mingw32"):
            raise SystemExit(f"{compiler} targets {target}; a 32-bit i686 MinGW toolchain is required")

    build_dir = memory_dir / ".build"
    imgui = ensure_imgui(build_dir)
    mod_version = (memory_dir.parent / "VERSION").read_text(encoding="utf-8").strip()
    include = lambda path: "-I" + path.as_posix()

    run([gcc, "-Os", "-Wall", "-Wextra", "-Werror", "-c", "MomodoraLoader.c",
         "-o", ".build/MomodoraLoader.o"], memory_dir)
    run([gxx, "-std=c++17", "-D_WIN32_WINNT=0x0600", "-Os", "-Wall", "-Wextra", "-Werror",
         "-Wno-cast-function-type", f'-DMOMODORA_MOD_VERSION="{mod_version}"',
         include(imgui), include(imgui / "backends"), "-c", "MomodoraOverlay.cpp",
         "-o", ".build/MomodoraOverlay.o"], memory_dir)
    run([gxx, "-std=c++17", "-Os", "-shared", "-static", "-static-libgcc", "-static-libstdc++",
            include(imgui), include(imgui / "backends"), "-o",
            (output_dir / "d3dx9_43.dll").relative_to(memory_dir).as_posix(),
         ".build/MomodoraLoader.o", ".build/MomodoraOverlay.o", "MomodoraLoader.def",
         imgui / "imgui.cpp", imgui / "imgui_draw.cpp", imgui / "imgui_tables.cpp",
         imgui / "imgui_widgets.cpp", imgui / "backends/imgui_impl_dx9.cpp",
         "-ld3d9", "-lws2_32", "-limm32"], memory_dir)


def main():
    """Create the shared output layout and select the requested build targets."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only", action="store_true", help="Build only the C# bridge host")
    args = parser.parse_args()

    memory_dir = Path(__file__).resolve().parent
    output_dir = memory_dir / "out"
    host_dir = output_dir / "MomodoraBridge"
    host_dir.mkdir(parents=True, exist_ok=True)
    build_host(memory_dir, host_dir / "Momodora.MemoryHost.exe")
    print(host_dir / "Momodora.MemoryHost.exe")
    if not args.host_only:
        build_loader(memory_dir, output_dir)
        print(output_dir / "d3dx9_43.dll")


if __name__ == "__main__":
    main()