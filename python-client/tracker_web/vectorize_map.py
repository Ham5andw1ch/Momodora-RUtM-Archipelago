"""Convert the source map image into compact colored rectangles consumed by the Item Tracker. Run this tool when updating the source art."""

import json
import sys
from pathlib import Path

from PIL import Image


def tile_rectangles(image, left, top, background, palette):
    """Merge same-color horizontal runs across consecutive rows within a tile."""
    pixels = image.load()
    rectangles = []
    active = {}
    for y in range(0, 64, 8):
        row = {}
        x = 0
        while x < 64:
            color = pixels[left + x, top + y]
            right = x + 8
            while right < 64 and pixels[left + right, top + y] == color:
                right += 8
            if color != background:
                key = (palette.setdefault(color, len(palette)), x, right - x)
                rectangle = active.get(key)
                if rectangle is None:
                    rectangle = [key[0], x, y, key[2], 0]
                    rectangles.append(rectangle)
                rectangle[4] += 8
                row[key] = rectangle
            x = right
        active = row
    return rectangles


def convert(source):
    """Read the map image and emit colored pieces in the tracker's coordinate grid."""
    image = Image.open(source).convert("RGB")
    if image.size != (4960, 2480):
        raise ValueError("Expected the 4960 × 2480 tracker map.")
    background = image.getpixel((0, 0))
    palette = {}
    pieces = []
    for top in range(40, image.height - 63, 64):
        for left in range(48, image.width - 63, 64):
            rectangles = tile_rectangles(image, left, top, background, palette)
            if rectangles:
                pieces.append([left, top, rectangles])
    return {
        "colors": ["#%02x%02x%02x" % color for color in palette],
        "pieces": pieces,
    }


if __name__ == "__main__":
    data = convert(sys.argv[1])
    output = Path(__file__).with_name("map-pieces.json")
    # Keep one line per independently addressable grid piece.
    lines = ",\n".join("    " + json.dumps(piece, separators=(",", ":")) for piece in data["pieces"])
    output.write_text(
        '{\n  "colors": ' + json.dumps(data["colors"]) + ',\n  "pieces": [\n' + lines + '\n  ]\n}\n',
        encoding="utf-8",
    )
