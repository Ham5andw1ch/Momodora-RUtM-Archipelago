"""Verify that the release archives contain the maintained world and matching bridge."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from build_apworld import HOST_NAME, PROJECT, WORLD, write_apworld, write_release


class APWorldPackagingTests(unittest.TestCase):
    def test_world_sources_are_packaged_verbatim(self):
        """Build from repository inputs and verify that packaging leaves the rules intact."""
        with TemporaryDirectory() as directory:
            output = Path(directory) / "momo4.apworld"
            host = Path(directory) / HOST_NAME
            host.write_bytes(b"test bridge")
            write_apworld(output, host)

            with ZipFile(output) as archive:
                for source in WORLD.iterdir():
                    if source.is_file():
                        self.assertEqual(archive.read(f"momo4/{source.name}"), source.read_bytes())
                self.assertEqual(archive.read(f"momo4/{HOST_NAME}"), host.read_bytes())
                self.assertEqual(archive.read("momo4/PROJECT-LICENSE"),
                                 (PROJECT / "LICENSE").read_bytes())
                original_notice = archive.read("momo4/LICENSE").decode()
                self.assertIn("Ordinary Magician", original_notice)
                self.assertIn("maintained by Ham5andw1ch", original_notice)
                self.assertIn("momo4/archipelago_client.py", archive.namelist())
                self.assertIn("momo4/tracker_web/index.html", archive.namelist())
                self.assertEqual(archive.read("momo4/docs/setup_en.md"),
                                 (PROJECT / "python-client" / "INSTALL.md").read_bytes())
                self.assertNotIn("momo4/standalone_options.py", archive.namelist())
                settings = archive.read("momo4/Settings.py").decode()
                self.assertIn("save_sync: SaveSync", settings)
                manifest = json.loads(archive.read("momo4/archipelago.json"))
                self.assertEqual(manifest["world_version"], (PROJECT / "VERSION").read_text().strip())

    def test_release_contains_the_same_world_and_bridge(self):
        """Exercise the player install layout without requiring a native compiler."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            host = root / HOST_NAME
            host.write_bytes(b"test bridge")
            loader = root / "d3dx9_43.dll"
            loader.write_bytes(b"test startup DLL")
            world = root / "momo4.apworld"
            release = root / "release.zip"

            write_apworld(world, host)
            write_release(release, world, host, loader)

            with ZipFile(release) as archive:
                self.assertEqual(archive.read("momo4.apworld"), world.read_bytes())
                self.assertEqual(archive.read("d3dx9_43.dll"), loader.read_bytes())
                self.assertEqual(archive.read("LICENSE"), (PROJECT / "LICENSE").read_bytes())
                with ZipFile(BytesIO(archive.read("momo4.apworld"))) as embedded:
                    self.assertEqual(embedded.read(f"momo4/{HOST_NAME}"),
                                     archive.read(f"MomodoraBridge/{HOST_NAME}"))
