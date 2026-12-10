"""Archive this repository's Momodora world, Launcher client, and Windows binaries."""
import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


CLIENT = Path(__file__).resolve().parent
PROJECT = CLIENT.parent
WORLD = PROJECT / "apworld" / "momo4"
INSTALL_GUIDE = PROJECT / "docs" / "INSTALL.md"
HOST_NAME = "Momodora.MemoryHost.exe"
CLIENT_MODULES = (
    "archipelago_client.py", "bridge.py", "commands.py", "constants.py", "diagnostics.py",
    "game.py", "gameplay.py", "game_snapshot.py", "inventory.py", "item_policy.py", "munny.py",
    "toasts.py", "tracker.py",
)
TRACKER_ASSETS = (
    "index.html", "map.css", "map.js", "map-topology.js", "area-colors.json", "rooms.json", "map-pieces.json",
)


def write_apworld(output, host):
    """Bundle local world files verbatim and add their build-time dependencies."""
    sources = [
        (source, source.relative_to(WORLD).as_posix())
        for source in sorted(WORLD.rglob("*"))
        if source.is_file() and "__pycache__" not in source.relative_to(WORLD).parts
    ]
    sources.extend((CLIENT / name, name) for name in CLIENT_MODULES)
    sources.extend((CLIENT / "tracker_web" / name, f"tracker_web/{name}") for name in TRACKER_ASSETS)
    sources.extend([
        (INSTALL_GUIDE, "docs/setup_en.md"),
        (PROJECT / "LICENSE", "PROJECT-LICENSE"),
        (PROJECT / "VERSION", "VERSION"),
        (host, HOST_NAME),
    ])

    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for source, name in sources:
            archive.write(source, f"momo4/{name}")
        archive.writestr("momo4/archipelago.json", json.dumps({
            "game": "Momodora 4 - Reverie Under the Moonlight",
            "world_version": (PROJECT / "VERSION").read_text(encoding="utf-8").strip(),
            "version": 7,
            "compatible_version": 7,
        }))


def write_release(output, apworld, host, loader):
    """Stage the install layout so the bridge is identical in both archives."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.write(apworld, "momo4.apworld")
        archive.write(host, f"MomodoraBridge/{HOST_NAME}")
        archive.write(loader, "d3dx9_43.dll")
        archive.write(INSTALL_GUIDE, "README.md")
        archive.write(PROJECT / "LICENSE", "LICENSE")


def main():
    """Run whichever archive rule the build graph has scheduled."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    apworld = commands.add_parser("apworld", help="Package the maintained Momodora world")
    apworld.add_argument("--output", type=Path, required=True)
    apworld.add_argument("--host", type=Path, required=True)

    release = commands.add_parser("release", help="Bundle the player download")
    release.add_argument("--output", type=Path, required=True)
    release.add_argument("--apworld", type=Path, required=True)
    release.add_argument("--host", type=Path, required=True)
    release.add_argument("--loader", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "apworld":
        write_apworld(args.output, args.host)
    else:
        if args.output.resolve() == args.apworld.resolve():
            parser.error("The APWorld and release ZIP must have different paths")
        write_release(args.output, args.apworld, args.host, args.loader)
    print(args.output)


if __name__ == "__main__":
    main()
