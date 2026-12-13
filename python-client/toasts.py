"""One-way notifications to the game's localhost overlay."""
import socket

PORT = 43808
PREFIX = b"MOMO1 "
COLOR_PREFIX = b"MOMO2 "
MAX_PAYLOAD = 240
COLOR_MARKER = b"\x1f"

# Archipelago's Kivy client palette.
COLORS = {
    "cyan": b"00EEEE",
    "plum": b"AF99EF",
    "slateblue": b"6D8BE8",
    "salmon": b"FA8072",
    "magenta": b"EE00EE",
    "yellow": b"FAFAD2",
}


def encode_text(text):
    """Reduce text to the byte repertoire accepted by the native overlay."""
    return bytes(byte if 32 <= byte <= 126 else ord("?")
                 for byte in text.encode("ascii", errors="replace"))


def send_toast(message, *spans):
    """Build a bounded one-way notification for the loopback overlay."""
    if spans:
        # Each span starts with a marker and six RGB digits. A neutral span
        # resets the color to the overlay's default.
        parts = [(b"", encode_text(message))]
        parts.extend((COLOR_MARKER + COLORS.get(color, b"FFF4DD"), encode_text(text))
                     for text, color in spans)
        size = sum(len(marker) + len(text) for marker, text in parts)
        budget = MAX_PAYLOAD - 3 if size > MAX_PAYLOAD else MAX_PAYLOAD
        payload = bytearray()
        for marker, text in parts:
            available = budget - len(payload) - len(marker)
            if available <= 0:
                break
            payload.extend(marker + text[:available])
            if len(text) > available:
                break
        if size > MAX_PAYLOAD:
            payload.extend(b"...")
        packet = COLOR_PREFIX + payload
    else:
        text = encode_text(" ".join(message.split()))
        if not text:
            return
        if len(text) > MAX_PAYLOAD:
            text = text[:MAX_PAYLOAD - 3] + b"..."
        packet = PREFIX + text
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.sendto(packet, ("127.0.0.1", PORT))
