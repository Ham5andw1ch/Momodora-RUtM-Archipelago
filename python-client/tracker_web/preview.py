"""Serve the Item Tracker with sample slot data for browser layout and mapping work without a game or Archipelago connection."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

WEB = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html"),
    "/map.css": ("map.css", "text/css"),
    "/map.js": ("map.js", "text/javascript"),
    "/map-topology.js": ("map-topology.js", "text/javascript"),
    "/area-colors.json": ("area-colors.json", "application/json"),
    "/rooms.json": ("rooms.json", "application/json"),
    "/map-pieces.json": ("map-pieces.json", "application/json"),
}
AREA_COLORS = json.loads((WEB / "area-colors.json").read_text(encoding="utf-8"))
PALETTE_KEYS = {"collected", "in", "out", "trick", "unknown"} | {f"area:{area}" for area in AREA_COLORS}
SAMPLE_CHECKS = [
    (0, "Bellflower", "Sacred Ordalia Grove", True, None, None),
    (1, "Astral Charm", "Sacred Ordalia Grove", False, "in", None),
    (2, "Bellflower", "Karst City", False, "in", None),
    (8, "Shop - Crystal Seed", "Karst City", False, "in", None),
    (9, "Shop - Faerie Tear", "Karst City", False, "in", None),
    (25, "Cat Sphere", "Whiteleaf Memorial Park", False, "in", "Garden Key skip (Bakman Patch)"),
    (27, "Soft Tissue", "Forlorn Monastery", False, "out", None),
    (35, "Lubella", "Whiteleaf Memorial Park", False, None, None),
    (79, "Crest Fragment", "Frore Ciele", False, "out", None),
]


class PreviewHandler(BaseHTTPRequestHandler):
    palette = {}

    def send_content(self, body, content_type):
        """Send a complete byte response with its content type and length."""
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data):
        """Use the same response path for preview state and editor replies."""
        self.send_content(json.dumps(data).encode(), "application/json")

    def do_GET(self):
        """Serve browser assets and a sample tracker snapshot."""
        if self.path == "/state.json":
            checks = [
                dict(id=source, source=source, name=name, region=region,
                     collected=collected, logic=logic, trick=trick)
                for source, name, region, collected, logic, trick in SAMPLE_CHECKS
            ]
            self.send_json(dict(preview=True, status="connected", session="preview", current_room=64,
                                slot_name="MomodoraMap", seed_name="30117892063718910112",
                                inventory=[dict(name=name, quantity=quantity) for name, quantity in (
                                    ("Astral Charm", 1), ("Bellflower", 2), ("Cat Sphere", 1),
                                    ("Crest Fragment - Dash", 1), ("Garden Key", 1), ("Ivory Bug", 3),
                                )],
                                visited_rooms=[21, 22, 23, 25, 35, 37, 63, 64, 65],
                                regions=list(dict.fromkeys(check["region"] for check in checks)), checks=checks))
        elif self.path == "/palette.json":
            self.send_json(type(self).palette)
        elif self.path in ASSETS:
            filename, content_type = ASSETS[self.path]
            self.send_content((WEB / filename).read_bytes(), content_type)
        else:
            self.send_error(404)

    def do_PUT(self):
        """Persist local editor changes using the same validation as the Launcher tracker."""
        if self.path != "/palette.json":
            self.send_error(404)
            return
        if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4096:
                raise ValueError
            colors = json.loads(self.rfile.read(size))
            if (not isinstance(colors, dict) or not colors.keys() <= PALETTE_KEYS
                    or not all(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
                               for color in colors.values())):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        type(self).palette = colors
        self.send_json(colors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=38283)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler) as server:
        print(f"Tracker preview at http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
