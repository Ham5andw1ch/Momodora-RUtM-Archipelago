"""Build a launcher-enabled momo4.apworld using the upstream world rules."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    client = Path(__file__).resolve().parent
    project = client.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path,
                        default=project.parent / "MomodoraArchipelagoRandomizer")
    parser.add_argument("--output", type=Path, default=client / "out" / "momo4.apworld")
    parser.add_argument("--release-output", type=Path,
                        help="Release ZIP path (default: out/MomodoraAP.zip at the repository root)")
    parser.add_argument("--skip-memory-build", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    release = args.release_output or project / "out" / "MomodoraAP.zip"
    if release.resolve() == args.output.resolve():
        parser.error("The APWorld and release ZIP must have different paths")

    world = args.upstream / "Archipelago" / "momo4"
    initializer = world / "__init__.py"
    license_file = args.upstream / "LICENSE"
    if not initializer.is_file() or not license_file.is_file():
        parser.error("--upstream must point to the original MomodoraArchipelagoRandomizer checkout")

    memory = project / "memory-helper"
    memory_output = memory / "out"
    host_name = "Momodora.MemoryHost.exe"
    host_path = memory_output / "MomodoraBridge" / host_name
    loader_path = memory_output / "d3dx9_43.dll"
    if not args.skip_memory_build:
        subprocess.run([sys.executable, str(memory / "build_artifacts.py")], check=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "w", ZIP_DEFLATED) as archive:
        for source in sorted(world.rglob("*")):
            if source.is_file() and "__pycache__" not in source.parts:
                if source == initializer:
                    registration = (client / "launcher_entry.py").read_text(encoding="utf-8")
                    source_text = initializer.read_text(encoding="utf-8")
                    options_import = "from .Settings import make_option_slot_data, Momo4Options"
                    if options_import not in source_text:
                        raise ValueError("The upstream Momodora options import changed.")
                    source_text = source_text.replace(options_import, options_import.replace(".Settings", ".standalone_options"), 1)
                    archive.writestr("momo4/__init__.py", source_text + "\n\n" + registration)
                else:
                    archive.write(source, "momo4/" + source.relative_to(world).as_posix())

        for name in ("archipelago_client.py", "game.py", "gameplay.py", "standalone_options.py", "toasts.py", "tracker.py"):
            archive.write(client / name, "momo4/" + name)
        for name in ("index.html", "map.css", "map.js", "map-topology.js", "area-colors.json", "rooms.json", "map-pieces.json"):
            archive.write(client / "tracker_web" / name, "momo4/tracker_web/" + name)
        archive.write(project / "TRACKER-NOTICES.md", "momo4/TRACKER-NOTICES.md")
        archive.write(host_path, "momo4/" + host_name)
        archive.write(license_file, "momo4/LICENSE")
        archive.write(project / "VERSION", "momo4/VERSION")
        archive.writestr("momo4/archipelago.json", json.dumps({
            "game": "Momodora 4 - Reverie Under the Moonlight",
            "world_version": (project / "VERSION").read_text(encoding="utf-8").strip(),
            "compatible_version": 7,
        }))

    release.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(release, "w", ZIP_DEFLATED) as archive:
        archive.write(args.output, "momo4.apworld")
        archive.write(host_path, "MomodoraBridge/" + host_name)
        archive.write(loader_path, "d3dx9_43.dll")
        archive.write(client / "BETA_SETUP.md", "README.md")
        archive.write(project / "LICENSE", "LICENSE")
        archive.write(project / "TRACKER-NOTICES.md", "TRACKER-NOTICES.md")
        archive.write(memory / "DearImGui-LICENSE.txt", "DearImGui-LICENSE.txt")

    print(args.output)
    print(release)


if __name__ == "__main__":
    main()
