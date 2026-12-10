"""Build a launcher-enabled momo4.apworld using the upstream world rules."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile


REPEATED_ITEM_POOL_ENTRY = "item_pool += [create_item(item, player)] * amount"
UNIQUE_ITEM_POOL_ENTRY = "item_pool += [create_item(item, player) for _ in range(amount)]"


def move_cinder_side_whiteleaf_vitality_fragment(source_text):
    """Put the Cinder-side pickup in the region reached by the actual game route."""
    location_line = "        'Vitality Fragment - Whiteleaf Memorial Park': LocationData(44, vitality_fragment=True),\n"

    def region_block(region_name, next_region):
        """Locate exactly one upstream region block so the correction fails on unexpected layouts."""
        marker = f"    '{region_name}': {{\n"
        if source_text.count(marker) != 1:
            raise ValueError("The upstream Whiteleaf vitality location regions changed.")
        start = source_text.index(marker)
        end = source_text.find(f"\n    '{next_region}': {{", start)
        if end == -1:
            raise ValueError("The upstream Whiteleaf vitality location regions changed.")
        return start, end

    cinder_start, cinder_end = region_block("Cinder Chambers", "Frore Ciele")
    whiteleaf_start, whiteleaf_end = region_block("Whiteleaf Memorial Park", "Royal Pinacotheca")
    if cinder_end >= whiteleaf_start:
        raise ValueError("The upstream Whiteleaf vitality location regions changed.")

    cinder_block = source_text[cinder_start:cinder_end]
    whiteleaf_block = source_text[whiteleaf_start:whiteleaf_end]
    cinder_count = cinder_block.count(location_line)
    whiteleaf_count = whiteleaf_block.count(location_line)
    if cinder_count == 1 and whiteleaf_count == 0:
        return source_text
    if cinder_count != 0 or whiteleaf_count != 1:
        raise ValueError("The upstream Whiteleaf vitality location mapping is ambiguous.")

    source_text = source_text[:whiteleaf_start] + whiteleaf_block.replace(location_line, "", 1) + source_text[whiteleaf_end:]
    cinder_start, cinder_end = region_block("Cinder Chambers", "Frore Ciele")
    insertion = source_text.rfind("    },", cinder_start, cinder_end)
    if insertion == -1:
        raise ValueError("The upstream Cinder Chambers location region changed.")
    return source_text[:insertion] + location_line + source_text[insertion:]


def remove_karst_city_bellflower_dash_requirement(source_text):
    """Remove the stale Dash requirement once the player can reach Karst City."""
    marker = "    reqs_dash_fragment = ["
    if source_text.count(marker) != 1:
        raise ValueError("The upstream Dash Fragment location rules changed.")

    start = source_text.index(marker) + len(marker)
    end = source_text.find("\n    ]", start)
    if end == -1:
        raise ValueError("The upstream Dash Fragment location rules changed.")

    requirements = source_text[start:end]
    target = "'Bellflower - Karst City'"
    target_count = requirements.count(target)
    if target_count > 1:
        raise ValueError("The upstream Karst City Bellflower rule is ambiguous.")
    if target_count == 0:
        return source_text

    lines = requirements.splitlines(keepends=True)
    filtered = [line for line in lines if target not in line]
    return source_text[:start] + "".join(filtered) + source_text[end:]


def ensure_unique_item_pool_entries(source_text):
    """Create separate item objects so removing one copy cannot affect its duplicates."""
    repeated_count = source_text.count(REPEATED_ITEM_POOL_ENTRY)
    unique_count = source_text.count(UNIQUE_ITEM_POOL_ENTRY)
    if repeated_count == 1 and unique_count == 0:
        return source_text.replace(REPEATED_ITEM_POOL_ENTRY, UNIQUE_ITEM_POOL_ENTRY, 1)
    if repeated_count == 0 and unique_count == 1:
        return source_text
    raise ValueError("The upstream Momodora item pool construction changed.")


def main():
    """Package the upstream world, local Launcher client, and matching native build into installable archives."""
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
                elif source.name == "Items.py":
                    source_text = source.read_text(encoding="utf-8")
                    source_text = ensure_unique_item_pool_entries(source_text)
                    archive.writestr("momo4/" + source.relative_to(world).as_posix(), source_text)
                elif source.name == "Rules.py":
                    source_text = source.read_text(encoding="utf-8")
                    source_text = remove_karst_city_bellflower_dash_requirement(source_text)
                    archive.writestr("momo4/" + source.relative_to(world).as_posix(), source_text)
                elif source.name == "Locations.py":
                    source_text = source.read_text(encoding="utf-8")
                    source_text = move_cinder_side_whiteleaf_vitality_fragment(source_text)
                    archive.writestr("momo4/" + source.relative_to(world).as_posix(), source_text)
                else:
                    archive.write(source, "momo4/" + source.relative_to(world).as_posix())

        for name in (
            "archipelago_client.py", "bridge.py", "commands.py", "constants.py", "diagnostics.py",
            "game.py", "gameplay.py", "game_snapshot.py", "inventory.py", "item_policy.py", "munny.py",
            "standalone_options.py", "toasts.py", "tracker.py",
        ):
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
        archive.write(client / "INSTALL.md", "README.md")
        archive.write(project / "LICENSE", "LICENSE")
        archive.write(project / "TRACKER-NOTICES.md", "TRACKER-NOTICES.md")
        archive.write(memory / "DearImGui-LICENSE.txt", "DearImGui-LICENSE.txt")

    print(args.output)
    print(release)


if __name__ == "__main__":
    main()
